from django.contrib import admin
from .models import Receipt, ReceiptItem

class ReceiptItemInline(admin.TabularInline):
    model = ReceiptItem
    extra = 0

@admin.register(Receipt)
class ReceiptAdmin(admin.ModelAdmin):
    list_display = ("id", "store_name", "purchased_at", "total_amount", "currency", "status", "created_at")
    list_filter = ("status", "currency")
    search_fields = ("store_name", "store_address", "raw_text")
    inlines = [ReceiptItemInline]

@admin.register(ReceiptItem)
class ReceiptItemAdmin(admin.ModelAdmin):
    list_display = ("id", "receipt", "name_raw", "quantity", "unit_price", "line_total")
    search_fields = ("name_raw", "name_norm")
