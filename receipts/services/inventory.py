import re
import unicodedata
from decimal import Decimal, ROUND_HALF_UP
from difflib import SequenceMatcher

from django.db import transaction

from receipts.models import InventoryItem, ReceiptItem


def normalize_inventory_name(name: str) -> str:
    if not name:
        return ""

    name = unicodedata.normalize("NFKC", name)
    name = name.lower()

    replacements = {
        "0": "o",
        "о": "o",
        "|": "i",
        "€": "e",
        "₴": "",
    }

    for old, new in replacements.items():
        name = name.replace(old, new)

    name = re.sub(r"[^a-zа-яіїєґ0-9]+", " ", name, flags=re.IGNORECASE)
    name = re.sub(r"\s+", " ", name).strip()

    return name


def similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0

    return SequenceMatcher(None, a, b).ratio()


def price_is_close(new_price: Decimal, old_price: Decimal) -> bool:
    if not old_price or old_price == Decimal("0.00"):
        return True

    if not new_price or new_price == Decimal("0.00"):
        return True

    diff = abs(new_price - old_price)
    allowed = old_price * Decimal("0.35")

    return diff <= allowed


def get_effective_unit_price(item: ReceiptItem) -> Decimal:
    if item.quantity and item.quantity > 0:
        return (item.line_total / item.quantity).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP
        )

    return item.unit_price or Decimal("0.00")


def find_matching_inventory_item(receipt_item: ReceiptItem):
    raw_name = receipt_item.name_norm or receipt_item.name_raw
    normalized = normalize_inventory_name(raw_name)

    if not normalized:
        return None, 0.0

    exact = InventoryItem.objects.filter(normalized_name=normalized).first()

    if exact:
        return exact, 1.0

    new_price = get_effective_unit_price(receipt_item)

    best_item = None
    best_score = 0.0

    for inventory_item in InventoryItem.objects.all():
        names_to_check = [inventory_item.normalized_name]

        for alias in inventory_item.aliases or []:
            names_to_check.append(normalize_inventory_name(alias))

        current_score = max(
            similarity(normalized, existing_name)
            for existing_name in names_to_check
            if existing_name
        )

        if current_score > best_score:
            best_score = current_score
            best_item = inventory_item

    if not best_item:
        return None, best_score

    # Дуже схожі назви — об'єднуємо одразу.
    if best_score >= 0.92:
        return best_item, best_score

    # Середньо схожі назви — об'єднуємо тільки якщо ціна приблизно схожа.
    if best_score >= 0.84 and price_is_close(new_price, best_item.last_unit_price):
        return best_item, best_score

    return None, best_score


@transaction.atomic
def add_receipt_item_to_inventory(receipt_item: ReceiptItem):
    if receipt_item.inventory_item_id:
        return receipt_item.inventory_item

    if not receipt_item.name_raw:
        return None

    if receipt_item.quantity <= 0:
        return None

    normalized = normalize_inventory_name(receipt_item.name_norm or receipt_item.name_raw)

    if not normalized:
        return None

    effective_unit_price = get_effective_unit_price(receipt_item)
    line_total = receipt_item.line_total or Decimal("0.00")

    inventory_item, score = find_matching_inventory_item(receipt_item)

    if inventory_item is None:
        inventory_item = InventoryItem.objects.create(
            canonical_name=receipt_item.name_raw,
            normalized_name=normalized,
            stock_quantity=receipt_item.quantity,
            total_purchased_quantity=receipt_item.quantity,
            last_unit_price=effective_unit_price,
            avg_unit_price=effective_unit_price,
            total_spent=line_total,
            receipts_count=1,
            aliases=[receipt_item.name_raw],
        )
    else:
        inventory_item.stock_quantity += receipt_item.quantity
        inventory_item.total_purchased_quantity += receipt_item.quantity
        inventory_item.total_spent += line_total
        inventory_item.last_unit_price = effective_unit_price
        inventory_item.receipts_count += 1

        if inventory_item.total_purchased_quantity > 0:
            inventory_item.avg_unit_price = (
                inventory_item.total_spent / inventory_item.total_purchased_quantity
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        aliases = inventory_item.aliases or []

        if receipt_item.name_raw not in aliases:
            aliases.append(receipt_item.name_raw)

        inventory_item.aliases = aliases
        inventory_item.save()

    receipt_item.inventory_item = inventory_item
    receipt_item.save(update_fields=["inventory_item"])

    return inventory_item