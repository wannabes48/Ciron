from django.db import models
from django.utils import timezone

from core.crypto import EncryptedTextField
from core.models import Business, TenantModel


class NotificationSettings(models.Model):
    """What the owner wants to hear about, and how. One row per business."""

    business = models.OneToOneField(Business, on_delete=models.CASCADE, related_name="notify_settings")

    # channels
    email_enabled = models.BooleanField(default=False)
    sms_enabled = models.BooleanField(default=False)
    whatsapp_enabled = models.BooleanField(default=False)
    recipient_emails = models.CharField(max_length=500, blank=True, help_text="Comma-separated")
    recipient_phones = models.CharField(max_length=300, blank=True, help_text="Comma-separated, 07… or 2547…")

    # alerts
    low_stock = models.BooleanField(default=True)
    expiry = models.BooleanField(default=True)
    expiry_days = models.PositiveSmallIntegerField(default=30)
    overdue_debts = models.BooleanField(default=True)
    daily_summary = models.BooleanField(default=True)
    summary_hour = models.PositiveSmallIntegerField(default=20, help_text="Local hour (0–23) to send the daily summary")
    customer_reminders = models.BooleanField(default=False, help_text="SMS customers whose credit is overdue")
    reminder_every_days = models.PositiveSmallIntegerField(default=7)

    # providers (the shop's own accounts)
    sms_username = models.CharField(max_length=60, blank=True, help_text="Africa's Talking username ('sandbox' for testing)")
    sms_api_key = EncryptedTextField(blank=True)
    sms_sender_id = models.CharField(max_length=11, blank=True)
    whatsapp_phone_number_id = models.CharField(max_length=40, blank=True)
    whatsapp_token = EncryptedTextField(blank=True)

    updated_at = models.DateTimeField(auto_now=True)

    def emails(self):
        return [e.strip() for e in self.recipient_emails.split(",") if e.strip()]

    def phones(self):
        return [p.strip() for p in self.recipient_phones.split(",") if p.strip()]


class OutboundMessage(TenantModel):
    CHANNELS = [("email", "Email"), ("sms", "SMS"), ("whatsapp", "WhatsApp")]
    STATUS = [("queued", "Queued"), ("sent", "Sent"), ("failed", "Failed"), ("skipped", "Skipped")]

    channel = models.CharField(max_length=10, choices=CHANNELS)
    kind = models.CharField(max_length=40)
    to = models.CharField(max_length=200)
    subject = models.CharField(max_length=200, blank=True)
    body = models.TextField()
    status = models.CharField(max_length=10, choices=STATUS, default="queued", db_index=True)
    error = models.CharField(max_length=255, blank=True)
    provider_ref = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class JobMark(TenantModel):
    """Remembers that a once-per-period job already ran for a business (e.g. 'daily_summary:2026-11-22')."""

    key = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["business", "key"], name="uniq_job_mark")]
