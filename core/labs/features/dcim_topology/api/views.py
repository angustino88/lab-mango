"""Thin HTTP views for 3D DCIM facility topology management and reads."""

from __future__ import annotations

from drf_api_contracts import OperationContract, ResponseContract
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from core.common.api.permissions import HasAPIKeyAccess, api_key_writes_enabled
from core.common.cache import compute_strong_etag, etag_matches
from core.common.domain.errors import InvalidQuery
from core.labs.features.base import CommandAPIView, operation
from core.labs.features.base.access import DCIM_TOPOLOGY_ACCESS, LAB_OPERATIONS_ACCESS
from core.users.public import LabsPermission, has_permission

from ..application import (
    bootstrap_room_topology,
    create_dcim_containment_zone,
    create_dcim_link,
    create_dcim_node,
    delete_dcim_containment_zone,
    delete_dcim_link,
    delete_dcim_node,
    update_dcim_containment_zone,
    update_dcim_link,
    update_dcim_node,
)
from ..contracts import (
    UNSET,
    BootstrapRoomTopologyInput,
    CreateDcimContainmentZoneInput,
    CreateDcimLinkInput,
    CreateDcimNodeInput,
    DeleteDcimContainmentZoneInput,
    DeleteDcimLinkInput,
    DeleteDcimNodeInput,
    UpdateDcimContainmentZoneInput,
    UpdateDcimLinkInput,
    UpdateDcimNodeInput,
)
from ..queries import get_room_dcim_topology
from .serializers import (
    BootstrapRoomTopologySerializer,
    DcimContainmentZoneCreateSerializer,
    DcimContainmentZoneSerializer,
    DcimContainmentZoneUpdateSerializer,
    DcimLinkCreateSerializer,
    DcimLinkSerializer,
    DcimLinkUpdateSerializer,
    DcimNodeCreateSerializer,
    DcimNodeSerializer,
    DcimNodeUpdateSerializer,
    RoomDcimTopologySerializer,
)


def _can_edit_topology(request: Request, view) -> bool:
    return has_permission(request.user, LabsPermission.LAB_OPERATIONS_MANAGE) or (
        api_key_writes_enabled() and HasAPIKeyAccess().has_permission(request, view)
    )


class RoomDcimTopologyAPIView(CommandAPIView):
    """Read the complete 3D DCIM facility topology (power chain, cooling, cabling, containment) for one room."""

    permission_classes = DCIM_TOPOLOGY_ACCESS
    schema_tags = ("DCIM Topology",)
    get_contract = OperationContract(
        success=ResponseContract.success("RoomDcimTopology", RoomDcimTopologySerializer),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request: Request, room_id: int) -> Response:
        if request.query_params:
            raise InvalidQuery("This endpoint accepts no query parameters.")
        payload = get_room_dcim_topology(room_id=room_id)
        payload["can_edit"] = _can_edit_topology(request, self)
        response = self.respond(payload)
        etag = compute_strong_etag(response.data)
        if etag_matches(request.headers.get("If-None-Match"), etag):
            response = Response(status=304)
        response["ETag"] = etag
        response["Cache-Control"] = "private, no-cache"
        return response


class RoomDcimTopologyBootstrapAPIView(CommandAPIView):
    """Idempotently scaffold a baseline 2N power chain, cooling units, fiber uplinks and containment for a room."""

    permission_classes = LAB_OPERATIONS_ACCESS
    schema_tags = ("DCIM Topology",)
    post_contract = operation(
        "RoomDcimTopologyBootstrap",
        RoomDcimTopologySerializer,
        request=BootstrapRoomTopologySerializer,
        forbidden=True,
    )

    def handle_post(self, request: Request, room_id: int) -> Response:
        if request.query_params:
            raise InvalidQuery("This endpoint accepts no query parameters.")
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        payload = bootstrap_room_topology(
            BootstrapRoomTopologyInput(room_id=room_id, is_replace=serializer.validated_data["is_replace"]),
            actor=self.acting_user,
        )
        payload["can_edit"] = _can_edit_topology(request, self)
        return self.respond(payload)


class RoomDcimNodeCreateAPIView(CommandAPIView):
    """Create a facility infrastructure node (UPS, PDU, Busway, CRAC/CRAH, Cable Tray, Patch Panel) in a room."""

    permission_classes = LAB_OPERATIONS_ACCESS
    schema_tags = ("DCIM Topology",)
    post_contract = operation(
        "DcimNodeCreate",
        DcimNodeSerializer,
        request=DcimNodeCreateSerializer,
        created=True,
        forbidden=True,
    )

    def handle_post(self, request: Request, room_id: int) -> Response:
        if request.query_params:
            raise InvalidQuery("This endpoint accepts no query parameters.")
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        node = create_dcim_node(
            CreateDcimNodeInput(room_id=room_id, **serializer.validated_data),
            actor=self.acting_user,
        )
        response = self.respond(node)
        response["Location"] = f"/api/labs/dcim-nodes/{node.pk}"
        return response


