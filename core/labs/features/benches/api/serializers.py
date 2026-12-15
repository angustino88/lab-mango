"""Explicit transport fields; all domain writes go through commands."""

from typing import Any

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.common.api.options import OptionsQueryMixin
from core.common.api.summary_serializers import StatusSummarySerializer, UserReferenceSerializer, embedded_resource
from core.labs.features.base.last_audit import LastAuditField
from core.labs.features.base.resource_images import ResourceImageURLField
from core.labs.features.base.serializers import (
    AppModelSerializer,
    AvailabilitySerializer,
    ChoiceReferenceSerializer,
    NamedReferenceSerializer,
    ResourceWriteSerializerMixin,
    UIDNamedReferenceSerializer,
    to_choice_reference,
)
from core.labs.models import (
    Bench,
    BenchFavorite,
    BenchGroup,
    BenchType,
    ResourceActivityStatus,
    ResourceCondition,
    ResourceLifecycleStatus,
)
from core.labs.models.resource.base.availability import bench_availability

from .filters import BENCH_FILTERS


class BenchStatusSummarySerializer(StatusSummarySerializer):
    """Counts by bench lifecycle status."""


class StrictWriteMixin(ResourceWriteSerializerMixin):
    """Preserve the benches module's established strict-write helper."""


class BenchLifecycleWriteSerializer(StrictWriteMixin, serializers.Serializer):
    lifecycle_status = serializers.ChoiceField(choices=ResourceLifecycleStatus.choices)


class BenchCreateSerializer(StrictWriteMixin, serializers.ModelSerializer):
    department_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    group_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    owner_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    type_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    bench_group_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    setup_location_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    station_slot_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    required_utilities = serializers.DictField(required=False)

    class Meta:
        model = Bench
        fields = (
            "sku",
            "name",
            "department_id",
            "group_id",
            "owner_id",
            "remark",
            "type_id",
            "bench_group_id",
            "description",
            "documentation_url",
            "setup_location_id",
            "station_slot_id",
            "surface_width_mm",
            "surface_depth_mm",
            "shelf_count",
            "criticality",
            "requested_power_w",
            "requested_load_kg",
            "requested_cooling_w",
            "required_utilities",
            "commissioning_date",
        )
        validators = []
        extra_kwargs = {"sku": {"validators": []}}


class BenchUpdateSerializer(BenchCreateSerializer):
    class Meta(BenchCreateSerializer.Meta):
        # The SKU stays without DRF's unique validator: it reported "<model> with this sku already exists"
        # for the record's own unchanged SKU. The update command rejects a changed SKU under its row lock;
        # the partial unique constraint remains the uniqueness guard.
        extra_kwargs = {"sku": {"validators": []}}

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if not self.partial:
            for field_name in self.fields:
                if self.fields[field_name].read_only or field_name in {
                    "sku",
                    "surface_width_mm",
                    "surface_depth_mm",
                    "shelf_count",
                }:
                    continue
                try:
                    default = self.fields[field_name].get_default()
                except serializers.SkipField:
                    default = None
                attrs.setdefault(field_name, default)
        return attrs


class BenchPlacementSerializer(StrictWriteMixin, serializers.Serializer):
    setup_location_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    station_slot_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Provide at least one placement field.")
        if (
            "setup_location_id" in attrs
            and attrs["setup_location_id"] is None
            and attrs.get("station_slot_id") is not None
        ):
            raise serializers.ValidationError({"station_slot_id": "A slot requires a setup location."})
        return attrs


BenchListQuerySerializer = BENCH_FILTERS.serializer("BenchListQuerySerializer")


@embedded_resource
class BenchSetupEquipmentSerializer(serializers.Serializer):
    """An equipment assignment owned by the bench setup (REL-15); ``equipment`` is a REL-3 relation."""

    id = serializers.IntegerField(read_only=True)
    equipment = UIDNamedReferenceSerializer(read_only=True)
    equipment_kind = NamedReferenceSerializer(source="equipment.kind", read_only=True, allow_null=True)
    role = serializers.CharField(read_only=True)
    position = serializers.IntegerField(read_only=True)
    is_monitored = serializers.BooleanField(source="monitor", read_only=True)
    assigned_at = serializers.DateTimeField(read_only=True)


