"""What is connected to what: ``/equipment-connections`` and the connections of one unit and of one bench."""

from typing import Any

from drf_api_contracts import OperationContract, ResponseContract
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response

from core.common.api.api_views import AppListAPIView
from core.common.api.pagination import PageNumberQuerySerializer, ResultsSetPagination
from core.common.api.summary_serializers import RelationSerializer, choice_field, embedded_resource
from core.labs.features.base.serializers import NamedReferenceSerializer
from core.labs.models.resource.equipment.connection import (
    CONNECTION_CABLE_LABEL_MAX_LENGTH,
    CONNECTION_NOTE_MAX_LENGTH,
    CONNECTION_PORT_MAX_LENGTH,
    EquipmentConnectionEndReason,
    EquipmentConnectionType,
)

from ..application.connections import (
    ConnectEquipmentInput,
    connect_equipment,
    disconnect_equipment,
    update_connection,
)
from ..queries.connections import (
    BENCH_CONNECTIONS_CAP,
    bench_connections,
    equipment_connections,
    get_connection,
    placement_of,
)
from .common import EquipmentAPIView
from .serializers import EquipmentPlacementSerializer

# Serializers -------------------------------------------------------------------------------------


class EquipmentConnectionSerializer(serializers.Serializer):
    """One cable, lead or radio link between two units; active while ``disconnected_at`` is null."""

    id = serializers.IntegerField(read_only=True)
    source = RelationSerializer(
        read_only=True, help_text="The supply (power), the host (data) or the unit that sends (video, signals)."
    )
    target = RelationSerializer(
        read_only=True, help_text="The consumer (power), the device (data) or the unit that receives (video, signals)."
    )
    connection_type = choice_field(EquipmentConnectionType.choices)
    source_port = serializers.CharField(read_only=True)
    target_port = serializers.CharField(read_only=True)
    cable_label = serializers.CharField(read_only=True)
    note = serializers.CharField(read_only=True)
    connected_at = serializers.DateTimeField(read_only=True)
    disconnected_at = serializers.DateTimeField(read_only=True, allow_null=True)
    end_reason = choice_field(EquipmentConnectionEndReason.choices, allow_null=True)


@embedded_resource
class ConnectedEquipmentSerializer(serializers.Serializer):
    """A unit at one end of a connection, and where it is now."""

    id = serializers.IntegerField(read_only=True)
    uid = serializers.UUIDField(read_only=True)
    sku = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)
    category = NamedReferenceSerializer(source="kind.category", read_only=True)
    kind = NamedReferenceSerializer(read_only=True)
    placement = serializers.SerializerMethodField()

    @extend_schema_field(EquipmentPlacementSerializer(allow_null=True))
    def get_placement(self, unit: Any) -> dict[str, Any] | None:
        placement = placement_of(unit)
        return EquipmentPlacementSerializer(placement, context=self.context).data if placement else None


class UnitConnectionSerializer(EquipmentConnectionSerializer):
    """A connection seen from one unit."""

    connected_equipment = serializers.SerializerMethodField(help_text="The unit at the other end.")

    @extend_schema_field(ConnectedEquipmentSerializer)
    def get_connected_equipment(self, connection: Any) -> dict[str, Any]:
        far_end = connection.target if connection.source_id == connection.unit_id else connection.source
        return ConnectedEquipmentSerializer(far_end, context=self.context).data


@embedded_resource
class BenchConnectionUnitSerializer(ConnectedEquipmentSerializer):
    """A unit on the bench, or one that stands elsewhere (see ``placement``) and is connected to it."""

    other_benches = NamedReferenceSerializer(
        many=True, read_only=True, help_text="Other benches with a unit connected to this one."
    )


@embedded_resource
class BenchConnectionSerializer(EquipmentConnectionSerializer):
    """An active connection with an end on the bench."""


class BenchConnectionsSerializer(serializers.Serializer):
    bench = NamedReferenceSerializer(read_only=True)
    equipment = BenchConnectionUnitSerializer(
        many=True, read_only=True, help_text="Units on the bench first, then connected units from elsewhere."
    )
    connections = BenchConnectionSerializer(many=True, read_only=True, help_text="Active connections only.")
    is_truncated = serializers.BooleanField(
        read_only=True,
        help_text=f"The bench has more than {BENCH_CONNECTIONS_CAP} units or connections; the rest is left out.",
    )


class EquipmentConnectionLabelsSerializer(serializers.Serializer):
    """What can change on a connection. Another end or type is a new connection."""

    source_port = serializers.CharField(required=False, allow_blank=True, max_length=CONNECTION_PORT_MAX_LENGTH)
    target_port = serializers.CharField(required=False, allow_blank=True, max_length=CONNECTION_PORT_MAX_LENGTH)
    cable_label = serializers.CharField(required=False, allow_blank=True, max_length=CONNECTION_CABLE_LABEL_MAX_LENGTH)
    note = serializers.CharField(required=False, allow_blank=True, max_length=CONNECTION_NOTE_MAX_LENGTH)


