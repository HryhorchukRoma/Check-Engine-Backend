from io import BytesIO
from typing import Iterable, Optional, Sequence
from openpyxl import Workbook
from openpyxl.utils import get_column_letter

from ..models import Receipt

def build_export_workbook(receipts: Sequence[Receipt]) -> bytes:
    wb = Workbook()

    ws_r = wb.active
    ws_r.title = "Receipts"
    ws_r.append([
        "Receipt ID", "Store", "Address", "Purchased At",
        "Currency", "Payment", "VAT", "Total", "Items Count", "Status", "Created At"
    ])

    for r in receipts:
        ws_r.append([
            r.id,
            r.store_name,
            r.store_address,
            r.purchased_at.isoformat() if r.purchased_at else "",
            r.currency,
            r.payment_method,
            str(r.vat_amount),
            str(r.total_amount),
            r.items_count,
            r.status,
            r.created_at.isoformat() if r.created_at else "",
        ])

    # Items sheet
    ws_i = wb.create_sheet("Items")
    ws_i.append([
        "Receipt ID", "Item ID", "Position", "Name", "Name (norm)",
        "Qty", "Unit Price", "Discount", "Line Total"
    ])
    for r in receipts:
        for it in r.items.all().order_by("position", "id"):
            ws_i.append([
                r.id,
                it.id,
                it.position,
                it.name_raw,
                it.name_norm,
                str(it.quantity),
                str(it.unit_price),
                str(it.line_total),
                str(it.discount),
            ])

    # Auto width
    for ws in (ws_r, ws_i):
        for col in range(1, ws.max_column + 1):
            max_len = 0
            for row in ws.iter_rows(min_row=1, max_row=ws.max_row, min_col=col, max_col=col):
                for cell in row:
                    if cell.value is None:
                        continue
                    max_len = max(max_len, len(str(cell.value)))
            ws.column_dimensions[get_column_letter(col)].width = min(max_len + 2, 60)

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
