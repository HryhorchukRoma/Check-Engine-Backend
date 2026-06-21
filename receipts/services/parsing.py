import re
from dataclasses import dataclass
from decimal import Decimal
from typing import List, Optional, Tuple
from dateutil import parser as dtparser
from django.utils import timezone
from .receipt_parser import ReceiptParser

@dataclass
class ParsedItem:
    name_raw: str
    name_norm: str
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal
    position: int

@dataclass
class ParsedReceipt:
    language: str
    store_name: str
    store_address: str
    purchased_at: Optional[timezone.datetime]
    currency: str
    payment_method: str
    vat_amount: Decimal
    total_amount: Decimal
    items: List[ParsedItem]
    inline_errors: []

# ----------------------------
# Helpers
# ----------------------------

def _dec(s: str) -> Decimal:
    s = (s or "").strip()
    s = s.replace(" ", "").replace(",", ".")
    # remove any non-number suffix/prefix
    s = re.sub(r"[^0-9.\-]+", "", s)
    if s in ("", "-", ".", "-."):
        return Decimal("0.00")
    return Decimal(s)

def normalize_name(name: str) -> str:
    name = re.sub(r"\s+", " ", (name or "")).strip()
    name = re.sub(r"^[\W_]+|[\W_]+$", "", name)
    return name

def detect_language(text: str) -> str:
    t = (text or "").lower()
    if re.search(r"[іїєґ]", t):
        return "uk"
    if re.search(r"[а-яё]", t):
        return "ru"
    # Romanian diacritics
    if re.search(r"[ăâîșşțţ]", t):
        return "ro"
    return "en"

_CURRENCY_MAP = [
    (re.compile(r"(₴|\bгрн\b|\buah\b)", re.IGNORECASE), "UAH"),
    (re.compile(r"(\$|\busd\b)", re.IGNORECASE), "USD"),
    (re.compile(r"(€|\beur\b)", re.IGNORECASE), "EUR"),
    (re.compile(r"(\blei\b|\bron\b)", re.IGNORECASE), "RON"),
]

def detect_currency(text: str) -> str:
    for rx, cur in _CURRENCY_MAP:
        if rx.search(text or ""):
            return cur
    return "UAH"

def parse_datetime(text: str):
    """Supports formats like:
    - DATA:26/01/2026 ORA:17-19-47
    - 26/01/2026 17:19:47
    """
    if not text:
        return None

    # DATA + ORA pattern (Romanian receipts)
    m = re.search(
        r"DATA\s*[:]?\s*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4}).{0,30}0RA\s*[:]?\s*(\d{1,2}[-:]\d{2}[-:]\d{2})",
        text,
        re.IGNORECASE | re.DOTALL,
    )
    if m:
        date_s = m.group(1)
        time_s = m.group(2).replace("-", ":")
        print(m, date_s, time_s)
        try:
            dt = dtparser.parse(f"{date_s} {time_s}", dayfirst=True)
            if timezone.is_naive(dt):
                dt = timezone.make_aware(dt, timezone.get_current_timezone())
            return dt
        except Exception:
            pass

    # generic: any date maybe with time
    m = re.search(r"(\d{1,2}[./-]\d{1,2}[./-]\d{2,4}(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?)", text)
    print(m)
    if not m:
        return None
    try:
        dt = dtparser.parse(m.group(1), dayfirst=True)
        if timezone.is_naive(dt):
            dt = timezone.make_aware(dt, timezone.get_current_timezone())
        return dt
    except Exception:
        return None

def _extract_last_amount_from_line(line: str) -> Optional[Decimal]:
    """Find the last number with 2 decimals in a line (supports comma decimals)."""
    if not line:
        return None
    matches = list(re.finditer(r"(\d+[.,]\d{2})", line))
    if not matches:
        return None
    m = matches[-1]
    val = _dec(m.group(1))

    # decide sign: trailing '-' or '-A' / '-B' after amount => negative
    tail = line[m.end():]
    if "-" in tail:
        val = -abs(val)
    return val

def extract_total_amount(text: str) -> Decimal:
    # Prefer a line that starts with TOTAL but not TOTAL TVA
    for line in (text or "").splitlines():
        ln = line.strip()
        if not ln:
            continue
        up = ln.upper()
        if up.startswith("TOTAL") and not up.startswith("TOTAL TVA"):
            amt = _extract_last_amount_from_line(ln)
            if amt is not None:
                return abs(amt)  # total should be positive
    # fallback
    # (sometimes OCR merges lines; search in whole text)
    m = re.search(r"\bTOTAL\b(?!\s*TVA)[^0-9]{0,15}([0-9]+[.,][0-9]{2})", text or "", re.IGNORECASE)
    if m:
        return abs(_dec(m.group(1)))
    return Decimal("0.00")

