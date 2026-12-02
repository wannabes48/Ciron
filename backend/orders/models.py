"""Wholesale sales orders: order → (proforma) → one or more deliveries → each delivery is invoiced.

A SalesOrder fixes prices when it is confirmed. Each DeliveryNote takes stock out of the branch and
creates a completed Sale (the tax invoice) for exactly what was delivered, so customer balances,
stock, profit and reports all flow through the normal sales machinery.
"""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from catalog.models import Product, ProductUnit
from core.models import Branch, TenantModel
from crm.models import Customer

MONEY = dict(max_digits=14, decimal_places=2)
QTY = dict(max_digits=14, decimal_places=3)
ZERO = Decimal("0")


class SalesOrder(TenantModel):
    STATUS = [
        ("draft", "Draft"),
        ("confirmed", "Confirmed"),
        ("partial", "Partly delivered"),
        ("fulfilled", "Fully delivered"),
        ("closed", "Closed short"),
        ("cancelled", "Cancelled"),
    ]
    OPEN = ("confirmed", "partial")

    number = models.CharField(max_length=20, db_index=True)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="sales_orders")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="sales_orders")
    status = models.CharField(max_length=10, choices=STATUS, default="draft", db_index=True)
    sale_type = models.CharField(max_length=10, default="wholesale")
    customer_reference = models.CharField(max_length=60, blank=True, help_text="Customer's own LPO number")
    delivery_date = models.DateField(null=True, blank=True)
    delivery_address = models.CharField(max_length=255, blank=True)
    payment_terms_days = models.PositiveIntegerField(default=0)
    notes = models.TextField(blank=True)

    subtotal = models.DecimalField(**MONEY, default=ZERO)
    discount_total = models.DecimalField(**MONEY, default=ZERO)
    sale_discount = models.DecimalField(**MONEY, default=ZERO)
    tax_total = models.DecimalField(**MONEY, default=ZERO)
    total = models.DecimalField(**MONEY, default=ZERO)
    delivered_total = models.DecimalField(**MONEY, default=ZERO, help_text="Value invoiced through deliveries")

    quotation = models.ForeignKey("sales.Sale", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    closed_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.number

    @property
    def outstanding_total(self):
        return max(self.total - self.delivered_total, ZERO)


class SalesOrderItem(TenantModel):
    order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    unit = models.ForeignKey(ProductUnit, null=True, blank=True, on_delete=models.PROTECT)
    unit_name = models.CharField(max_length=40)
    product_name = models.CharField(max_length=200)
    quantity = models.DecimalField(**QTY, help_text="Ordered, in the chosen unit")
    unit_price = models.DecimalField(**MONEY)
    price_rule = models.CharField(max_length=12, default="wholesale")
    discount = models.DecimalField(**MONEY, default=ZERO, help_text="Line discount incl. its share of any order discount")
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=ZERO)
    tax_amount = models.DecimalField(**MONEY, default=ZERO)
    line_total = models.DecimalField(**MONEY, default=ZERO)
    delivered_quantity = models.DecimalField(**QTY, default=ZERO)

    class Meta:
        ordering = ["id"]

    @property
    def factor(self):
        return self.unit.factor if self.unit_id else Decimal("1")

    @property
    def outstanding_quantity(self):
        return max(self.quantity - self.delivered_quantity, ZERO)


class DeliveryNote(TenantModel):
    STATUS = [("dispatched", "Dispatched"), ("delivered", "Delivered")]

    number = models.CharField(max_length=20, db_index=True)
    order = models.ForeignKey(SalesOrder, on_delete=models.PROTECT, related_name="deliveries")
    invoice = models.OneToOneField("sales.Sale", on_delete=models.PROTECT, related_name="delivery_note")
    status = models.CharField(max_length=10, choices=STATUS, default="dispatched")
    driver = models.CharField(max_length=80, blank=True)
    vehicle = models.CharField(max_length=30, blank=True)
    notes = models.CharField(max_length=255, blank=True)
    dispatched_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    dispatched_at = models.DateTimeField(default=timezone.now)
    received_by_name = models.CharField(max_length=80, blank=True, help_text="Person who signed for the goods")
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-dispatched_at"]

    def __str__(self):
        return self.number


class DeliveryNoteItem(TenantModel):
    delivery = models.ForeignKey(DeliveryNote, on_delete=models.CASCADE, related_name="items")
    order_item = models.ForeignKey(SalesOrderItem, on_delete=models.PROTECT, related_name="delivery_items")
    quantity = models.DecimalField(**QTY)

    class Meta:
        ordering = ["id"]
