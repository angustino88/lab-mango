"""URL configuration for the dashboard HTTP API."""

from django.urls import path

from .views import (
    DashboardBenchDetailAPIView,
    DashboardOverviewAPIView,
    DashboardRoomListAPIView,
    DashboardSummaryAPIView,
)

urlpatterns = [
    path("dashboard/rooms", DashboardRoomListAPIView.as_view(), name="dashboard-room-list"),
    path("dashboard", DashboardOverviewAPIView.as_view(), name="dashboard-overview"),
    path("dashboard/summary", DashboardSummaryAPIView.as_view(), name="dashboard-summary"),
    path(
        "dashboard/benches/<int:bench_id>",
        DashboardBenchDetailAPIView.as_view(),
        name="dashboard-bench-detail",
    ),
]
