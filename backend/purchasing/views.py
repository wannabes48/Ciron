from django.db.models import Count, F, Q, Sum
from django.utils import timezone
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from core.api import TenantViewSet
from core.models import AuditLog, Counter

from . import services
from .models import PurchaseOrder
from .serializers import GoodsReceiptSerializer, PurchaseOrderSerializer, PurchaseReturnSerializer, ReceiveSerializer


class PurchaseOrderViewSet(TenantViewSet):
    queryset = PurchaseOrder.objects.select_related("supplier", "branch").prefetch_related("items__product__unit", "items__unit")
    serializer_class = PurchaseOrderSerializer
    perm_module = "purchases"
    filterset_fields = {"status": ["exact", "in"], "supplier": ["exact"], "branch": ["exact"], "created_at": ["gte", "lte"]}
    search_fields = ["number", "supplier__name", "supplier_invoice_number"]
    permission_map = {"summary": "purchases.view", "receipts": "purchases.view"}

    def get_queryset(self):
        qs = super().get_queryset()
        p = self.request.query_params
        if p.get("pending"):
            qs = qs.filter(status__in=["ordered", "partial"])
        if p.get("overdue"):
            qs = qs.filter(status__in=["ordered", "partial"], expected_date__lt=timezone.localdate())
        return qs

    def perform_create(self, serializer):
        from billing.services import require_feature
        require_feature(self.request, "purchasing")
        branch = serializer.validated_data.get("branch") or self.request.branch
        order = serializer.save(business=self.request.business, branch=branch, created_by=self.request.user,
                                number=Counter.next(self.request.business, "PO"))
        AuditLog.log(self.request.business, self.request.user, "purchase.created", order, self.request)

    def perform_destroy(self, instance):
        if instance.status != "draft":
            raise ValidationError("Only drafts can be deleted; cancel the order instead.")
        instance.delete()

    @action(detail=True, methods=["post"])
    def submit(self, request, pk=None):
        order = services.submit_order(self.get_object(), request.user)
        return Response(self.get_serializer(order).data)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        order = self.get_object()
        if order.status not in ("draft", "ordered"):
            raise ValidationError("Orders with received goods cannot be cancelled.")
        order.status = "cancelled"
        order.save(update_fields=["status"])
        return Response(self.get_serializer(order).data)

    @action(detail=True, methods=["post"])
    def receive(self, request, pk=None):
        order = self.get_object()
        s = ReceiveSerializer(data=request.data, context={"request": request})
        s.is_valid(raise_exception=True)
        d = s.validated_data
        payment = None
        if d.get("payment_amount"):
            if not request.user.has_code("payments.manage"):
                raise ValidationError({"payment_amount": "You do not have permission to pay suppliers."})
            payment = {"amount": d["payment_amount"], "method": d["payment_method"], "reference": d["payment_reference"]}
        receipt = services.receive_goods(order=order, user=request.user, lines=d["lines"],
                                         supplier_invoice_number=d["supplier_invoice_number"],
                                         supplier_invoice_date=d.get("supplier_invoice_date"), note=d["note"],
                                         additional_costs=d["additional_costs"], payment=payment, request=request)
        return Response({"receipt": GoodsReceiptSerializer(receipt).data,
                         "order": self.get_serializer(self.get_queryset().get(pk=order.pk)).data})

    @action(detail=True, methods=["post"], url_path="return")
    def return_goods(self, request, pk=None):
        order = self.get_object()
        s = PurchaseReturnSerializer(data=request.data, context={"request": request})
        s.is_valid(raise_exception=True)
        total = services.return_to_supplier(order=order, user=request.user, lines=s.validated_data["lines"],
                                            reason=s.validated_data["reason"], request=request)
        return Response({"returned": total, "order": self.get_serializer(self.get_queryset().get(pk=order.pk)).data})

    @action(detail=True, methods=["post"])
    def close(self, request, pk=None):
        reason = (request.data.get("reason") or "").strip()
        if not reason:
            raise ValidationError({"reason": "Say why the rest will not be delivered."})
        order = services.close_order(self.get_object(), request.user, reason, request)
        return Response(self.get_serializer(self.get_queryset().get(pk=order.pk)).data)

    @action(detail=False)
    def summary(self, request):
        """Counts for the pending-orders strip: drafts, awaiting delivery, part-received, overdue, unpaid."""
        qs = PurchaseOrder.objects.filter(business=request.business)
        if request.query_params.get("branch") != "all" and request.branch:
            qs = qs.filter(branch=request.branch)
        today = timezone.localdate()
        agg = qs.aggregate(
            draft=Count("id", filter=Q(status="draft")),
            ordered=Count("id", filter=Q(status="ordered")),
            partial=Count("id", filter=Q(status="partial")),
            overdue=Count("id", filter=Q(status__in=["ordered", "partial"], expected_date__lt=today)),
            pending_value=Sum("total_ordered", filter=Q(status__in=["ordered", "partial"])),
            unpaid=Sum(F("total_received") - F("returned_total") - F("amount_paid"),
                       filter=~Q(status__in=["draft", "cancelled"])),
        )
        return Response({k: (v or 0) for k, v in agg.items()})

    @action(detail=True)
    def receipts(self, request, pk=None):
        return Response(GoodsReceiptSerializer(self.get_object().receipts.all(), many=True).data)
