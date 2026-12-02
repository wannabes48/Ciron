import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone

from core.crypto import EncryptedTextField
from core.models import Branch, Business, TenantModel


def _token():
    return secrets.token_urlsafe(24)


class MpesaConfig(models.Model):
    """A shop's own Daraja app. Money goes straight to the shop's paybill or till, never through Ciron."""

    ENVIRONMENTS = [("sandbox", "Sandbox (testing)"), ("production", "Live")]
    TYPES = [("paybill", "Paybill"), ("till", "Buy Goods till")]

    business = models.OneToOneField(Business, on_delete=models.CASCADE, related_name="mpesa")
    environment = models.CharField(max_length=10, choices=ENVIRONMENTS, default="sandbox")
    shortcode_type = models.CharField(max_length=10, choices=TYPES, default="paybill")
    shortcode = models.CharField(max_length=12, help_text="Paybill number, or the till's store number for STK")
    till_number = models.CharField(max_length=12, blank=True, help_text="Buy Goods till customers pay to (if different)")
    consumer_key = EncryptedTextField(blank=True)
    consumer_secret = EncryptedTextField(blank=True)
    passkey = EncryptedTextField(blank=True)
    stk_enabled = models.BooleanField(default=True)
    c2b_enabled = models.BooleanField(default=True)
    c2b_registered_at = models.DateTimeField(null=True, blank=True)
    callback_token = models.CharField(max_length=64, default=_token, unique=True, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.business} · {self.shortcode}"

    @property
    def is_configured(self):
        return bool(self.shortcode and self.consumer_key and self.consumer_secret)

    @property
    def base_url(self):
        return "https://api.safaricom.co.ke" if self.environment == "production" else "https://sandbox.safaricom.co.ke"


class MpesaTransaction(TenantModel):
    KINDS = [("stk", "STK push"), ("c2b", "Paybill / till payment")]
    STATUS = [("pending", "Waiting for customer"), ("success", "Paid"), ("failed", "Failed"), ("cancelled", "Cancelled")]

    kind = models.CharField(max_length=4, choices=KINDS)
    status = models.CharField(max_length=10, choices=STATUS, default="pending", db_index=True)
    branch = models.ForeignKey(Branch, null=True, blank=True, on_delete=models.SET_NULL)
    phone = models.CharField(max_length=20, blank=True)
    payer_name = models.CharField(max_length=120, blank=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    account_reference = models.CharField(max_length=40, blank=True)
    merchant_request_id = models.CharField(max_length=80, blank=True)
    checkout_request_id = models.CharField(max_length=80, blank=True, db_index=True)
    receipt_number = models.CharField(max_length=20, blank=True, db_index=True, help_text="M-Pesa transaction code")
    result_code = models.CharField(max_length=10, blank=True)
    result_desc = models.CharField(max_length=255, blank=True)
    transaction_time = models.DateTimeField(null=True, blank=True)
    raw = models.JSONField(default=dict, blank=True)
    payment = models.ForeignKey("sales.Payment", null=True, blank=True, on_delete=models.SET_NULL, related_name="mpesa")
    claimed_at = models.DateTimeField(null=True, blank=True)
    claimed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["business", "receipt_number"], condition=~models.Q(receipt_number=""),
                                    name="uniq_mpesa_receipt_per_business"),
        ]

    def __str__(self):
        return f"{self.receipt_number or self.checkout_request_id} {self.amount}"
