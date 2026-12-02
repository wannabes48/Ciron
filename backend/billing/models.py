"""Ciron's own subscription billing: plans, each shop's subscription, and payments shops make to Ciron."""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from core.models import Business

TRIAL_DAYS = 14
GRACE_DAYS = 7

# Feature flags. A trial unlocks everything.
FEATURES = {
    "credit": "Customer credit and statements",
    "purchasing": "Suppliers and purchase orders",
    "expenses": "Expenses and profit and loss",
    "roles": "Roles and permissions per employee",
    "tiers": "Quantity tiers and customer prices",
    "orders": "Wholesale orders and deliveries",
    "transfers": "Stock transfers between branches",
    "batches": "Batches and expiry dates",
    "mpesa_stk": "M-Pesa payment prompts",
    "etims": "KRA eTIMS invoicing",
}


class Plan(models.Model):
    code = models.SlugField(unique=True)
    name = models.CharField(max_length=40)
    monthly_price = models.DecimalField(max_digits=10, decimal_places=2)
    yearly_price = models.DecimalField(max_digits=10, decimal_places=2, help_text="Usually 10 × monthly")
    max_branches = models.PositiveIntegerField(default=1, help_text="0 = unlimited")
    max_users = models.PositiveIntegerField(default=2, help_text="0 = unlimited")
    max_products = models.PositiveIntegerField(default=1000, help_text="0 = unlimited")
    features = models.JSONField(default=list, blank=True)
    is_public = models.BooleanField(default=True)
    sort = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort", "monthly_price"]

    def __str__(self):
        return self.name


class Subscription(models.Model):
    STATUS = [("trial", "Free trial"), ("active", "Active"), ("past_due", "Payment overdue"), ("expired", "Expired"),
              ("suspended", "Suspended")]
    CYCLES = [("monthly", "Monthly"), ("yearly", "Yearly")]

    business = models.OneToOneField(Business, on_delete=models.CASCADE, related_name="subscription")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="subscriptions")
    billing_cycle = models.CharField(max_length=8, choices=CYCLES, default="monthly")
    trial_ends = models.DateField(null=True, blank=True)
    paid_until = models.DateField(null=True, blank=True)
    suspended = models.BooleanField(default=False)
    suspended_reason = models.CharField(max_length=255, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.business} · {self.plan} · {self.status}"

    @property
    def status(self):
        today = timezone.localdate()
        if self.suspended:
            return "suspended"
        if self.paid_until and self.paid_until >= today:
            return "active"
        if self.trial_ends and self.trial_ends >= today and not self.paid_until:
            return "trial"
        end = self.paid_until or self.trial_ends
        if self.paid_until and end and today <= end + timedelta(days=GRACE_DAYS):
            return "past_due"
        return "expired"

    @property
    def writable(self):
        return self.status in ("trial", "active", "past_due")

    @property
    def days_left(self):
        end = self.paid_until if self.paid_until and self.paid_until >= (self.trial_ends or self.paid_until) else self.trial_ends
        return (end - timezone.localdate()).days if end else 0

    def has_feature(self, code):
        return self.status == "trial" or code in (self.plan.features or [])

    def price_for(self, cycle=None):
        return self.plan.yearly_price if (cycle or self.billing_cycle) == "yearly" else self.plan.monthly_price


class SubscriptionPayment(models.Model):
    METHODS = [("mpesa", "M-Pesa"), ("bank", "Bank transfer"), ("card", "Card"), ("cash", "Cash"), ("waiver", "Waived / credit")]

    business = models.ForeignKey(Business, on_delete=models.CASCADE, related_name="subscription_payments")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    method = models.CharField(max_length=10, choices=METHODS, default="mpesa")
    reference = models.CharField(max_length=60, blank=True)
    months = models.PositiveSmallIntegerField(default=1)
    period_start = models.DateField()
    period_end = models.DateField()
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["method", "reference"], condition=~models.Q(reference=""),
                                               name="uniq_subscription_payment_ref")]


ZERO = Decimal("0")
