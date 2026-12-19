"""Shared interactive 3D storage layout (drawers, shelves, lockers) for one station."""

from drf_api_contracts import OperationContract, ResponseContract
from rest_framework import serializers
from rest_framework.response import Response

from core.common.api.permissions import HasAPIKeyAccess, api_key_writes_enabled
from core.common.api.strict_json import StrictObjectJSONParser
from core.common.api.summary_serializers import choice_field, embedded_resource
from core.common.cache import compute_strong_etag, etag_matches
from core.common.domain.errors import InvalidQuery, ValidationFailed
from core.labs.features.base import CommandAPIView
from core.labs.features.base.access import STATION_STORAGE_LAYOUT_ACCESS
from core.labs.features.equipment.public import (
    DIMENSIONS_SOURCE_CHOICES,
    SaveStationStorageLayoutInput,
    get_station_storage_layout,
    save_station_storage_layout,
)
from core.labs.features.locations.api.schema import IF_MATCH
from core.users.public import LabsPermission, has_permission

# ENU-1: the spec values the storage layout sends, each as {value, label}.
COMPARTMENT_KIND_CHOICES = (("drawer", "Drawer"), ("shelf", "Shelf"), ("locker", "Locker"), ("tray", "Tray"))
ACTUATOR_KIND_CHOICES = (("slide", "Slide"), ("hinge", "Hinge"))
SPEC_SOURCE_CHOICES = (("visual_model", "Visual model"), ("fallback", "Fallback"))


class StorageLayoutPositionSerializer(serializers.Serializer):
    x_mm = serializers.IntegerField(min_value=0, max_value=10000)
    y_mm = serializers.IntegerField(min_value=0, max_value=10000)
    rotation_deg = serializers.IntegerField(min_value=0, max_value=359)


class StorageLayoutPlacementSerializer(serializers.Serializer):
    equipment_id = serializers.IntegerField(min_value=1)
    assignment_id = serializers.IntegerField(min_value=1)
    compartment_id = serializers.CharField(allow_null=True, allow_blank=False, max_length=64)
    position = StorageLayoutPositionSerializer(allow_null=True)


class StorageLayoutWriteSerializer(serializers.Serializer):
    version = serializers.IntegerField(min_value=0)
    revision = serializers.CharField(min_length=1, max_length=64)
    items: serializers.ListSerializer = serializers.ListSerializer(
        child=StorageLayoutPlacementSerializer(), max_length=200
    )


class StorageLayoutFootprintSerializer(serializers.Serializer):
    width = serializers.FloatField()
    depth = serializers.FloatField()


class StorageLayoutItemSerializer(StorageLayoutPlacementSerializer):
    sku = serializers.CharField()
    name = serializers.CharField(allow_blank=True)
    category = serializers.CharField(allow_null=True)
    visual_model_id = serializers.IntegerField(allow_null=True)
    footprint_mm = StorageLayoutFootprintSerializer()
    height_mm = serializers.FloatField(allow_null=True)
    # Recorded: the equipment's own width/length; typical for category; or the generic 160 x 100 mm fallback.
    dimensions_source = choice_field(DIMENSIONS_SOURCE_CHOICES)
    is_out_of_bounds = serializers.BooleanField()


@embedded_resource
class StorageCompartmentSerializer(serializers.Serializer):
    id = serializers.CharField()
    kind = choice_field(COMPARTMENT_KIND_CHOICES)  # drawer, shelf, locker or tray
    width_mm = serializers.IntegerField()
    depth_mm = serializers.IntegerField()
    height_mm = serializers.IntegerField()
    attach_to_node = serializers.CharField(allow_null=True)
    surface_origin_m = serializers.ListField(child=serializers.FloatField(), min_length=3, max_length=3)
    door_nodes = serializers.ListField(child=serializers.CharField())
    # The one equipment category the compartment takes (a monitor carriage holds "Display"); absent takes anything.
    holds = serializers.CharField(required=False)
    # The built-in model key a device in the compartment is drawn as (a monitor hung with no stand); absent: its own.
    mount_model = serializers.CharField(required=False)

    def get_fields(self):
        fields = super().get_fields()
        fields["label"] = serializers.CharField()
        return fields


class StorageActuatorSerializer(serializers.Serializer):
    node = serializers.CharField()
    kind = choice_field(ACTUATOR_KIND_CHOICES)  # slide or hinge
    axis = serializers.CharField(help_text="Local motion axis: x, y, or z.")
    travel_m = serializers.FloatField(required=False)
    compartment_id = serializers.CharField(allow_null=True, required=False)
    open_angle_deg = serializers.FloatField(required=False)
    covers_compartments = serializers.ListField(child=serializers.CharField(), required=False)


