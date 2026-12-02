"""Per-shop backup and restore.

Export: a ZIP with manifest.json, data.json (every tenant row of the shop, in dependency order) and the
shop's uploaded files under media/. Third-party credentials (M-Pesa, eTIMS, SMS keys) are never exported.

Restore: loads a backup into a shop that has no products, customers or sales yet (e.g. a fresh sign-up).
Every row gets a new primary key and all references are re-pointed, so a backup can be restored into the
shared database without colliding with other shops. Note: the backup contains staff password hashes.
"""
import io
import json
import zipfile
from collections import defaultdict

from django.apps import apps
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from .models import Business, TenantModel

FORMAT_VERSION = 1
# Logs and delivery state that are not worth restoring.
SKIP = {"core.notification", "notify.outboundmessage", "notify.jobmark", "accounts.loginhistory", "core.auditlog"}


def _label(model):
    return f"{model._meta.app_label}.{model._meta.model_name}"


def tenant_models():
    """Tenant models (plus the user model) ordered so that every FK target comes before the rows pointing at it."""
    user_model = apps.get_model("accounts", "User")
    candidates = [m for m in apps.get_models() if (issubclass(m, TenantModel) or m is user_model) and _label(m) not in SKIP]
    included = set(candidates)
    deps = {m: {f.related_model for f in m._meta.concrete_fields
                if f.is_relation and f.related_model in included and f.related_model is not m} for m in candidates}
    ordered, seen = [], set()

    def visit(m, stack=()):
        if m in seen:
            return
        if m in stack:  # cycle: break it, nullable FKs are patched in a second pass
            return
        for d in sorted(deps[m], key=_label):
            visit(d, stack + (m,))
        seen.add(m)
        ordered.append(m)

    for m in sorted(candidates, key=_label):
        visit(m)
    return ordered


def _row(obj):
    data = {"pk": obj.pk}
    for f in obj._meta.concrete_fields:
        if f.primary_key:
            continue
        val = getattr(obj, f.attname)
        if isinstance(f, models.FileField):
            val = val.name if val else ""
        data[f.attname] = val
    for f in obj._meta.many_to_many:
        data[f"m2m:{f.name}"] = list(getattr(obj, f.name).values_list("pk", flat=True))
    return data


def export_business(business: Business) -> bytes:
    buf = io.BytesIO()
    files = set()
    data, counts = [], {}
    for model in tenant_models():
        qs = model.objects.filter(business=business).order_by("pk")
        rows = [_row(o) for o in qs]
        if not rows:
            continue
        counts[_label(model)] = len(rows)
        data.append({"model": _label(model), "rows": rows})
        for f in model._meta.concrete_fields:
            if isinstance(f, models.FileField):
                files.update(r[f.attname] for r in rows if r[f.attname])
    biz = {f.attname: getattr(business, f.attname) for f in Business._meta.concrete_fields
           if not f.primary_key and f.attname not in ("subdomain", "is_active", "created_at")}
    biz["logo"] = business.logo.name if business.logo else ""
    if biz["logo"]:
        files.add(biz["logo"])
    manifest = {"format": FORMAT_VERSION, "app": "ciron", "exported_at": timezone.now().isoformat(),
                "business": {"name": business.name, "subdomain": business.subdomain}, "counts": counts}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2, cls=DjangoJSONEncoder))
        z.writestr("data.json", json.dumps({"business": biz, "tables": data}, cls=DjangoJSONEncoder))
        for name in sorted(files):
            try:
                with default_storage.open(name, "rb") as fh:
                    z.writestr(f"media/{name}", fh.read())
            except (FileNotFoundError, OSError):
                continue
    return buf.getvalue()


def _is_empty(business):
    Sale = apps.get_model("sales", "Sale")
    Product = apps.get_model("catalog", "Product")
    Customer = apps.get_model("crm", "Customer")
    return not (Sale.objects.filter(business=business).exists() or Product.objects.filter(business=business).exists()
                or Customer.objects.filter(business=business).exists())