def extract_vat_amount(text: str) -> Decimal:
    # Prefer TOTAL TVA
    for line in (text or "").splitlines():
        ln = line.strip()
        if not ln:
            continue
        if re.match(r"^TOTAL\s+TVA\b", ln, re.IGNORECASE):
            amt = _extract_last_amount_from_line(ln)
            if amt is not None:
                return abs(amt)
    # fallback: try any VAT line
    m = re.search(r"\bTVA\b[^0-9]{0,15}([0-9]+[.,][0-9]{2})", text or "", re.IGNORECASE)
    if m:
        return abs(_dec(m.group(1)))
    return Decimal("0.00")

def detect_payment_method(text: str) -> str:
    t = (text or "").upper()
    has_card = "TRANZACTIE CARD" in t or re.search(r"\bCARD\b", t) is not None
    has_cash = re.search(r"\bCASH\b|\bNUMERAR\b", t) is not None
    if has_card and not has_cash:
        return "CARD"
    if has_cash and not has_card:
        return "CASH"
    if has_card and has_cash:
        return "MIXED"
    return ""

# ----------------------------
# Item parsing
# ----------------------------

def _looks_like_lidl_ro(text: str) -> bool:
    t = (text or "").lower()
    return ("buc x" in t) and ("lidl" in t) and (("lei" in t) or ("ron" in t))

def _parse_name_amount_line(line: str) -> Tuple[str, Optional[Decimal]]:
    """Parse lines like: 'Migdale de California 380,70 B'"""
    if not line:
        return "", None
    # Remove VAT category letter at end (A/B) if present
    ln = line.strip()
    ln = re.sub(r"\s+[AB]$", "", ln)
    amt = _extract_last_amount_from_line(ln)
    if amt is None:
        return ln, None
    # name is everything before the last amount occurrence
    m = list(re.finditer(r"(\d+[.,]\d{2})", ln))[-1]
    name = ln[:m.start()].strip()
    return normalize_name(name), amt

def parse_items_lidl_ro(text: str) -> List[ParsedItem]:
    lines = [ln.rstrip() for ln in (text or "").splitlines()]
    items: List[ParsedItem] = []

    qty_rx = re.compile(r"^\s*(\d+(?:[.,]\d+)?)\s+BUC\s*x\s*(\d+[.,]\d{2})\s*$", re.IGNORECASE)

    stop_rx = re.compile(r"^(SUBTOTAL|TOTAL\b)", re.IGNORECASE)
    promo_rx = re.compile(r"^(PV\s+|REDUCERE\b)", re.IGNORECASE)

    i = 0
    pos = 1
    last_promo: Optional[str] = None

    while i < len(lines):
        line = lines[i].strip()
        if not line:
            i += 1
            continue

        if stop_rx.match(line):
            break

        # capture promo text to attach to following DISCOUNT
        if promo_rx.match(line):
            last_promo = normalize_name(line)
            i += 1
            continue

        # discount line can be:
        # - "DISCOUNT 95,10-B"
        # - "DISCOUNT" (amount on next line)
        if re.match(r"^DISCOUNT\b", line, re.IGNORECASE):
            amt = _extract_last_amount_from_line(line)
            if amt is None:
                # look ahead for amount-only line
                j = i + 1
                while j < len(lines) and not lines[j].strip():
                    j += 1
                if j < len(lines):
                    amt = _extract_last_amount_from_line(lines[j].strip())
                    i = j  # consume amount line
            if amt is not None:
                amt = -abs(amt)  # discount always negative
                name = "DISCOUNT"
                if last_promo:
                    name = f"DISCOUNT ({last_promo})"
                    last_promo = None
                items.append(ParsedItem(
                    name_raw=name,
                    name_norm=normalize_name(name.lower()),
                    quantity=Decimal("1.000"),
                    unit_price=amt,
                    line_total=amt,
                    position=pos,
                ))
                pos += 1
            i += 1
            continue

        # quantity line
        m_qty = qty_rx.match(line)
        if m_qty:
            qty = _dec(m_qty.group(1))
            unit_price = _dec(m_qty.group(2))

            # next non-empty line should be product name + amount
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j >= len(lines):
                break

            name_line = lines[j].strip()
            name, amt = _parse_name_amount_line(name_line)

            # if we couldn't parse amount, fall back to qty*price
            if amt is None:
                amt = (qty * unit_price).quantize(Decimal("0.01"))

            items.append(ParsedItem(
                name_raw=name or normalize_name(name_line),
                name_norm=normalize_name((name or name_line).lower()),
                quantity=qty,
                unit_price=unit_price,
                line_total=amt,
                position=pos,
            ))
            pos += 1
            i = j + 1
            continue

        # Sometimes OCR merges qty + name on one line; fallback: try to parse amount at end as a generic item
        name, amt = _parse_name_amount_line(line)
        if amt is not None and name and not stop_rx.match(name):
            # heuristic: treat as qty=1 line item
            items.append(ParsedItem(
                name_raw=name,
                name_norm=normalize_name(name.lower()),
                quantity=Decimal("1.000"),
                unit_price=amt,
                line_total=amt,
                position=pos,
            ))
            pos += 1

        i += 1

    return items

