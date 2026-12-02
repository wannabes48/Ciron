from django.contrib import admin

from .models import MpesaConfig, MpesaTransaction


@admin.register(MpesaConfig)
class MpesaConfigAdmin(admin.ModelAdmin):
    list_display = ("business", "environment", "shortcode_type", "shortcode", "c2b_registered_at")
    exclude = ("consumer_key", "consumer_secret", "passkey")


@admin.register(MpesaTransaction)
class MpesaTransactionAdmin(admin.ModelAdmin):
    list_display = ("created_at", "business", "kind", "status", "receipt_number", "phone", "amount", "payment")
    list_filter = ("kind", "status")
    search_fields = ("receipt_number", "phone", "checkout_request_id")