class StorageLayoutWarningSerializer(serializers.Serializer):
    code = serializers.CharField()
    equipment_ids = serializers.ListField(child=serializers.IntegerField())


class StorageLayoutActorSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


@embedded_resource
class StorageVisualModelSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    url = serializers.SerializerMethodField()
    detail_url = serializers.SerializerMethodField(
        help_text="Close-up GLB with smoother curves, or an empty string: then use url for close-ups too."
    )
    sha256 = serializers.CharField()
    rotation = serializers.FloatField()
    surface = serializers.FloatField()
    storage_spec = serializers.JSONField(required=False, default=dict)

    def get_url(self, asset) -> str:
        request = self.context.get("request")
        return request.build_absolute_uri(asset["url"]) if request else asset["url"]

    def get_detail_url(self, asset) -> str:
        detail = asset.get("detail_url") or ""
        request = self.context.get("request")
        return request.build_absolute_uri(detail) if request and detail else detail


class StationStorageLayoutSerializer(serializers.Serializer):
    station_id = serializers.IntegerField()
    version = serializers.IntegerField()
    revision = serializers.CharField()
    visual_model_id = serializers.IntegerField(allow_null=True)
    spec_source = choice_field(SPEC_SOURCE_CHOICES)  # visual_model or fallback
    compartments = StorageCompartmentSerializer(many=True)
    actuators = StorageActuatorSerializer(many=True)
    items = StorageLayoutItemSerializer(many=True)
    visual_models = StorageVisualModelSerializer(many=True, required=False)
    warnings = StorageLayoutWarningSerializer(many=True)
    updated_at = serializers.DateTimeField(allow_null=True)
    updated_by = StorageLayoutActorSerializer(allow_null=True)
    can_edit = serializers.BooleanField()


class StationStorageLayoutAPIView(CommandAPIView):
    permission_classes = STATION_STORAGE_LAYOUT_ACCESS
    schema_tags = ("Stations",)
    parser_classes = [StrictObjectJSONParser]
    get_contract = OperationContract(
        success=ResponseContract.success("StationStorageLayoutRead", StationStorageLayoutSerializer),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
        validation_error=ResponseContract.problem(422),
    )
    put_contract = OperationContract(
        request=StorageLayoutWriteSerializer,
        success=ResponseContract.success("StationStorageLayoutSave", StationStorageLayoutSerializer),
        parameters=[IF_MATCH],
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
        precondition_failed=ResponseContract.problem(412),
        validation_error=ResponseContract.problem(422),
    )

    def _layout_response(self, layout):
        layout["can_edit"] = has_permission(self.request.user, LabsPermission.LAB_OPERATIONS_MANAGE) or (
            api_key_writes_enabled() and HasAPIKeyAccess().has_permission(self.request, self)
        )
        response = self.respond(layout)
        etag = compute_strong_etag(response.data)
        if self.request.method == "GET" and etag_matches(self.request.headers.get("If-None-Match"), etag):
            response = Response(status=304)
        response["ETag"] = etag
        response["Cache-Control"] = "private, no-cache"
        return response

    def handle_get(self, request, station_id):
        if request.query_params:
            raise InvalidQuery("This endpoint accepts no query parameters.")
        return self._layout_response(get_station_storage_layout(station_id=station_id))

    def handle_put(self, request, station_id):
        if request.query_params:
            raise InvalidQuery("This endpoint accepts no query parameters.")
        if_match = request.headers.get("If-Match")
        if if_match is not None:
            # CON-1: an optional If-Match must name the layout as it stands; the body version stays the race guard.
            current = self._layout_response(get_station_storage_layout(station_id=station_id))
            if not etag_matches(if_match, current["ETag"]):
                return self.respond_problem(
                    "precondition_failed",
                    code="precondition_failed",
                    detail="The storage layout changed since you read it. Read it again and retry.",
                )
        if (
            isinstance(request.data, dict)
            and isinstance(request.data.get("items"), list)
            and len(request.data["items"]) > 200
        ):
            raise ValidationFailed("At most 200 devices may be submitted.", code="max_items")
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        command = SaveStationStorageLayoutInput(station_id, data["version"], data["revision"], tuple(data["items"]))
        return self._layout_response(save_station_storage_layout(command, actor=self.acting_user))