def parse_items_generic(text: str) -> List[ParsedItem]:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    items: List[ParsedItem] = []
    pos = 1

    # patterns:
    # 1) "Milk 2 x 34.50 69.00"
    rx1 = re.compile(r"^(.+?)\s+(\d+(?:[.,]\d+)?)\s*[xх]\s*(\d+[.,]\d{2})\s+(\d+[.,]\d{2})$")
    # 2) "Bread 25.00" (line total only)
    rx2 = re.compile(r"^(.+?)\s+(\d+[.,]\d{2})$")

    skip_keywords = re.compile(r"(SUBTOTAL|TOTAL|TVA|VAT|ПДВ|ФІСКАЛ|КАСИР|ЧЕК|ТЕРМІНАЛ|РЕШТА|ЗНИЖК|DISCOUNT)", re.IGNORECASE)

    for ln in lines:
        if skip_keywords.search(ln):
            continue

        m1 = rx1.match(ln)
        if m1:
            name = normalize_name(m1.group(1))
            qty = _dec(m1.group(2))
            price = _dec(m1.group(3))
            total = _dec(m1.group(4))
            items.append(ParsedItem(
                name_raw=name,
                name_norm=normalize_name(name.lower()),
                quantity=qty,
                unit_price=price,
                line_total=total,
                position=pos,
            ))
            pos += 1
            continue

        m2 = rx2.match(ln)
        if m2:
            name = normalize_name(m2.group(1))
            total = _dec(m2.group(2))
            items.append(ParsedItem(
                name_raw=name,
                name_norm=normalize_name(name.lower()),
                quantity=Decimal("1.000"),
                unit_price=total,
                line_total=total,
                position=pos,
            ))
            pos += 1
            continue

    return items

def parse_items(text: str) -> List[ParsedItem]:
    if _looks_like_lidl_ro(text):
        items = parse_items_lidl_ro(text)
        if items:
            return items
    return parse_items_generic(text)

# ----------------------------
# Receipt parsing
# ----------------------------

def parse_store(text: str) -> Tuple[str, str]:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return "", ""

    store_name = lines[0]
    addr_parts: List[str] = []
    for ln in lines[1:6]:  # usually enough for header
        if re.search(r"(COD\s+FISCAL|C\.I\.F\.|CIF|BON\s+FISCAL)", ln, re.IGNORECASE):
            break
        # likely address lines contain digits or street keywords
        if re.search(r"(STRADA|BULEVARD|BD\b|NR\b|\d{4,}|SUCEAVA|SIRET|JUDET|SECTOR)", ln, re.IGNORECASE) or re.search(r"\d", ln):
            addr_parts.append(ln)
        else:
            # still may be address continuation
            addr_parts.append(ln)
    store_address = ", ".join(addr_parts[:3])
    return store_name, store_address

def parse_receipt(text: str) -> ParsedReceipt:
    text = text or ""

    cleaned = re.sub(r"\u0000", "", text)
    cleaned = re.sub(r"[\t\r]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    language = detect_language(cleaned)
    currency = detect_currency(cleaned)

    purchased_at = parse_datetime(text)

    total_amount = extract_total_amount(text)
    vat_amount = extract_vat_amount(text)

    store_name, store_address = parse_store(text)

    payment_method = detect_payment_method(text)

    parser = ReceiptParser(text)
    items, errors = parser.parse()

    return ParsedReceipt(
        language=language,
        store_name=store_name,
        store_address=store_address,
        purchased_at=purchased_at,
        currency=currency,
        payment_method=payment_method,
        vat_amount=vat_amount,
        total_amount=total_amount,
        items=items,
        inline_errors = errors
    )