class DcimNodeDetailAPIView(CommandAPIView):
    """Update or remove a facility infrastructure node."""

    permission_classes = LAB_OPERATIONS_ACCESS
    schema_tags = ("DCIM Topology",)
    patch_contract = operation(
        "DcimNodeUpdate",
        DcimNodeSerializer,
        request=DcimNodeUpdateSerializer,
        forbidden=True,
    )
    delete_contract = operation("DcimNodeDelete", delete=True, forbidden=True)

    def handle_patch(self, request: Request, node_id: int) -> Response:
        if request.query_params:
            raise InvalidQuery("This endpoint accepts no query parameters.")
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        updates = {str(key): data.get(key, UNSET) for key in DcimNodeUpdateSerializer().fields}
        node = update_dcim_node(
            UpdateDcimNodeInput(node_id=node_id, **updates),
            actor=self.acting_user,
        )
        return self.respond(node)

    def handle_delete(self, request: Request, node_id: int) -> Response:
        if request.query_params:
            raise InvalidQuery("This endpoint accepts no query parameters.")
        delete_dcim_node(DeleteDcimNodeInput(node_id=node_id), actor=self.acting_user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class RoomDcimLinkCreateAPIView(CommandAPIView):
    """Create a directed power circuit, fiber/copper cable, or cooling loop inside a room."""

    permission_classes = LAB_OPERATIONS_ACCESS
    schema_tags = ("DCIM Topology",)
    post_contract = operation(
        "DcimLinkCreate",
        DcimLinkSerializer,
        request=DcimLinkCreateSerializer,
        created=True,
        forbidden=True,
    )

    def handle_post(self, request: Request, room_id: int) -> Response:
        if request.query_params:
            raise InvalidQuery("This endpoint accepts no query parameters.")
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        data = dict(serializer.validated_data)
        data["waypoints_mm"] = tuple(tuple(pt) for pt in data.get("waypoints_mm", []))
        link = create_dcim_link(CreateDcimLinkInput(room_id=room_id, **data), actor=self.acting_user)
        response = self.respond(link)
        response["Location"] = f"/api/labs/dcim-links/{link.pk}"
        return response


class DcimLinkDetailAPIView(CommandAPIView):
    """Update or remove a DCIM topology link."""

    permission_classes = LAB_OPERATIONS_ACCESS
    schema_tags = ("DCIM Topology",)
    patch_contract = operation(
        "DcimLinkUpdate",
        DcimLinkSerializer,
        request=DcimLinkUpdateSerializer,
        forbidden=True,
    )
    delete_contract = operation("DcimLinkDelete", delete=True, forbidden=True)

    def handle_patch(self, request: Request, link_id: int) -> Response:
        if request.query_params:
            raise InvalidQuery("This endpoint accepts no query parameters.")
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        data = dict(serializer.validated_data)
        if "waypoints_mm" in data:
            data["waypoints_mm"] = tuple(tuple(pt) for pt in data["waypoints_mm"])
        updates = {str(key): data.get(key, UNSET) for key in DcimLinkUpdateSerializer().fields}
        link = update_dcim_link(
            UpdateDcimLinkInput(link_id=link_id, **updates),
            actor=self.acting_user,
        )
        return self.respond(link)

    def handle_delete(self, request: Request, link_id: int) -> Response:
        if request.query_params:
            raise InvalidQuery("This endpoint accepts no query parameters.")
        delete_dcim_link(DeleteDcimLinkInput(link_id=link_id), actor=self.acting_user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class RoomDcimContainmentZoneCreateAPIView(CommandAPIView):
    """Create a hot/cold aisle thermal containment zone inside a room."""

    permission_classes = LAB_OPERATIONS_ACCESS
    schema_tags = ("DCIM Topology",)
    post_contract = operation(
        "DcimContainmentZoneCreate",
        DcimContainmentZoneSerializer,
        request=DcimContainmentZoneCreateSerializer,
        created=True,
        forbidden=True,
    )

    def handle_post(self, request: Request, room_id: int) -> Response:
        if request.query_params:
            raise InvalidQuery("This endpoint accepts no query parameters.")
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        zone = create_dcim_containment_zone(
            CreateDcimContainmentZoneInput(room_id=room_id, **serializer.validated_data),
            actor=self.acting_user,
        )
        response = self.respond(zone)
        response["Location"] = f"/api/labs/dcim-containment-zones/{zone.pk}"
        return response


class DcimContainmentZoneDetailAPIView(CommandAPIView):
    """Update or remove a thermal containment zone."""

    permission_classes = LAB_OPERATIONS_ACCESS
    schema_tags = ("DCIM Topology",)
    patch_contract = operation(
        "DcimContainmentZoneUpdate",
        DcimContainmentZoneSerializer,
        request=DcimContainmentZoneUpdateSerializer,
        forbidden=True,
    )
    delete_contract = operation("DcimContainmentZoneDelete", delete=True, forbidden=True)

    def handle_patch(self, request: Request, zone_id: int) -> Response:
        if request.query_params:
            raise InvalidQuery("This endpoint accepts no query parameters.")
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        updates = {str(key): data.get(key, UNSET) for key in DcimContainmentZoneUpdateSerializer().fields}
        zone = update_dcim_containment_zone(
            UpdateDcimContainmentZoneInput(zone_id=zone_id, **updates),
            actor=self.acting_user,
        )
        return self.respond(zone)

    def handle_delete(self, request: Request, zone_id: int) -> Response:
        if request.query_params:
            raise InvalidQuery("This endpoint accepts no query parameters.")
        delete_dcim_containment_zone(DeleteDcimContainmentZoneInput(zone_id=zone_id), actor=self.acting_user)
        return Response(status=status.HTTP_204_NO_CONTENT)
