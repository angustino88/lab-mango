"""Slashless URL routes for 3D DCIM facility topology."""

from django.urls import path

from .views import (
    DcimContainmentZoneDetailAPIView,
    DcimLinkDetailAPIView,
    DcimNodeDetailAPIView,
    RoomDcimContainmentZoneCreateAPIView,
    RoomDcimLinkCreateAPIView,
    RoomDcimNodeCreateAPIView,
    RoomDcimTopologyAPIView,
    RoomDcimTopologyBootstrapAPIView,
)

urlpatterns = [
    path(
        "rooms/<int:room_id>/dcim-topology",
        RoomDcimTopologyAPIView.as_view(),
        name="room-dcim-topology",
    ),
    path(
        "rooms/<int:room_id>/dcim-topology/actions/bootstrap",
        RoomDcimTopologyBootstrapAPIView.as_view(),
        name="room-dcim-topology-bootstrap",
    ),
    path(
        "rooms/<int:room_id>/dcim-nodes",
        RoomDcimNodeCreateAPIView.as_view(),
        name="room-dcim-node-create",
    ),
    path(
        "dcim-nodes/<int:node_id>",
        DcimNodeDetailAPIView.as_view(),
        name="dcim-node-detail",
    ),
    path(
        "rooms/<int:room_id>/dcim-links",
        RoomDcimLinkCreateAPIView.as_view(),
        name="room-dcim-link-create",
    ),
    path(
        "dcim-links/<int:link_id>",
        DcimLinkDetailAPIView.as_view(),
        name="dcim-link-detail",
    ),
    path(
        "rooms/<int:room_id>/dcim-containment-zones",
        RoomDcimContainmentZoneCreateAPIView.as_view(),
        name="room-dcim-containment-zone-create",
    ),
    path(
        "dcim-containment-zones/<int:zone_id>",
        DcimContainmentZoneDetailAPIView.as_view(),
        name="dcim-containment-zone-detail",
    ),
]
