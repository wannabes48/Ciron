import logging

from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api import HasPermissionCode, require
from core.models import AuditLog

from . import services
from .models import MpesaConfig, MpesaTransaction

log = logging.getLogger(__name__)


class MpesaConfigSerializer(serializers.ModelSerializer):
    consumer_key = serializers.CharField(write_only=True, required=False, allow_blank=True)
    consumer_secret = serializers.CharField(write_only=True, required=False, allow_blank=True)
    passkey = serializers.CharField(write_only=True, required=False, allow_blank=True)
    has_consumer_key = serializers.SerializerMethodField()
    has_consumer_secret = serializers.SerializerMethodField()
    has_passkey = serializers.SerializerMethodField()
    callback_urls = serializers.SerializerMethodField()

    class Meta:
        model = MpesaConfig
        fields = ["environment", "shortcode_type", "shortcode", "till_number", "consumer_key", "consumer_secret", "passkey",
                  "has_consumer_key", "has_consumer_secret", "has_passkey", "stk_enabled", "c2b_enabled",
                  "c2b_registered_at", "callback_urls", "updated_at"]
        read_only_fields = ["c2b_registered_at", "updated_at"]

    def get_has_consumer_key(self, o):
        return bool(o.consumer_key)

    def get_has_consumer_secret(self, o):
        return bool(o.consumer_secret)

    def get_has_passkey(self, o):
        return bool(o.passkey)

    def get_callback_urls(self, o):
        try:
            return services.callback_urls(o) if o.pk else None
        except ValidationError:
            return None

    def update(self, instance, validated):
        # Blank secret fields mean "keep the stored one".
        for f in ("consumer_key", "consumer_secret", "passkey"):
            if not validated.get(f):
                validated.pop(f, None)
        return super().update(instance, validated)


class MpesaConfigView(APIView):
    permission_classes = [HasPermissionCode]

    def _config(self, request):
        return MpesaConfig.objects.filter(business=request.business).first() or MpesaConfig(business=request.business)

    def get(self, request):
        require(request, "settings.manage")
        cfg = self._config(request)
        data = MpesaConfigSerializer(cfg).data
        data["configured"] = bool(cfg.pk and cfg.is_configured)
        data["public_base_url_set"] = bool(getattr(settings, "PUBLIC_BASE_URL", ""))
        return Response(data)

    def put(self, request):
        require(request, "settings.manage")
        cfg = self._config(request)
        s = MpesaConfigSerializer(cfg, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        if cfg.pk:
            cfg = s.save()
        else:
            cfg = MpesaConfig.objects.create(business=request.business, **s.validated_data)
        AuditLog.log(request.business, request.user, "mpesa.settings_changed", None, request,
                     shortcode=cfg.shortcode, environment=cfg.environment)
        return self.get(request)

    patch = put


class MpesaConfigActionView(APIView):
    """POST /mpesa/config/test/  ·  POST /mpesa/config/register-c2b/"""

    permission_classes = [HasPermissionCode]

    def post(self, request, op):
        require(request, "settings.manage")
        cfg = MpesaConfig.objects.filter(business=request.business).first()
        if cfg is None or not cfg.is_configured:
            raise ValidationError("Save the shortcode, consumer key and consumer secret first.")
        if op == "test":
            try:
                services.access_token(cfg)
            except Exception as e:  # noqa: BLE001 - report any connection failure to the user
                raise ValidationError(f"Could not connect to Safaricom: {e}")
            return Response({"ok": True, "message": "Connected to Safaricom."})
        if op == "register-c2b":
            data = services.register_c2b(cfg)
            return Response({"ok": True, "response": data, "registered_at": cfg.c2b_registered_at})
        raise ValidationError("Unknown action.")


class MpesaTransactionSerializer(serializers.ModelSerializer):
    kind_display = serializers.CharField(source="get_kind_display", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    sale_number = serializers.SerializerMethodField()
    claimed = serializers.SerializerMethodField()

    class Meta:
        model = MpesaTransaction
        fields = ["id", "kind", "kind_display", "status", "status_display", "phone", "payer_name", "amount",
                  "account_reference", "receipt_number", "result_desc", "transaction_time", "created_at",
                  "claimed", "claimed_at", "sale_number", "checkout_request_id"]

    def get_sale_number(self, o):
        return o.payment.sale.number if o.payment_id and o.payment.sale_id else None

    def get_claimed(self, o):
        return o.payment_id is not None


class MpesaTransactionViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Incoming M-Pesa payments. Cashiers see recent unclaimed ones to attach to a sale."""

    permission_classes = [HasPermissionCode]
    serializer_class = MpesaTransactionSerializer
    queryset = MpesaTransaction.objects.select_related("payment__sale")
    filterset_fields = {"status": ["exact"], "kind": ["exact"], "created_at": ["gte", "lte"]}
    search_fields = ["receipt_number", "phone", "payer_name", "account_reference"]
    permission_map = {"list": "*", "retrieve": "*", "stk": "*"}

    def _can_use(self, request):
        if not (request.user.has_code("pos.sell") or request.user.has_code("payments.manage") or request.user.has_code("sales.view")):
            raise PermissionDenied("Missing permission: pos.sell")

    def get_queryset(self):
        qs = super().get_queryset().filter(business=self.request.business)
        p = self.request.query_params
        if p.get("unclaimed"):
            qs = qs.filter(status="success", payment__isnull=True)
        if p.get("claimed"):
            qs = qs.filter(payment__isnull=False)
        return qs

    def list(self, request, *args, **kwargs):
        self._can_use(request)
        return super().list(request, *args, **kwargs)

    def retrieve(self, request, *args, **kwargs):
        self._can_use(request)
        tx = self.get_object()
        # Callback late? After 20 s ask Safaricom directly.
        if tx.status == "pending" and tx.kind == "stk" and (timezone.now() - tx.created_at).total_seconds() > 20:
            tx = services.stk_query(tx)
        return Response(self.get_serializer(tx).data)

    @action(detail=False, methods=["post"])
    def stk(self, request):
        """Send a payment prompt to the customer's phone: {phone, amount, reference?}."""
        self._can_use(request)
        from billing.services import require_feature
        require_feature(request, "mpesa_stk")
        tx = services.stk_push(business=request.business, branch=request.branch, user=request.user,
                               phone=request.data.get("phone", ""), amount=request.data.get("amount") or 0,
                               reference=request.data.get("reference") or request.business.name[:12],
                               description=request.data.get("description") or "Payment")
        return Response(self.get_serializer(tx).data, status=201)


# --- Public webhooks called by Safaricom -------------------------------------------------------------------

class DarajaHookView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    def post(self, request, token, hook):
        cfg = MpesaConfig.objects.select_related("business").filter(callback_token=token).first()
        if cfg is None:
            return Response({"ResultCode": 1, "ResultDesc": "Unknown"}, status=404)
        body = request.data if isinstance(request.data, dict) else {}
        try:
            if hook == "stk":
                services.handle_stk_callback(cfg, body)
            elif hook == "c2b/confirm":
                services.handle_c2b_confirmation(cfg, body)
            elif hook == "c2b/validate":
                pass  # accept every payment; matching happens at the till
            else:
                return Response({"ResultCode": 1, "ResultDesc": "Unknown hook"}, status=404)
        except Exception:  # noqa: BLE001 - never make Safaricom retry forever on our bug; log it
            log.exception("Daraja %s callback failed for %s", hook, cfg.business_id)
        return Response({"ResultCode": 0, "ResultDesc": "Accepted"})
