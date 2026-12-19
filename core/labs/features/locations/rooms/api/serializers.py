"""Explicit room read projections and write requests; serializers never save models."""

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.common.api.options import OptionsQueryMixin
from core.common.api.summary_serializers import StatusSummarySerializer, UserReferenceSerializer, choice_field
from core.labs.features.base.last_audit import LastAuditField
from core.labs.features.base.resource_images import ResourceImageURLField
from core.labs.features.base.serializers import (
    AppModelSerializer,
    ChoiceReferenceSerializer,
    NamedReferenceSerializer,
    ResourceWriteSerializerMixin,
    to_choice_reference,
)
from core.labs.features.locations.api.serializers import LocationLifecycleWriteSerializer, LocationStateFieldsMixin
from core.labs.features.locations.rooms.geometry import (
    InvalidRoomGeometry,
    validate_floor_tiles,
    validate_room_geometry,
)
from core.labs.models.resource.base.status import ResourceLifecycleStatus
from core.labs.models.resource.location.room import Room, RoomStatusRecord
from core.labs.models.resource.location.room_observation import RoomObservation
from core.labs.models.resource.location.room_slot import RoomSlot

from .filters import ROOM_FILTERS


class RoomStatusSummarySerializer(StatusSummarySerializer):
    """Counts by room lifecycle status."""


class RoomLifecycleWriteSerializer(LocationLifecycleWriteSerializer):
    pass


class RoomCreateSerializer(ResourceWriteSerializerMixin, serializers.ModelSerializer):
    department_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    group_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    owner_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    country_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    city_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    building_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    utilities = serializers.DictField(required=False)

    class Meta:
        model = Room
        fields = (
            "sku",
            "name",
            "label",
            "department_id",
            "group_id",
            "owner_id",
            "remark",
            "map_url",
            "length_m",
            "width_m",
            "country_id",
            "city_id",
            "building_id",
            "floor",
            "layout_rows",
            "layout_columns",
            "usable_height_m",
            "floor_load_kn_m2",
            "geometry",
            "floor_tiles",
            "floor_plan_revision",
            "floor_plan_url",
            "max_occupancy",
            "power_capacity_w",
            "cooling_capacity_w",
            "network_port_capacity",
            "utilities",
        )
        validators = []
        extra_kwargs = {"sku": {"validators": []}}

    def validate_geometry(self, value):
        try:
            return validate_room_geometry(value)
        except InvalidRoomGeometry as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate_floor_tiles(self, value):
        try:
            return validate_floor_tiles(value)
        except InvalidRoomGeometry as exc:
            raise serializers.ValidationError(str(exc)) from exc


class RoomUpdateSerializer(RoomCreateSerializer):
    class Meta(RoomCreateSerializer.Meta):
        # The SKU stays without DRF's unique validator: it reported "<model> with this sku already exists"
        # for the record's own unchanged SKU. The update command rejects a changed SKU under its row lock;
        # the partial unique constraint remains the uniqueness guard.
        extra_kwargs = {"sku": {"validators": []}}


class RoomObservationWriteSerializer(ResourceWriteSerializerMixin, serializers.ModelSerializer):
    class Meta:
        model = RoomObservation
        fields = ("observed_at", "source", "temperature_c", "humidity_percent", "power_usage_w")
        validators = []


RoomListQuerySerializer = ROOM_FILTERS.serializer("RoomListQuerySerializer")


