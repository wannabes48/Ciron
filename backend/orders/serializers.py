from rest_framework import serializers

from catalog.models import Product, ProductUnit
from core.api import TenantPKField
from crm.models import Customer
from sales.models import PAYMENT_METHODS

from .models import DeliveryNote, DeliveryNoteItem, SalesOrder, SalesOrderItem


class SalesOrderItemSerializer(serializers.ModelSerializer):
    outstanding_quantity = serializers.DecimalField(max_digits=14, decimal_places=3, read_only=True)
    unit_abbr = serializers.CharField(source="product.unit.abbreviation", read_only=True)
    factor = serializers.DecimalField(max_digits=14, decimal_places=3, read_only=True)

    class Meta:
        model = SalesOrderItem
        fields = ["id", "product", "product_name", "unit", "unit_name", "unit_abbr", "factor", "quantity", "unit_price",
                  "price_rule", "discount", "tax_rate", "tax_amount", "line_total", "delivered_quantity",
                  "outstanding_quantity"]


class DeliveryNoteItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="order_item.product_name", read_only=True)
    unit_name = serializers.CharField(source="order_item.unit_name", read_only=True)

    class Meta:
        model = DeliveryNoteItem
        fields = ["id", "order_item", "product_name", "unit_name", "quantity"]


class DeliveryNoteSerializer(serializers.ModelSerializer):
    items = DeliveryNoteItemSerializer(many=True, read_only=True)
    order_number = serializers.CharField(source="order.number", read_only=True)
    customer_name = serializers.CharField(source="order.customer.name", read_only=True)
    invoice_number = serializers.CharField(source="invoice.number", read_only=True)
    invoice_total = serializers.DecimalField(source="invoice.total", max_digits=14, decimal_places=2, read_only=True)
    invoice_balance = serializers.DecimalField(source="invoice.balance", max_digits=14, decimal_places=2, read_only=True)
    dispatched_by_name = serializers.CharField(source="dispatched_by.__str__", read_only=True)

    class Meta:
        model = DeliveryNote
        fields = ["id", "number", "order", "order_number", "customer_name", "invoice", "invoice_number", "invoice_total",
                  "invoice_balance", "status", "driver", "vehicle", "notes", "dispatched_by_name", "dispatched_at",
                  "received_by_name", "delivered_at", "items"]


class SalesOrderSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.name", read_only=True)
    customer_phone = serializers.CharField(source="customer.phone", read_only=True)
    branch_name = serializers.CharField(source="branch.name", read_only=True)
    created_by_name = serializers.CharField(source="created_by.__str__", read_only=True)
    outstanding_total = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    items = SalesOrderItemSerializer(many=True, read_only=True)
    delivery_count = serializers.IntegerField(read_only=True, default=None)

    class Meta:
        model = SalesOrder
        fields = ["id", "number", "status", "customer", "customer_name", "customer_phone", "branch", "branch_name",
                  "sale_type", "customer_reference", "delivery_date", "delivery_address", "payment_terms_days", "notes",
                  "subtotal", "discount_total", "sale_discount", "tax_total", "total", "delivered_total",
                  "outstanding_total", "quotation", "created_by_name", "created_at", "confirmed_at", "closed_reason",
                  "delivery_count", "items"]
        read_only_fields = fields


class OrderLineInput(serializers.Serializer):
    product = TenantPKField(queryset=Product.objects.filter(is_active=True))
    unit = TenantPKField(queryset=ProductUnit.objects.all(), required=False, allow_null=True)
    quantity = serializers.DecimalField(max_digits=14, decimal_places=3)
    unit_price = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, allow_null=True)
    discount = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, default=0)


class OrderInput(serializers.Serializer):
    customer = TenantPKField(queryset=Customer.objects.all())
    sale_type = serializers.ChoiceField(choices=["retail", "wholesale"], default="wholesale")
    customer_reference = serializers.CharField(required=False, allow_blank=True, default="", max_length=60)
    delivery_date = serializers.DateField(required=False, allow_null=True)
    delivery_address = serializers.CharField(required=False, allow_blank=True, default="", max_length=255)
    payment_terms_days = serializers.IntegerField(required=False, min_value=0, default=None, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    sale_discount = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, default=0)
    items = OrderLineInput(many=True)


class DispatchLineInput(serializers.Serializer):
    item = TenantPKField(queryset=SalesOrderItem.objects.all())
    quantity = serializers.DecimalField(max_digits=14, decimal_places=3)


class PaymentInput(serializers.Serializer):
    method = serializers.ChoiceField(choices=[m for m, _ in PAYMENT_METHODS])
    amount = serializers.DecimalField(max_digits=14, decimal_places=2)
    reference = serializers.CharField(required=False, allow_blank=True, default="")


class DispatchInput(serializers.Serializer):
    lines = DispatchLineInput(many=True)
    payments = PaymentInput(many=True, required=False, default=list)
    driver = serializers.CharField(required=False, allow_blank=True, default="", max_length=80)
    vehicle = serializers.CharField(required=False, allow_blank=True, default="", max_length=30)
    notes = serializers.CharField(required=False, allow_blank=True, default="", max_length=255)
