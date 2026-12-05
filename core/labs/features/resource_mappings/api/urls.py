"""Slashless URL routes for resource mapping reads."""

from django.urls import path

from .views import (
    BenchMappingAPIView,
    BenchMappingListAPIView,
    DashboardRoomLayoutAPIView,
    EquipmentMappingAPIView,
    RoomMappingAPIView,
    StationMappingAPIView,
)

urlpatterns = [
    path(
        "dashboard/rooms/<int:resource_id>/layout", DashboardRoomLayoutAPIView.as_view(), name="dashboard-room-layout"
    ),
    path("resource-mappings", BenchMappingListAPIView.as_view(), name="bench-mapping-list"),
    path("rooms/<int:resource_id>/mapping", RoomMappingAPIView.as_view(), name="room-mapping"),
    path("stations/<int:resource_id>/mapping", StationMappingAPIView.as_view(), name="station-mapping"),
    path("benches/<int:resource_id>/mapping", BenchMappingAPIView.as_view(), name="bench-mapping"),
    path("equipment/<int:resource_id>/mapping", EquipmentMappingAPIView.as_view(), name="equipment-mapping"),
]
