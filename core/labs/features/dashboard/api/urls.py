"""URL configuration for the dashboard HTTP API."""

from django.urls import path

from .views import (
    DashboardBenchDetailAPIView,
    DashboardBuildingDetailAPIView,
    DashboardBuildingListAPIView,
    DashboardComputerRdpFileAPIView,
    DashboardOverviewAPIView,
    DashboardRoomListAPIView,
    DashboardSummaryAPIView,
)

urlpatterns = [
    path("dashboard/buildings", DashboardBuildingListAPIView.as_view(), name="dashboard-building-list"),
    path(
        "dashboard/buildings/<int:building_id>",
        DashboardBuildingDetailAPIView.as_view(),
        name="dashboard-building-detail",
    ),
    path("dashboard/rooms", DashboardRoomListAPIView.as_view(), name="dashboard-room-list"),
    path("dashboard", DashboardOverviewAPIView.as_view(), name="dashboard-overview"),
    path("dashboard/summary", DashboardSummaryAPIView.as_view(), name="dashboard-summary"),
    path(
        "dashboard/benches/<int:bench_id>",
        DashboardBenchDetailAPIView.as_view(),
        name="dashboard-bench-detail",
    ),
    path(
        "dashboard/computers/<int:equipment_id>/rdp-file",
        DashboardComputerRdpFileAPIView.as_view(),
        name="dashboard-computer-rdp-file",
    ),
]
