"""Serial numbers for serial-tracked products (phones, TVs, appliances): captured when stock is received,
checked at the till, and recorded against the sale for warranty look-ups."""
from rest_framework.exceptions import ValidationError

from .models import SerialNumber


def clean(serials):
    out = []
    for s in serials or []:
        s = str(s).strip().upper()
        if s and s not in out:
            out.append(s)
    return out


def expect_count(product, base_quantity, serials, what="sold"):
    if base_quantity != int(base_quantity):
        raise ValidationError({"items": f"{product.name} is serial-tracked; quantities must be whole units."})
    if len(serials) != int(base_quantity):
        raise ValidationError({"items": f"{product.name}: scan {int(base_quantity)} serial number(s) for the units {what} "
                                        f"({len(serials)} entered)."})


def receive(*, business, branch, product, serials):
    """Register serials arriving into a branch (purchase receipt, opening stock, return to stock)."""
    taken = set(SerialNumber.objects.filter(business=business, product=product, serial__in=serials, status="in_stock")
                .values_list("serial", flat=True))
    if taken:
        raise ValidationError({"serials": f"{product.name}: already in stock: {', '.join(sorted(taken))}."})
    for s in serials:
        obj, created = SerialNumber.objects.get_or_create(business=business, product=product, serial=s,
                                                          defaults={"branch": branch, "status": "in_stock"})
        if not created:
            obj.branch, obj.status, obj.sale_item = branch, "in_stock", None
            obj.save(update_fields=["branch", "status", "sale_item"])


def sell(*, business, branch, sale_item, serials):
    """Mark serials sold on a sale line. Unknown serials (stock taken on before tracking) are recorded as sold."""
    product = sale_item.product
    existing = {s.serial: s for s in SerialNumber.objects.select_for_update().filter(business=business, product=product,
                                                                                    serial__in=serials)}
    for s in serials:
        obj = existing.get(s)
        if obj is not None and obj.status == "sold":
            raise ValidationError({"items": f"{product.name} serial {s} was already sold."})
        if obj is not None and obj.status == "in_stock" and obj.branch_id != branch.pk:
            raise ValidationError({"items": f"{product.name} serial {s} is in stock at {obj.branch.name}, not this branch."})
        if obj is None:
            obj = SerialNumber(business=business, product=product, serial=s, branch=branch)
        obj.status, obj.sale_item, obj.branch = "sold", sale_item, branch
        obj.save()


def return_(*, sale_item, serials, restock):
    if not serials:
        return
    found = SerialNumber.objects.filter(sale_item=sale_item, serial__in=serials, status="sold")
    missing = set(serials) - set(found.values_list("serial", flat=True))
    if missing:
        raise ValidationError({"items": f"Serial(s) {', '.join(sorted(missing))} were not sold on this sale."})
    found.update(status="in_stock" if restock else "damaged", sale_item=None if restock else sale_item)
