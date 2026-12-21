"""URL configuration for the expense HTTP API."""
from django.urls import path

from .views import (
    ExpenseListCreateAPIView,
    ExpensePaymentListCreateAPIView,
    FinancialReportAPIView,
    FinancialReportItemsAPIView,
    RoomExpenseListCreateAPIView,
    RoomFinancialReportAPIView,
    RoomFinancialReportItemsAPIView,
)

urlpatterns = [
    path(
        "expenses",
        ExpenseListCreateAPIView.as_view(),
        name="expense-list",
    ),
    path(
        "rooms/<int:room_id>/expenses",
        RoomExpenseListCreateAPIView.as_view(),
        name="room-expense-list",
    ),
    path(
        "rooms/<int:room_id>/expenses/report",
        RoomFinancialReportAPIView.as_view(),
        name="room-financial-report",
    ),
    path(
        "rooms/<int:room_id>/expenses/report/items",
        RoomFinancialReportItemsAPIView.as_view(),
        name="room-financial-report-items",
    ),
    path(
        "expenses/<int:expense_id>/payments",
        ExpensePaymentListCreateAPIView.as_view(),
        name="expense-payment-list",
    ),
    path(
        "expenses/report",
        FinancialReportAPIView.as_view(),
        name="expense-financial-report",
    ),
    path(
        "expenses/report/items",
        FinancialReportItemsAPIView.as_view(),
        name="expense-financial-report-items",
    ),
]
