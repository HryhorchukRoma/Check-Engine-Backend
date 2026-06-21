from decimal import Decimal
from django.db import transaction
from django.db.models import Sum
from rest_framework import serializers
from .models import InventoryItem

from .models import Receipt, ReceiptItem


class ReceiptItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReceiptItem
        fields = ["id", "name_raw", "name_norm", "quantity", "unit_price", "line_total", "discount", "position"]


class ReceiptListSerializer(serializers.ModelSerializer):
    class Meta:
        model = Receipt
        fields = [
            "id", "store_name", "purchased_at",
            "currency", "total_amount", "items_count",
            "status", "created_at",
        ]


class ReceiptDetailSerializer(serializers.ModelSerializer):
    items = ReceiptItemSerializer(many=True, read_only=True)

    class Meta:
        model = Receipt
        fields = [
            "id", "status", "error",
            "store_name", "store_address", "purchased_at",
            "currency", "payment_method",
            "vat_amount", "total_amount", "items_count",
            "language", "raw_text",
            "items", "inline_errors",
            "created_at",
        ]


class ReceiptItemUpsertSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False)

    class Meta:
        model = ReceiptItem
        fields = ["id", "name_raw", "name_norm", "quantity", "unit_price", "line_total", "discount", "position"]


class ReceiptPatchSerializer(serializers.ModelSerializer):
    items = ReceiptItemUpsertSerializer(many=True, required=False)
    deleted_item_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        allow_empty=True
    )

    class Meta:
        model = Receipt
        fields = [
            "store_name", "store_address", "purchased_at",
            "currency", "payment_method",
            "vat_amount", "total_amount",
            "inline_errors",
            "items", "deleted_item_ids",
        ]

    @transaction.atomic
    def update(self, instance: Receipt, validated_data):
        items_data = validated_data.pop("items", None)
        deleted_item_ids = validated_data.pop("deleted_item_ids", None)

        for attr, value in validated_data.items():
            setattr(instance, attr, value)

        items_changed = False

        if items_data is not None:
            items_changed = True
            existing = {i.id: i for i in instance.items.all()}

            for item_payload in items_data:
                item_id = item_payload.get("id")

                if item_id:
                    item = existing.get(item_id)

                    if not item:
                        raise serializers.ValidationError(
                            {
                                "items": (
                                    f"Item id={item_id} не належить чеку "
                                    f"{instance.id} або не існує."
                                )
                            }
                        )

                    for k, v in item_payload.items():
                        if k == "id":
                            continue

                        setattr(item, k, v)

                    item.save()
                else:
                    ReceiptItem.objects.create(receipt=instance, **item_payload)

        if deleted_item_ids is not None:
            items_changed = True
            qs = instance.items.filter(id__in=deleted_item_ids)
            found_ids = set(qs.values_list("id", flat=True))
            missing = set(deleted_item_ids) - found_ids

            if missing:
                raise serializers.ValidationError(
                    {
                        "deleted_item_ids": (
                            f"Ці id не знайдені в цьому чеку: {sorted(missing)}"
                        )
                    }
                )

            qs.delete()

        instance.items_count = instance.items.count()

        if items_changed and "total_amount" not in validated_data:
            total = (
                instance.items.aggregate(s=Sum("line_total"))["s"]
                or Decimal("0.00")
            )
            instance.total_amount = total

        instance.save()

        return instance


class InventoryItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = InventoryItem
        fields = [
            "id",
            "canonical_name",
            "normalized_name",
            "stock_quantity",
            "total_purchased_quantity",
            "last_unit_price",
            "avg_unit_price",
            "total_spent",
            "receipts_count",
            "aliases",
            "created_at",
            "updated_at",
        ]

        read_only_fields = [
            "id",
            "normalized_name",
            "total_purchased_quantity",
            "avg_unit_price",
            "total_spent",
            "receipts_count",
            "created_at",
            "updated_at",
        ]

