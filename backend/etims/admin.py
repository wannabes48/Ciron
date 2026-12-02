from django.contrib import admin

from .models import EtimsConfig, EtimsInvoice


@admin.register(EtimsConfig)
class EtimsConfigAdmin(admin.ModelAdmin):
    list_display = ("business", "enabled", "environment", "tin", "bhf_id", "initialized_at")
    exclude = ("cmc_key",)


@admin.register(EtimsInvoice)
class EtimsInvoiceAdmin(admin.ModelAdmin):
    list_display = ("created_at", "business", "sale", "kind", "status", "invoice_no", "attempts", "cu_invoice_number")
    list_filter = ("status", "kind")