class EquipmentConnectionWriteSerializer(EquipmentConnectionLabelsSerializer):
    source_id = serializers.IntegerField(
        min_value=1, help_text="The supply (power), the host (data) or the unit that sends (video, signals)."
    )
    target_id = serializers.IntegerField(
        min_value=1, help_text="The consumer (power), the device (data) or the unit that receives (video, signals)."
    )
    connection_type = serializers.ChoiceField(choices=EquipmentConnectionType.choices)


class UnitConnectionQuerySerializer(PageNumberQuerySerializer):
    include_ended = serializers.BooleanField(
        required=False, default=False, help_text="Also list connections that have ended, after the active ones."
    )


# Views -------------------------------------------------------------------------------------------


class BenchConnectionsAPIView(EquipmentAPIView):
    """The units of a bench and every active connection with an end on it, for a diagram.

    A unit that stands elsewhere is listed when it is connected to one on this bench.
    """

    get_contract = OperationContract(
        success=ResponseContract.success("BenchConnections", BenchConnectionsSerializer),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request: Request, bench_id: int, *args, **kwargs) -> Response:
        return self.respond(bench_connections(bench_id=bench_id))


class UnitConnectionListAPIView(AppListAPIView, EquipmentAPIView):
    """One unit's connections in both directions: active ones first, ended ones on request."""

    pagination_class = ResultsSetPagination
    get_contract = OperationContract(
        query=UnitConnectionQuerySerializer,
        success=ResponseContract.paginated("UnitConnectionList", UnitConnectionSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request: Request, equipment_id: int, *args, **kwargs) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        return self.list_response_sync(
            equipment_connections(equipment_id=equipment_id, include_ended=(query or {}).get("include_ended", False))
        )


class EquipmentConnectionCreateAPIView(EquipmentAPIView):
    """Connect two units: at least one on a bench, the other on a bench, at a station or in a room.

    Sending the same connection again returns it. The same units and type in the other direction, or the same
    ports with another label or note, are a conflict.
    """

    documents_created_location = True

    post_contract = OperationContract(
        request=EquipmentConnectionWriteSerializer,
        success=ResponseContract.created("EquipmentConnectionCreated", EquipmentConnectionSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(status.HTTP_422_UNPROCESSABLE_ENTITY),
        conflict=ResponseContract.conflict(),
    )

    def handle_post(self, request: Request, *args, **kwargs) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        if serializer is None:
            raise TypeError("Request validation returned no serializer.")
        connection = connect_equipment(ConnectEquipmentInput(**serializer.validated_data), actor=self.acting_user)
        return self.respond(get_connection(connection_id=connection.pk))


class EquipmentConnectionDetailAPIView(EquipmentAPIView):
    """One connection, active or ended. PATCH changes its ports, cable label or note while it is active."""

    get_contract = OperationContract(
        success=ResponseContract.success("EquipmentConnectionDetail", EquipmentConnectionSerializer),
        not_found=ResponseContract.not_found(),
    )
    patch_contract = OperationContract(
        request=EquipmentConnectionLabelsSerializer,
        success=ResponseContract.success("EquipmentConnectionUpdated", EquipmentConnectionSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(status.HTTP_422_UNPROCESSABLE_ENTITY),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_get(self, request: Request, connection_id: int, *args, **kwargs) -> Response:
        return self.respond(get_connection(connection_id=connection_id))

    def handle_patch(self, request: Request, connection_id: int, *args, **kwargs) -> Response:
        serializer, error = self.validate_request(partial=True)
        if error is not None:
            return error
        if serializer is None:
            raise TypeError("Request validation returned no serializer.")
        update_connection(connection_id, serializer.validated_data, actor=self.acting_user)
        return self.respond(get_connection(connection_id=connection_id))


class EquipmentConnectionDisconnectAPIView(EquipmentAPIView):
    """End a connection; it stays in both units' history. Repeating it changes nothing."""

    post_contract = OperationContract(
        success=ResponseContract.success("EquipmentConnectionEnded", EquipmentConnectionSerializer),
        not_found=ResponseContract.not_found(),
    )

    def handle_post(self, request: Request, connection_id: int, *args, **kwargs) -> Response:
        disconnect_equipment(connection_id, actor=self.acting_user)
        return self.respond(get_connection(connection_id=connection_id))


__all__ = (
    "BenchConnectionsAPIView",
    "EquipmentConnectionCreateAPIView",
    "EquipmentConnectionDetailAPIView",
    "EquipmentConnectionDisconnectAPIView",
    "UnitConnectionListAPIView",
)