class RoomSlotSerializer(AppModelSerializer):
    service_status = serializers.SerializerMethodField()
    room_id = serializers.IntegerField(read_only=True)  # REL-16: slots are read under their room
    slot_type = choice_field(RoomSlot._meta.get_field("slot_type").choices)
    is_occupied = serializers.BooleanField(source="occupied", read_only=True, default=False)

    class Meta:
        model = RoomSlot
        fields = (
            "id",
            "room_id",
            "row_index",
            "col_index",
            "slot_code",
            "slot_type",
            "service_status",
            "is_occupied",
            "x_mm",
            "y_mm",
            "width_mm",
            "depth_mm",
            "orientation_degrees",
            "max_load_kg",
            "power_capacity_w",
            "utilities",
            "is_accessible",
            "clearance_width_mm",
            "reserved_for",
            "reserved_until_date",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_service_status(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.status, RoomSlot.STATUSES)


class RoomSlotReserveSerializer(serializers.Serializer):
    reserved_for = serializers.CharField(
        max_length=120, help_text="Who holds the slot: a team, project or ticket, e.g. \"GPU cluster phase 2\"."
    )
    reserved_until_date = serializers.DateField(
        required=False, allow_null=True, help_text="Last day of the reservation; omit for an open-ended hold."
    )


class RoomSlotPlacementSerializer(serializers.Serializer):
    slot_id = serializers.IntegerField(help_text="A slot of this room.")
    x_mm = serializers.IntegerField(
        min_value=0, max_value=200000, help_text="Slot centre across the room's width (mm)."
    )
    y_mm = serializers.IntegerField(
        min_value=0, max_value=200000, help_text="Slot centre along the room's length (mm)."
    )
    width_mm = serializers.IntegerField(min_value=100, max_value=10000, required=False, allow_null=True)
    depth_mm = serializers.IntegerField(min_value=100, max_value=10000, required=False, allow_null=True)
    orientation_degrees = serializers.IntegerField(min_value=0, max_value=359, required=False)

    def validate(self, attrs):
        if (attrs.get("width_mm") is None) != (attrs.get("depth_mm") is None):
            raise serializers.ValidationError({"width_mm": "Give width_mm and depth_mm together."})
        return attrs


class RoomSlotPlaceSerializer(serializers.Serializer):
    slots = RoomSlotPlacementSerializer(many=True, allow_empty=False, max_length=2000)


class RoomStatusRecordSerializer(AppModelSerializer):
    room_id = serializers.IntegerField(read_only=True)  # REL-6: a bare relation id carries the _id suffix
    status = serializers.SerializerMethodField(read_only=True)
    actor = UserReferenceSerializer(source="creator", read_only=True, allow_null=True)

    class Meta:
        model = RoomStatusRecord
        fields = ("id", "room_id", "status", "metadata", "actor", "created_at")
        read_only_fields = fields

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_status(self, obj) -> dict[str, str] | None:
        return to_choice_reference(getattr(obj, "status", None), ResourceLifecycleStatus.choices)


class RoomObservationSerializer(AppModelSerializer):
    room_id = serializers.IntegerField(read_only=True)  # REL-6

    class Meta:
        model = RoomObservation
        fields = (
            "id",
            "room_id",
            "observed_at",
            "source",
            "temperature_c",
            "humidity_percent",
            "power_usage_w",
            "created_at",
        )
        read_only_fields = fields


class RoomObservationPageQuerySerializer(serializers.Serializer):
    """PAG-2: room observations page by cursor. Send ``cursor`` alone on later pages; it carries the page size."""

    cursor = serializers.CharField(required=False, max_length=500, help_text="next_cursor of the previous page.")
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, help_text="1 to 100; default 25.")

    def validate(self, attrs):
        if "cursor" in attrs and "page_size" in attrs:
            raise serializers.ValidationError({"page_size": "Send cursor alone; the page size comes from the cursor."})
        return attrs


class RoomObservationCursorSerializer(serializers.Serializer):
    page_size = serializers.IntegerField(min_value=1)
    next_cursor = serializers.CharField(allow_null=True)
    previous_cursor = serializers.CharField(allow_null=True)

    class Meta:
        ref_name = "RoomObservationCursor"


class RoomObservationPageMetaSerializer(serializers.Serializer):
    pagination = RoomObservationCursorSerializer()


class RoomObservationPageSerializer(serializers.Serializer):
    data = RoomObservationSerializer(many=True)
    meta = RoomObservationPageMetaSerializer()


class RoomSerializer(LocationStateFieldsMixin, AppModelSerializer):
    image_url = ResourceImageURLField()
    last_audit = LastAuditField()
    group = NamedReferenceSerializer(read_only=True, allow_null=True)
    owner = UserReferenceSerializer(read_only=True, allow_null=True)
    country = NamedReferenceSerializer(read_only=True, allow_null=True)
    city = NamedReferenceSerializer(read_only=True, allow_null=True)
    building = NamedReferenceSerializer(read_only=True, allow_null=True)
    department = NamedReferenceSerializer(read_only=True, allow_null=True)
    location_path = serializers.CharField(source="get_location_path", read_only=True)
    area_m2 = serializers.DecimalField(max_digits=18, decimal_places=6, read_only=True, allow_null=True)
    slot_capacity = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = Room
        fields = (
            "id",
            "uid",
            "sku",
            "name",
            "label",
            "department",
            "group",
            "owner",
            "remark",
            "image_url",
            "last_audit",
            "map_url",
            "length_m",
            "width_m",
            "area_m2",
            "country",
            "city",
            "building",
            "floor",
            "layout_rows",
            "layout_columns",
            "slot_capacity",
            "usable_height_m",
            "floor_load_kn_m2",
            "geometry",
            "floor_tiles",
            "coordinate_unit",
            "floor_plan_revision",
            "floor_plan_url",
            *LocationStateFieldsMixin.STATE_FIELDS,
            "max_occupancy",
            "power_capacity_w",
            "cooling_capacity_w",
            "network_port_capacity",
            "utilities",
            "location_path",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


class RoomForceDeleteSerializer(ResourceWriteSerializerMixin, serializers.Serializer):
    reason = serializers.CharField(
        min_length=3,
        max_length=500,
        trim_whitespace=True,
        help_text="Operator reason for force-deleting this room and detaching its stations.",
    )
    confirm = serializers.BooleanField(
        help_text="Must be true to confirm force deletion.",
    )

    def validate_confirm(self, value: bool) -> bool:
        if value is not True:
            raise serializers.ValidationError("Explicit confirmation is required to force-delete a room.")
        return value


class RoomForceDeleteReleasedSerializer(serializers.Serializer):
    stations = serializers.IntegerField(min_value=0, read_only=True)
    equipment = serializers.IntegerField(min_value=0, read_only=True)


class RoomForceDeleteResultSerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1, read_only=True)
    released = RoomForceDeleteReleasedSerializer(read_only=True)