@transaction.atomic
def restore_business(business: Business, archive, keep_user):
    """Restore a backup ZIP into `business`. `keep_user` (the owner doing the restore) stays signed in."""
    if not _is_empty(business):
        raise ValidationError("Restore only works into a new shop with no products, customers or sales. "
                              "Create a new shop, sign in as its owner and restore there.")
    try:
        z = zipfile.ZipFile(archive)
        manifest = json.loads(z.read("manifest.json"))
        payload = json.loads(z.read("data.json"))
    except (zipfile.BadZipFile, KeyError, ValueError):
        raise ValidationError("This is not a Ciron backup file.")
    if manifest.get("app") != "ciron" or manifest.get("format") != FORMAT_VERSION:
        raise ValidationError("This backup was made by a different version of Ciron.")
    names = set(z.namelist())

    def restore_file(name):
        if not name or f"media/{name}" not in names:
            return ""
        return default_storage.save(name, ContentFile(z.read(f"media/{name}")))

    user_model = apps.get_model("accounts", "User")
    # Remove onboarding defaults (main branch, units, expense categories...) except the signed-in owner.
    for model in reversed(tenant_models()):
        qs = model.objects.filter(business=business)
        if model is user_model:
            qs = qs.exclude(pk=keep_user.pk)
        qs.delete()

    biz = payload["business"]
    for k, v in biz.items():
        if k == "logo":
            continue
        if hasattr(business, k):
            setattr(business, k, v)
    if biz.get("logo"):
        business.logo = restore_file(biz["logo"])
    business.save()

    pk_map = defaultdict(dict)  # label -> {old_pk: new_pk}
    deferred = []  # (model, new_pk, attname, related_label, old_value)
    m2m = []
    for table in payload["tables"]:
        model = apps.get_model(table["model"])
        label = table["model"]
        fields = {f.attname: f for f in model._meta.concrete_fields if not f.primary_key}
        for row in table["rows"]:
            old_pk = row.pop("pk")
            if model is user_model and row.get("username") == keep_user.username:
                pk_map[label][old_pk] = keep_user.pk  # the restoring owner keeps their own login
                continue
            values, later = {}, []
            for attname, val in row.items():
                if attname.startswith("m2m:"):
                    continue
                f = fields.get(attname)
                if f is None:
                    continue  # column removed since the backup was made
                if f.is_relation and val is not None:
                    target = f.related_model
                    if target is Business:
                        val = business.pk
                    else:
                        tlabel = _label(target)
                        if old := pk_map[tlabel].get(val):
                            val = old
                        elif target is model or tlabel not in pk_map or val not in pk_map[tlabel]:
                            later.append((attname, tlabel, val))
                            val = None
                elif isinstance(f, models.FileField):
                    val = restore_file(val)
                values[attname] = val
            values["business_id"] = business.pk
            obj = model(**values)
            obj.save(force_insert=True)
            pk_map[label][old_pk] = obj.pk
            deferred += [(model, obj.pk, a, t, v) for a, t, v in later]
            for k, v in row.items():
                if k.startswith("m2m:"):
                    m2m.append((model, obj.pk, k[4:], v))
    for model, pk, attname, tlabel, old in deferred:
        new = pk_map[tlabel].get(old)
        if new is not None:
            model.objects.filter(pk=pk).update(**{attname: new})
    for model, pk, name, olds in m2m:
        field = model._meta.get_field(name)
        tlabel = _label(field.related_model)
        getattr(model.objects.get(pk=pk), name).set([pk_map[tlabel][o] for o in olds if o in pk_map[tlabel]])
    # The owner must still have a branch to work in.
    Branch = apps.get_model("core", "Branch")
    if keep_user.default_branch_id is None or not Branch.objects.filter(pk=keep_user.default_branch_id).exists():
        keep_user.default_branch = Branch.objects.filter(business=business).order_by("-is_main", "pk").first()
        keep_user.save(update_fields=["default_branch"])
    return {k: len(v) for k, v in pk_map.items()}
