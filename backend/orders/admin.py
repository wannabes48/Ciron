from django.contrib import admin

from .models import DeliveryNote, SalesOrder


@admin.register(SalesOrder)
class SalesOrderAdmin(admin.ModelAdmin):
    list_display = ("number", "business", "customer", "status", "total", "delivered_total", "created_at")
    list_filter = ("status",)
    search_fields = ("number", "customer__name")


@admin.register(DeliveryNote)
class DeliveryNoteAdmin(admin.ModelAdmin):
    list_display = ("number", "business", "order", "invoice", "status", "dispatched_at")