class RoomPlacementReviewQuerySerializer(serializers.Serializer):
    """Preview a move: the review as if ``station_id`` stood in ``slot_id``, optionally turned. Nothing is saved."""

    station_id = serializers.IntegerField(required=False, min_value=1)
    slot_id = serializers.IntegerField(required=False, min_value=1)
    orientation_degrees = serializers.IntegerField(required=False, min_value=0, max_value=359)


class PlacementFindingSerializer(serializers.Serializer):
    code = serializers.CharField(
        help_text="outside_room, overlap, front_clearance, rear_clearance, narrow_cold_aisle, intake_faces_exhaust, "
        "intake_in_hot_aisle, exhaust_into_cold_aisle, electrical_working_space, off_grid_rotation, unmeasured, "
        "rack_without_units or rack_model_not_rack."
    )
    severity = choice_field((("error", "Error"), ("warning", "Warning"), ("info", "Info")))
    message = serializers.CharField()
    related_station_id = serializers.IntegerField(allow_null=True)
    related_node_code = serializers.CharField(allow_null=True)


class PlacedStationReviewSerializer(serializers.Serializer):
    station_id = serializers.IntegerField()
    name = serializers.CharField()
    slot_id = serializers.IntegerField()
    slot_code = serializers.CharField()
    is_rack = serializers.BooleanField(help_text="Racks (stations with rack units) also get the airflow rules.")
    grid_location = serializers.CharField(
        allow_null=True,
        help_text="TIA-606 style floor-grid location: the 600 mm tile under the footprint's back-left corner, "
        "columns lettered from AA, rows numbered from 01. Null when the slot has no coordinates.",
    )
    orientation_degrees = serializers.IntegerField(allow_null=True)
    is_footprint_assumed = serializers.BooleanField(
        help_text="The station and slot record no size; a 600 x 1200 mm cabinet was assumed."
    )
    front_clearance_mm = serializers.IntegerField(allow_null=True, help_text="Clear floor in front, to the nearest obstacle or wall.")
    rear_clearance_mm = serializers.IntegerField(allow_null=True, help_text="Clear floor behind, to the nearest obstacle or wall.")
    findings = PlacementFindingSerializer(many=True)


class PlacementSummarySerializer(serializers.Serializer):
    error_count = serializers.IntegerField()
    warning_count = serializers.IntegerField()
    info_count = serializers.IntegerField()


class RoomPlacementReviewSerializer(serializers.Serializer):
    """Advisory review of where the room's stations stand: walls, overlaps, service clearance, hot/cold aisles."""

    room_id = serializers.IntegerField()
    tile_mm = serializers.IntegerField(help_text="Floor-tile pitch of the grid locations.")
    is_room_measured = serializers.BooleanField(help_text="The room has a width and length, so walls were checked.")
    preview_station_id = serializers.IntegerField(allow_null=True)
    summary = PlacementSummarySerializer()
    stations = PlacedStationReviewSerializer(many=True)


class RoomOptionsQuerySerializer(OptionsQueryMixin):
    building_id = serializers.IntegerField(required=False, min_value=1)
    city_id = serializers.IntegerField(required=False, min_value=1)


__all__ = [
    "PlacedStationReviewSerializer",
    "PlacementFindingSerializer",
    "PlacementSummarySerializer",
    "RoomPlacementReviewQuerySerializer",
    "RoomPlacementReviewSerializer",
    "RoomCreateSerializer",
    "RoomForceDeleteReleasedSerializer",
    "RoomForceDeleteResultSerializer",
    "RoomForceDeleteSerializer",
    "RoomLifecycleWriteSerializer",
    "RoomListQuerySerializer",
    "RoomObservationPageQuerySerializer",
    "RoomObservationPageSerializer",
    "RoomObservationSerializer",
    "RoomObservationWriteSerializer",
    "RoomOptionsQuerySerializer",
    "RoomSerializer",
    "RoomSlotSerializer",
    "RoomStatusRecordSerializer",
    "RoomUpdateSerializer",
]
