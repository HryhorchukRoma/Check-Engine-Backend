from decimal import Decimal
from django.db.models import Sum, Count
from django.db.models.functions import TruncDate
from django.utils import timezone
from rest_framework import permissions, status, generics
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.generics import RetrieveUpdateDestroyAPIView

from .models import Receipt, ReceiptItem
from .serializers import ReceiptDetailSerializer, ReceiptPatchSerializer, ReceiptListSerializer
from .services.ocr import TesseractOcrProvider, StubOcrProvider
from .services.parsing import parse_receipt
from .services.exporting import build_export_workbook

from django.conf import settings
from django.http import HttpResponse

from .models import Receipt, ReceiptItem, InventoryItem
from .serializers import (
    ReceiptDetailSerializer,
    ReceiptPatchSerializer,
    ReceiptListSerializer,
    InventoryItemSerializer,
)
from .services.inventory import add_receipt_item_to_inventory


def _get_ocr_provider():
    provider = getattr(settings, "OCR_PROVIDER", "tesseract")
    if provider == "stub":
        return StubOcrProvider()
    return TesseractOcrProvider(tesseract_cmd=getattr(settings, "TESSERACT_CMD", ""), lang=getattr(settings, "TESSERACT_LANG", "eng"))


class ReceiptUploadAPIView(APIView):
    """
    POST /api/receipt/upload
    multipart/form-data: file=<jpg/png>

    Flow:
      - create receipt pending
      - OCR
      - parse
      - save receipt fields + items
      - return ReceiptDetail
    """
    parser_classes = [MultiPartParser, FormParser]
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        file = request.FILES.get("file")
        if not file:
            return Response({"detail": "Поле 'file' обов'язкове."}, status=status.HTTP_400_BAD_REQUEST)

        if file.content_type not in ("image/jpeg", "image/png"):
            return Response({"detail": "Дозволені лише JPG/PNG."}, status=status.HTTP_400_BAD_REQUEST)

        # Size limit (dev default 10MB)
        max_mb = 10
        if file.size > max_mb * 1024 * 1024:
            return Response({"detail": f"Файл завеликий. Макс {max_mb}MB."}, status=status.HTTP_400_BAD_REQUEST)

        receipt = Receipt.objects.create(image=file, status="pending")

        try:
            ocr = _get_ocr_provider()
            ocr_res = ocr.recognize(receipt.image.path)
            receipt.raw_text = (ocr_res.text or "").strip()

            parsed = parse_receipt(receipt.raw_text)

            receipt.language = parsed.language
            receipt.store_name = parsed.store_name
            receipt.store_address = parsed.store_address
            receipt.purchased_at = parsed.purchased_at
            receipt.currency = parsed.currency
            receipt.payment_method = parsed.payment_method
            receipt.vat_amount = parsed.vat_amount
            receipt.total_amount = parsed.total_amount
            receipt.inline_errors = parsed.inline_errors

            # Replace items for this receipt (fresh parse)
            receipt.items.all().delete()
            for it in parsed.items:
                receipt_item = ReceiptItem.objects.create(
                    receipt=receipt,
                    name_raw=it.name_raw,
                    name_norm=it.name_norm,
                    quantity=it.quantity,
                    unit_price=it.unit_price,
                    line_total=it.line_total,
                    discount=getattr(it, "discount", Decimal("0.00")),
                    position=it.position,
                )

                add_receipt_item_to_inventory(receipt_item)

            receipt.items_count = receipt.items.count()

            # If parser didn't find total, compute from items as fallback
            if receipt.total_amount == 0 and receipt.items_count > 0:
                receipt.total_amount = receipt.items.aggregate(s=Sum("line_total"))["s"] or 0

            receipt.status = "success"
            receipt.save()

        except Exception as e:
            receipt.status = "failed"
            receipt.error = str(e)
            receipt.save()
            return Response(ReceiptDetailSerializer(receipt).data, status=status.HTTP_201_CREATED)

        return Response(ReceiptDetailSerializer(receipt).data, status=status.HTTP_201_CREATED)


class ReceiptRetrievePatchAPIView(RetrieveUpdateDestroyAPIView):
    queryset = Receipt.objects.all()
    permission_classes = [permissions.AllowAny]

    def get_serializer_class(self):
        if self.request.method.lower() == "patch":
            return ReceiptPatchSerializer
        return ReceiptDetailSerializer

    def patch(self, request, *args, **kwargs):
        return self.partial_update(request, *args, **kwargs)


