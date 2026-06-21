from decimal import Decimal
from django.db import models

class Receipt(models.Model):
    STATUS_CHOICES = [
        ("pending", "pending"),
        ("success", "success"),
        ("failed", "failed"),
    ]

    image = models.ImageField(upload_to="receipts/", null=True, blank=True)

    raw_text = models.TextField(blank=True, default="")  # OCR output
    language = models.CharField(max_length=8, blank=True, default="")

    store_name = models.CharField(max_length=255, blank=True, default="")
    store_address = models.CharField(max_length=500, blank=True, default="")
    purchased_at = models.DateTimeField(null=True, blank=True)

    currency = models.CharField(max_length=8, blank=True, default="UAH")
    payment_method = models.CharField(max_length=32, blank=True, default="")

    total_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    vat_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    items_count = models.IntegerField(default=0)

    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="pending")
    error = models.TextField(blank=True, default="")
    inline_errors = models.JSONField(default=list, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"Receipt #{self.pk}"


class InventoryItem(models.Model):
    canonical_name = models.CharField(max_length=500)
    normalized_name = models.CharField(max_length=500, db_index=True)

    stock_quantity = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        default=Decimal("0.000")
    )

    total_purchased_quantity = models.DecimalField(
        max_digits=12,
        decimal_places=3,
        default=Decimal("0.000")
    )

    last_unit_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00")
    )

    avg_unit_price = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00")
    )

    total_spent = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00")
    )

    receipts_count = models.IntegerField(default=0)

    aliases = models.JSONField(default=list, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return self.canonical_name


class ReceiptItem(models.Model):
    receipt = models.ForeignKey(Receipt, on_delete=models.CASCADE, related_name="items")

    inventory_item = models.ForeignKey(
        InventoryItem,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="receipt_items"
    )

    name_raw = models.CharField(max_length=500)
    name_norm = models.CharField(max_length=500, blank=True, default="")

    quantity = models.DecimalField(max_digits=12, decimal_places=3, default=Decimal("1.000"))
    unit_price = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    line_total = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))

    discount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))

    position = models.IntegerField(default=0)

    def save(self, *args, **kwargs):
        # If line_total not provided, try to compute it
        if self.line_total is None or self.line_total == Decimal("0.00"):
            self.line_total = (self.quantity * self.unit_price).quantize(Decimal("0.01"))
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"Item #{self.pk} of Receipt #{self.receipt_id}"
