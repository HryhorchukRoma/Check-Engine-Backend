import re
from decimal import Decimal, ROUND_HALF_UP
from dataclasses import dataclass

@dataclass
class ParsedItem:
    name_raw: str
    name_norm: str
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal
    position: int
    discount: Decimal = Decimal("0.00")



class ReceiptParser:
    def __init__(self, raw_text: str):
        self.errors = []
        self.raw_text = raw_text
        self.items = []

    # =============================
    # BASIC CLEANING
    # =============================

    def normalize_text(self, text: str) -> str:
        text = text.replace("0RA", "ORA")
        text = re.sub(r"\s+,", ",", text)
        text = re.sub(r",\s+", ",", text)
        return text

    def parse_money(self, raw: str) -> Decimal:
        raw = re.sub(r"\s+", "", raw)

        if raw.endswith("-"):
            raw = "-" + raw[:-1]

        raw = raw.replace(",", ".")
        return Decimal(raw)

    def parse_quantity(self, qty_raw: str, unit: str) -> Decimal:
        qty_raw = qty_raw.replace(",", ".").strip()

        try:
            value = Decimal(qty_raw)
        except:
            return Decimal("1")

        if unit.upper() == "BUC":
            if value <= 0:
                return Decimal("1")

            # BUC — завжди ціле
            return Decimal(int(value))

        return value

    def clean_product_name(self, name: str) -> str:
        name = re.sub(r"\d+[.,]\d{2}$", "", name)
        return name.strip()

    def recompute_total(self, qty, unit_price, ocr_total):
        computed = (qty * unit_price).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

        if abs(computed - ocr_total) > Decimal("0.02"):
            return computed

        return ocr_total

    # =============================
    # LINE PARSING
    # =============================

    def is_discount(self, line: str) -> bool:
        return "DISCOUNT" in line.upper()

    def parse_discount(self, line: str):
        match = re.search(r"(-?\d+[.,]\d{2})-?", line)

        if not match:
            return None

        amount = self.parse_money(match.group())

        return ParsedItem(
            name_raw="DISCOUNT",
            name_norm="discount",
            quantity=Decimal("1"),
            unit_price=amount,
            line_total=amount,
            position=0,
        )

    def parse_regular_line(self, line: str):
        pattern = re.compile(
            r"(\d+[.,]\d+)\s+(BUC|KG|L)\s+x\s+(\d+[.,]\d+)\s+(\d+[.,]\d+)"
        )

        match = pattern.search(line)

        if not match:
            return None

        qty_raw, unit, unit_price_raw, total_raw = match.groups()

        qty = self.parse_quantity(qty_raw, unit)
        unit_price = self.parse_money(unit_price_raw)
        total = self.parse_money(total_raw)

        if unit.upper() == "BUC":
            computed_qty = (total / unit_price).quantize(Decimal("1"))
            if abs(computed_qty - qty) > 0:
                qty = computed_qty

        total = self.recompute_total(qty, unit_price, total)

        return qty, unit_price, total

    # =============================
    # MAIN PARSER
    # =============================

    def parse(self):
        lines = self.normalize_text(self.raw_text).splitlines()

        position_counter = 0
        pending_qty = None
        pending_unit_price = None

        for line in lines:
            line = line.strip()
            if not line:
                continue

            # DISCOUNT
            if self.is_discount(line):
                discount_item = self.parse_discount(line)

                if discount_item and self.items:
                    discount_amount = -abs(discount_item.line_total)

                    last_item = self.items[-1]
                    if abs(discount_amount) > last_item.line_total:
                        discount_amount = -abs(last_item.line_total)
                    last_item.discount += discount_amount

                continue

            # КІЛЬКІСТЬ
            qty_match = re.search(
                r"(\d+[.,]\d+)\s+(BUC|KG|L)\s+x\s+(\d+[.,]\d+)",
                line
            )

            if qty_match:
                qty_raw, unit, unit_price_raw = qty_match.groups()
                pending_qty = self.parse_quantity(qty_raw, unit)
                pending_unit_price = self.parse_money(unit_price_raw)
                continue

            # НАЗВА + TOTAL
            total_match = re.search(r"(.+?)\s+(\d+[.,]\d{2})", line)

            if pending_qty is not None and pending_unit_price is not None and total_match:
                position_counter += 1
                name_raw = self.clean_product_name(total_match.group(1))
                ocr_total = self.parse_money(total_match.group(2))

                # # відновлення кількості для BUC
                # if pending_unit_price > 0:
                #     recovered_qty = (ocr_total / pending_unit_price).quantize(Decimal("1"))
                #     if recovered_qty > 0:
                #         pending_qty = recovered_qty
                #
                # if pending_qty * pending_unit_price != ocr_total:
                #     pending_unit_price = (ocr_total / pending_qty).quantize(Decimal("1"))
                #
                # computed_total = (pending_qty * pending_unit_price).quantize(
                #     Decimal("0.01"),
                #     rounding=ROUND_HALF_UP
                # )

                if ocr_total != (pending_qty * pending_unit_price):
                    self.errors.append(position_counter)

                # total = computed_total
                total = ocr_total

                self.items.append(
                    ParsedItem(
                        name_raw=name_raw,
                        name_norm=name_raw.lower(),
                        quantity=pending_qty,
                        unit_price=pending_unit_price,
                        line_total=total,
                        discount=Decimal("0.00"),
                        position=position_counter,
                    )
                )

                pending_qty = None
                pending_unit_price = None

        return self.items, self.errors