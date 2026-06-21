from django.urls import path

from .views import (
    ReceiptUploadAPIView,
    ReceiptRetrievePatchAPIView,
    ReceiptsListAPIView,
    AnalyticsAPIView,
    ExportReceiptsAPIView,
    InventoryListAPIView,
    InventoryDetailAPIView,
)

urlpatterns = [
    path("receipt/upload", ReceiptUploadAPIView.as_view(), name="receipt-upload"),

    path("receipt/<int:pk>", ReceiptRetrievePatchAPIView.as_view(), name="receipt-detail"),
    path("receipts", ReceiptsListAPIView.as_view(), name="receipts-list"),

    path("analytics", AnalyticsAPIView.as_view(), name="analytics"),
    path("receipt/export", ExportReceiptsAPIView.as_view(), name="receipt-export"),

    path("inventory", InventoryListAPIView.as_view(), name="inventory-list"),
    path("inventory/<int:pk>", InventoryDetailAPIView.as_view(), name="inventory-detail"),
]