class BenchEquipmentListQuerySerializer(serializers.Serializer):
    page = serializers.IntegerField(min_value=1, required=False)
    page_size = serializers.IntegerField(min_value=1, max_value=100, required=False)


@embedded_resource
class BenchRoomReferenceSerializer(UIDNamedReferenceSerializer):
    """The room of the station a bench is set up on."""

    sku = serializers.CharField(read_only=True)

    class Meta:
        ref_name = "LabsBenchRoomReference"


class BenchSerializer(AppModelSerializer):
    image_url = ResourceImageURLField()
    last_audit = LastAuditField()
    group = NamedReferenceSerializer(read_only=True, allow_null=True)
    department = NamedReferenceSerializer(read_only=True, allow_null=True)
    owner = UserReferenceSerializer(read_only=True, allow_null=True)
    type = NamedReferenceSerializer(read_only=True, allow_null=True)
    bench_group = NamedReferenceSerializer(read_only=True, allow_null=True)
    setup_location = UIDNamedReferenceSerializer(read_only=True, allow_null=True)
    station_slot = NamedReferenceSerializer(read_only=True, allow_null=True)
    room = serializers.SerializerMethodField(
        help_text="Room of the station the bench is set up on; null when the bench is unplaced or the station has no room."
    )
    lifecycle_status = serializers.SerializerMethodField()
    condition = serializers.SerializerMethodField()
    availability = serializers.SerializerMethodField()
    activity_status = serializers.SerializerMethodField()
    setup_location_path = serializers.CharField(read_only=True)
    is_favorite = serializers.BooleanField(read_only=True)
    equipment_count = serializers.SerializerMethodField(read_only=True)
    equipment_url = serializers.SerializerMethodField()

    class Meta:
        model = Bench
        fields = (
            "id",
            "uid",
            "sku",
            "name",
            "group",
            "department",
            "owner",
            "remark",
            "image_url",
            "last_audit",
            "type",
            "bench_group",
            "description",
            "documentation_url",
            "setup_location",
            "station_slot",
            "surface_width_mm",
            "surface_depth_mm",
            "shelf_count",
            "layout_version",
            "room",
            "lifecycle_status",
            "condition",
            "availability",
            "activity_status",
            "criticality",
            "requested_power_w",
            "requested_load_kg",
            "requested_cooling_w",
            "required_utilities",
            "commissioning_date",
            "created_at",
            "updated_at",
            "setup_location_path",
            "is_favorite",
            "equipment_count",
            "equipment_url",
        )
        read_only_fields = fields

    @extend_schema_field(BenchRoomReferenceSerializer(allow_null=True))
    def get_room(self, obj) -> dict[str, Any] | None:
        station = obj.setup_location
        room = getattr(station, "room", None) if station is not None else None
        if room is None or room.deleted_at is not None:
            return None
        return BenchRoomReferenceSerializer(room).data

    def get_equipment_count(self, obj) -> int:
        return getattr(obj, "equipment_count", 0)

    def get_equipment_url(self, obj) -> str:
        return f"/api/labs/benches/{obj.pk}/equipment/"

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_lifecycle_status(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.lifecycle_status, ResourceLifecycleStatus.choices)

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_condition(self, obj) -> dict[str, str] | None:
        return to_choice_reference(getattr(obj, "condition", ResourceCondition.OPERATIONAL), ResourceCondition.choices)

    @extend_schema_field(AvailabilitySerializer)
    def get_availability(self, obj) -> dict:
        return AvailabilitySerializer(bench_availability(obj)).data

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_activity_status(self, obj) -> dict[str, str] | None:
        return to_choice_reference(
            getattr(obj, "activity_status", ResourceActivityStatus.IDLE), ResourceActivityStatus.choices
        )


class BenchResourceDetailSerializer(BenchSerializer):
    """Lean resource detail projection with a link matching the slashless route."""

    def get_equipment_url(self, obj) -> str:
        return f"/api/labs/benches/{obj.pk}/equipment"


