from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.api import HasPermissionCode, require
from core.models import AuditLog

from . import services
from .models import EtimsConfig, EtimsInvoice


class EtimsConfigSerializer(serializers.ModelSerializer):
    initialized = serializers.SerializerMethodField()

    class Meta:
        model = EtimsConfig
        fields = ["enabled", "environment", "tin", "bhf_id", "device_serial", "sdc_id", "mrc_no", "default_item_class",
                  "initialized_at", "initialized", "updated_at"]
        read_only_fields = ["sdc_id", "mrc_no", "initialized_at", "updated_at"]

    def get_initialized(self, o):
        return bool(o.pk and o.cmc_key)


class EtimsConfigView(APIView):
    permission_classes = [HasPermissionCode]

    def _cfg(self, request):
        cfg = EtimsConfig.objects.filter(business=request.business).first()
        return cfg or EtimsConfig(business=request.business, tin=request.business.kra_pin)

    def get(self, request):
        require(request, "settings.manage")
        cfg = self._cfg(request)
        data = EtimsConfigSerializer(cfg).data
        qs = EtimsInvoice.objects.filter(business=request.business)
        data["counts"] = {s: qs.filter(status=s).count() for s in ("pending", "success", "failed")}
        return Response(data)

    def put(self, request):
        require(request, "settings.manage")
        cfg = self._cfg(request)
        s = EtimsConfigSerializer(cfg, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        changed_device = any(k in s.validated_data and s.validated_data[k] != getattr(cfg, k)
                             for k in ("tin", "bhf_id", "device_serial", "environment"))
        cfg = s.save(business=request.business)
        if changed_device and cfg.cmc_key:
            cfg.cmc_key = ""  # a different device or environment needs initialising again
            cfg.initialized_at = None
            cfg.save()
        if cfg.enabled and not cfg.cmc_key:
            cfg.enabled = False
            cfg.save(update_fields=["enabled"])
        AuditLog.log(request.business, request.user, "etims.settings_changed", None, request, enabled=cfg.enabled)
        return self.get(request)

    patch = put

    def post(self, request):
        """Initialise the OSCU device with KRA."""
        require(request, "settings.manage")
        cfg = EtimsConfig.objects.filter(business=request.business).first()
        if cfg is None:
            raise ValidationError("Save the KRA PIN and device serial number first.")
        services.initialize(cfg)
        AuditLog.log(request.business, request.user, "etims.initialized", None, request, sdc_id=cfg.sdc_id)
        return self.get(request)


class EtimsInvoiceSerializer(serializers.ModelSerializer):
    sale_number = serializers.CharField(source="sale.number", read_only=True)
    return_number = serializers.CharField(source="sale_return.number", read_only=True, default=None)
    total = serializers.DecimalField(source="sale.total", max_digits=14, decimal_places=2, read_only=True)

    class Meta:
        model = EtimsInvoice
        fields = ["id", "sale", "sale_number", "return_number", "kind", "status", "invoice_no", "attempts", "next_attempt_at",
                  "cu_invoice_number", "receipt_number", "signature", "qr_url", "error", "total", "created_at", "updated_at"]


class EtimsInvoiceViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [HasPermissionCode]
    serializer_class = EtimsInvoiceSerializer
    queryset = EtimsInvoice.objects.select_related("sale", "sale_return")
    filterset_fields = ["status", "kind", "sale"]
    search_fields = ["sale__number", "cu_invoice_number"]
    permission_map = {"list": "sales.view", "retrieve": "sales.view", "send": "sales.view", "send_all": "settings.manage"}

    def get_queryset(self):
        return super().get_queryset().filter(business=self.request.business)

    @action(detail=True, methods=["post"])
    def send(self, request, pk=None):
        rec = self.get_object()
        if rec.status == "failed":
            rec.status = "pending"
            rec.attempts = 0
            rec.save(update_fields=["status", "attempts"])
        return Response(self.get_serializer(services.submit(rec)).data)

    @action(detail=False, methods=["post"])
    def send_all(self, request):
        n = 0
        for rec in self.get_queryset().filter(status__in=["pending", "failed"]).order_by("invoice_no")[:200]:
            if rec.status == "failed":
                rec.status, rec.attempts = "pending", 0
                rec.save(update_fields=["status", "attempts"])
            services.submit(rec)
            n += 1
        return Response({"sent": n})