class ReceiptsListAPIView(generics.ListAPIView):
    queryset = Receipt.objects.all().order_by("-created_at")
    serializer_class = ReceiptListSerializer
    permission_classes = [permissions.AllowAny]

    def get_queryset(self):
        qs = super().get_queryset()
        store = self.request.query_params.get("store")
        date_from = self.request.query_params.get("date_from")
        date_to = self.request.query_params.get("date_to")
        min_total = self.request.query_params.get("min_total")
        max_total = self.request.query_params.get("max_total")

        if store:
            qs = qs.filter(store_name__icontains=store)

        if date_from:
            # expecting YYYY-MM-DD
            try:
                dt = timezone.datetime.fromisoformat(date_from)
                if timezone.is_naive(dt):
                    dt = timezone.make_aware(dt, timezone.get_current_timezone())
                qs = qs.filter(purchased_at__date__gte=dt.date())
            except Exception:
                pass

        if date_to:
            try:
                dt = timezone.datetime.fromisoformat(date_to)
                if timezone.is_naive(dt):
                    dt = timezone.make_aware(dt, timezone.get_current_timezone())
                qs = qs.filter(purchased_at__date__lte=dt.date())
            except Exception:
                pass

        if min_total:
            try:
                qs = qs.filter(total_amount__gte=min_total)
            except Exception:
                pass

        if max_total:
            try:
                qs = qs.filter(total_amount__lte=max_total)
            except Exception:
                pass

        return qs


class InventoryListAPIView(generics.ListAPIView):
    serializer_class = InventoryItemSerializer
    permission_classes = [permissions.AllowAny]

    def get_queryset(self):
        qs = InventoryItem.objects.all().order_by("canonical_name")

        search = self.request.query_params.get("search")
        only_available = self.request.query_params.get("available")

        if search:
            qs = qs.filter(canonical_name__icontains=search)

        if only_available in ("1", "true", "True"):
            qs = qs.filter(stock_quantity__gt=0)

        return qs


class InventoryDetailAPIView(RetrieveUpdateDestroyAPIView):
    queryset = InventoryItem.objects.all()
    serializer_class = InventoryItemSerializer
    permission_classes = [permissions.AllowAny]


class AnalyticsAPIView(APIView):
    """
    GET /api/analytics?date_from=YYYY-MM-DD&date_to=YYYY-MM-DD
    Returns basic spending analytics.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        qs = Receipt.objects.filter(status="success")

        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")

        if date_from:
            try:
                dt = timezone.datetime.fromisoformat(date_from)
                qs = qs.filter(purchased_at__date__gte=dt.date())
            except Exception:
                pass
        if date_to:
            try:
                dt = timezone.datetime.fromisoformat(date_to)
                qs = qs.filter(purchased_at__date__lte=dt.date())
            except Exception:
                pass

        totals = qs.aggregate(
            receipts=Count("id"),
            total_spent=Sum("total_amount"),
            total_items=Sum("items_count"),
        )
        receipts_count = totals["receipts"] or 0
        total_spent = totals["total_spent"] or 0
        total_items = totals["total_items"] or 0
        avg_receipt = (total_spent / receipts_count) if receipts_count else 0

        by_day = (
            qs.exclude(purchased_at__isnull=True)
              .annotate(day=TruncDate("purchased_at"))
              .values("day")
              .annotate(total=Sum("total_amount"), receipts=Count("id"))
              .order_by("day")
        )

        return Response({
            "period": {"date_from": date_from or None, "date_to": date_to or None},
            "receipts": receipts_count,
            "items": int(total_items) if total_items is not None else 0,
            "total_spent": str(total_spent),
            "avg_receipt": str(avg_receipt),
            "by_day": [
                {"date": row["day"].isoformat(), "total": str(row["total"]), "receipts": row["receipts"]}
                for row in by_day
            ],
        })


class ExportReceiptsAPIView(APIView):
    """
    POST /api/receipt/export
    JSON:
      - {"receipt_ids": [1,2,3]}  OR  {"receipt_id": 1}
    Returns xlsx file.
    """
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        receipt_ids = request.data.get("receipt_ids")
        receipt_id = request.data.get("receipt_id")

        if receipt_id and not receipt_ids:
            receipt_ids = [receipt_id]

        if not receipt_ids or not isinstance(receipt_ids, list):
            return Response({"detail": "Передай receipt_ids: [..] або receipt_id."}, status=status.HTTP_400_BAD_REQUEST)

        receipts = list(Receipt.objects.filter(id__in=receipt_ids).prefetch_related("items"))
        if not receipts:
            return Response({"detail": "Чеки не знайдено."}, status=status.HTTP_404_NOT_FOUND)

        xlsx_bytes = build_export_workbook(receipts)

        resp = HttpResponse(
            xlsx_bytes,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        resp["Content-Disposition"] = 'attachment; filename="receipts_export.xlsx"'
        return resp