class BenchSelectQuerySerializer(OptionsQueryMixin):
    """Query parameter validation for bench selector options endpoint."""

    bench_group_id = serializers.IntegerField(required=False, min_value=1)
    type_id = serializers.IntegerField(required=False, min_value=1)
    setup_location_id = serializers.IntegerField(required=False, min_value=1)
    lifecycle_status = serializers.ChoiceField(choices=ResourceLifecycleStatus.choices, required=False)
    favorite = serializers.BooleanField(required=False)


class BenchFavoriteSerializer(AppModelSerializer):
    bench = UIDNamedReferenceSerializer(read_only=True)

    class Meta:
        model = BenchFavorite
        fields = ("id", "bench", "created_at")
        read_only_fields = fields


class BenchReferenceWriteSerializer(StrictWriteMixin, serializers.Serializer):
    name = serializers.CharField(max_length=255)
    description = serializers.CharField(required=False, allow_blank=True)
    is_active = serializers.BooleanField(source="active", required=False)


@embedded_resource
class BenchGroupSerializer(AppModelSerializer):
    is_active = serializers.BooleanField(source="active", read_only=True)

    class Meta:
        model = BenchGroup
        fields = ("id", "name", "description", "is_active", "created_at", "updated_at")
        read_only_fields = fields


@embedded_resource
class BenchTypeSerializer(AppModelSerializer):
    is_active = serializers.BooleanField(source="active", read_only=True)

    class Meta:
        model = BenchType
        fields = ("id", "name", "description", "is_active", "created_at", "updated_at")
        read_only_fields = fields


@embedded_resource
class BenchStationReferenceSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    uid = serializers.UUIDField(read_only=True)
    sku = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)


class BenchReferenceDataSerializer(serializers.Serializer):
    types = BenchTypeSerializer(many=True, read_only=True)
    groups = BenchGroupSerializer(many=True, read_only=True)
    stations = BenchStationReferenceSerializer(many=True, read_only=True)
    lifecycle_statuses = ChoiceReferenceSerializer(many=True, read_only=True)


class BookingBenchChoicesQuerySerializer(OptionsQueryMixin):
    """``q`` matches the bench SKU or name and the name, SKU or hostname of a computer on it."""

    has_computing = serializers.BooleanField(
        required=False,
        default=None,
        allow_null=True,
        help_text="When true, only benches with a computer (monitored equipment) placed on them. "
        "Benches named in include_ids are still returned.",
    )


@embedded_resource
class BenchComputerSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    sku = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True, allow_blank=True)
    hostname = serializers.CharField(read_only=True, allow_blank=True, help_text="Empty when not reported yet.")


class BookingBenchChoiceSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    sku = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True, allow_blank=True)
    computers = BenchComputerSerializer(many=True, read_only=True, help_text="Computers on the bench now.")


class BookingBenchChoicesSerializer(serializers.Serializer):
    choices = BookingBenchChoiceSerializer(many=True, read_only=True)

    def get_fields(self):
        # Published as ``data``; a class attribute of that name would shadow ``Serializer.data``.
        fields = super().get_fields()
        fields["data"] = fields.pop("choices")
        return fields


class BenchForceDeleteSerializer(StrictWriteMixin, serializers.Serializer):
    reason = serializers.CharField(
        min_length=3,
        max_length=500,
        trim_whitespace=True,
        help_text="Operator reason for force-deleting this bench, unassigning equipment, and cancelling active bookings.",
    )
    confirm = serializers.BooleanField(
        help_text="Must be true to confirm force deletion.",
    )

    def validate_confirm(self, value: bool) -> bool:
        if value is not True:
            raise serializers.ValidationError("Explicit confirmation is required to force-delete a bench.")
        return value


class BenchForceDeleteReleasedSerializer(serializers.Serializer):
    equipment = serializers.IntegerField(min_value=0, read_only=True)
    bookings = serializers.IntegerField(min_value=0, read_only=True)


class BenchForceDeleteResultSerializer(serializers.Serializer):
    id = serializers.IntegerField(min_value=1, read_only=True)
    released = BenchForceDeleteReleasedSerializer(read_only=True)
