"""KRA eTIMS (OSCU) integration state: one config per business, one signing record per sale or credit note."""
from django.db import models
from django.utils import timezone

from core.crypto import EncryptedTextField
from core.models import Business, TenantModel


class EtimsConfig(models.Model):
    ENVIRONMENTS = [("sandbox", "KRA sandbox"), ("production", "Live")]

    business = models.OneToOneField(Business, on_delete=models.CASCADE, related_name="etims")
    enabled = models.BooleanField(default=False, help_text="Submit every completed sale to KRA")
    environment = models.CharField(max_length=10, choices=ENVIRONMENTS, default="sandbox")
    tin = models.CharField("KRA PIN", max_length=20)
    bhf_id = models.CharField("Branch ID", max_length=3, default="00")
    device_serial = models.CharField(max_length=60, help_text="OSCU device serial number issued by KRA")
    cmc_key = EncryptedTextField(blank=True, help_text="Communication key returned when the device is initialised")
    sdc_id = models.CharField(max_length=40, blank=True)
    mrc_no = models.CharField(max_length=40, blank=True)
    default_item_class = models.CharField(max_length=10, default="5059690800",
                                          help_text="UNSPSC item classification used when a product has none")
    initialized_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def base_url(self):
        return ("https://etims-api.kra.go.ke/etims-api" if self.environment == "production"
                else "https://etims-api-sbx.kra.go.ke/etims-api")

    @property
    def ready(self):
        return bool(self.enabled and self.tin and self.device_serial and self.cmc_key)


class EtimsInvoice(TenantModel):
    STATUS = [("pending", "Waiting to send"), ("success", "Signed by KRA"), ("failed", "Rejected / failed")]
    KINDS = [("sale", "Sale"), ("credit_note", "Credit note")]

    sale = models.ForeignKey("sales.Sale", on_delete=models.CASCADE, related_name="etims_records")
    sale_return = models.OneToOneField("sales.SaleReturn", null=True, blank=True, on_delete=models.CASCADE, related_name="etims")
    kind = models.CharField(max_length=12, choices=KINDS, default="sale")
    status = models.CharField(max_length=10, choices=STATUS, default="pending", db_index=True)
    invoice_no = models.PositiveIntegerField(help_text="Sequential trader invoice number sent to KRA")
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now, db_index=True)
    cu_invoice_number = models.CharField(max_length=60, blank=True, help_text="CU invoice no. (sdcId/rcptNo)")
    receipt_number = models.CharField(max_length=30, blank=True)
    signature = models.CharField(max_length=120, blank=True)
    internal_data = models.CharField(max_length=200, blank=True)
    signed_at = models.CharField(max_length=20, blank=True)
    qr_url = models.URLField(max_length=400, blank=True)
    error = models.CharField(max_length=255, blank=True)
    request = models.JSONField(default=dict, blank=True)
    response = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["business", "invoice_no"], name="uniq_etims_invoice_no")]
