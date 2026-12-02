from django.db.models import Count
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from core.api import HasPermissionCode
from core.models import AuditLog, Counter
from sales.models import Sale

from . import services
from .models import DeliveryNote, SalesOrder
from .serializers import DeliveryNoteSerializer, DispatchInput, OrderInput, SalesOrderSerializer


class SalesOrderViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """Wholesale sales orders. Write actions use explicit inputs because prices come from the engine."""

    permission_classes = [HasPermissionCode]
    perm_module = "orders"
    serializer_class = SalesOrderSerializer
    queryset = SalesOrder.objects.select_related("customer", "branch", "created_by").prefetch_related("items__product__unit", "items__unit")
    filterset_fields = {"status": ["exact", "in"], "customer": ["exact"], "branch": ["exact"], "created_at": ["gte", "lte"]}
    search_fields = ["number", "customer__name", "customer_reference"]
    permission_map = {
        "create": "orders.manage", "preview": "orders.manage", "update_order": "orders.manage", "confirm": "orders.manage", "cancel": "orders.manage",
        "close": "orders.manage", "from_quotation": "orders.manage", "destroy": "orders.manage",
        "dispatch_goods": "orders.dispatch", "availability": "orders.view", "deliveries": "orders.view",
    }

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            from billing.services import require_feature
            require_feature(request, "orders")

    def get_queryset(self):
        qs = super().get_queryset().filter(business=self.request.business).annotate(delivery_count=Count("deliveries"))
        if self.request.query_params.get("open"):
            qs = qs.filter(status__in=SalesOrder.OPEN)
        return qs

    def _out(self, order, status=200):
        return Response(self.get_serializer(self.get_queryset().get(pk=order.pk)).data, status=status)

    def _apply(self, order, data):
        s = OrderInput(data=data, context={"request": self.request})
        s.is_valid(raise_exception=True)
        d = s.validated_data
        order.customer = d["customer"]
        order.sale_type = d["sale_type"]
        order.customer_reference = d["customer_reference"]
        order.delivery_date = d.get("delivery_date")
        order.delivery_address = d["delivery_address"] or order.customer.address
        order.payment_terms_days = d["payment_terms_days"] if d.get("payment_terms_days") is not None else order.customer.payment_terms_days
        order.notes = d["notes"]
        services.write_items(order, user=self.request.user, items=d["items"], sale_discount=d["sale_discount"])
        return order

    def create(self, request):
        order = SalesOrder(business=request.business, branch=request.branch, created_by=request.user,
                           number=Counter.next(request.business, "SO"))
        # customer is needed before pricing; _apply sets it from validated input
        s = OrderInput(data=request.data, context={"request": request})
        s.is_valid(raise_exception=True)
        order.customer = s.validated_data["customer"]
        order.save()
        self._apply(order, request.data)
        AuditLog.log(request.business, request.user, "order.created", order, request, total=order.total)
        return self._out(order, 201)

    @action(detail=False, methods=["post"])
    def preview(self, request):
        """Price an order without saving it (same input as create)."""
        from sales.services import price_lines

        s = OrderInput(data=request.data, context={"request": request})
        s.is_valid(raise_exception=True)
        d = s.validated_data
        lines, totals = price_lines(business=request.business, user=request.user, customer=d["customer"],
                                    sale_type=d["sale_type"], items=d["items"], sale_discount=d["sale_discount"],
                                    branch=request.branch)
        return Response({"totals": totals, "lines": [
            {"unit_price": l["unit_price"], "rule": l["rule"], "discount": l["discount"] + l["allocated"], "tax": l["tax"],
             "line_total": l["line_total"], "base_quantity": l["base_quantity"]} for l in lines]})

    @action(detail=True, methods=["put", "patch"], url_path="edit")
    def update_order(self, request, pk=None):
        order = self.get_object()
        if order.status != "draft":
            raise ValidationError("Only draft orders can be edited.")
        self._apply(order, request.data)
        return self._out(order)

    def perform_destroy(self, instance):
        if instance.status != "draft":
            raise ValidationError("Only drafts can be deleted; cancel the order instead.")
        instance.delete()

    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        return self._out(services.confirm(self.get_object(), request.user, request))

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        return self._out(services.cancel(self.get_object(), request.user, request.data.get("reason", ""), request))

    @action(detail=True, methods=["post"])
    def close(self, request, pk=None):
        reason = (request.data.get("reason") or "").strip()
        if not reason:
            raise ValidationError({"reason": "Say why the rest will not be delivered."})
        return self._out(services.close_short(self.get_object(), request.user, reason, request))

    @action(detail=True)
    def availability(self, request, pk=None):
        return Response({str(k): v for k, v in services.availability(self.get_object()).items()})

    @action(detail=True, methods=["post"], url_path="dispatch")
    def dispatch_goods(self, request, pk=None):
        order = self.get_object()
        s = DispatchInput(data=request.data, context={"request": request})
        s.is_valid(raise_exception=True)
        d = s.validated_data
        note = services.dispatch(order, user=request.user, lines=d["lines"], payments=d["payments"], driver=d["driver"],
                                 vehicle=d["vehicle"], notes=d["notes"], request=request)
        return Response({"delivery": DeliveryNoteSerializer(note).data,
                         "order": self.get_serializer(self.get_queryset().get(pk=order.pk)).data}, status=201)

    @action(detail=True)
    def deliveries(self, request, pk=None):
        notes = self.get_object().deliveries.select_related("invoice", "order__customer", "dispatched_by").prefetch_related("items__order_item")
        return Response(DeliveryNoteSerializer(notes, many=True).data)

    @action(detail=False, methods=["post"], url_path="from-quotation")
    def from_quotation(self, request):
        quotation = Sale.objects.filter(business=request.business, pk=request.data.get("quotation")).first()
        if quotation is None:
            raise ValidationError({"quotation": "Quotation not found."})
        return self._out(services.from_quotation(quotation, request.user, request), 201)


class DeliveryNoteViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [HasPermissionCode]
    perm_module = "orders"
    serializer_class = DeliveryNoteSerializer
    queryset = DeliveryNote.objects.select_related("invoice", "order__customer", "dispatched_by").prefetch_related("items__order_item")
    filterset_fields = {"status": ["exact"], "order": ["exact"], "dispatched_at": ["gte", "lte"]}
    search_fields = ["number", "order__number", "order__customer__name", "invoice__number"]
    permission_map = {"delivered": "orders.dispatch"}

    def get_queryset(self):
        return super().get_queryset().filter(business=self.request.business)

    @action(detail=True, methods=["post"])
    def delivered(self, request, pk=None):
        note = services.mark_delivered(self.get_object(), user=request.user,
                                       received_by_name=request.data.get("received_by_name", ""), request=request)
        return Response(self.get_serializer(note).data)
