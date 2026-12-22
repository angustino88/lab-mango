"""Request and response contracts for flat graphic placement mappings.

References between collections use the id form (REL-16): the client joins them inside this response.
"""

from rest_framework import serializers

from core.common.api.summary_serializers import choice_field, embedded_resource
from core.labs.models import RoomSlot
from core.labs.models.resource.equipment.assignment import RackFace, RackMountType, RackSide
from core.labs.models.resource.location.station import StationKind


class FloorplanQuerySerializer(serializers.Serializer):
    page_size = serializers.IntegerField(min_value=1, max_value=100, required=False, default=25)
    rooms_cursor = serializers.CharField(required=False)
    room_slots_cursor = serializers.CharField(required=False)
    stations_cursor = serializers.CharField(required=False)
    station_slots_cursor = serializers.CharField(required=False)
    benches_cursor = serializers.CharField(required=False)
    equipment_cursor = serializers.CharField(required=False)


class ResourceMappingQuerySerializer(FloorplanQuerySerializer):
    licenses_cursor = serializers.CharField(required=False)
    license_assignments_cursor = serializers.CharField(required=False)


class MappingConditionsSerializer(serializers.Serializer):
    """Current conditions from fresh telemetry placed in the room or station; null when nothing reports."""

    temperature_c = serializers.FloatField(allow_null=True, help_text="Mean of current temperature channels.")
    humidity_percent = serializers.FloatField(allow_null=True, help_text="Mean of current humidity channels.")
    power_w = serializers.FloatField(allow_null=True, help_text="Sum of current power channels.")
    observed_at = serializers.DateTimeField(allow_null=True, help_text="Newest reading included.")
    channel_count = serializers.IntegerField()


@embedded_resource
class MappingRoomSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    uid = serializers.UUIDField(label="UID")
    sku = serializers.CharField()
    name = serializers.CharField(allow_blank=True)
    layout_rows = serializers.IntegerField(allow_null=True)
    layout_columns = serializers.IntegerField(allow_null=True)
    length_m = serializers.DecimalField(max_digits=8, decimal_places=2, allow_null=True, required=False)
    width_m = serializers.DecimalField(max_digits=8, decimal_places=2, allow_null=True, required=False)
    usable_height_m = serializers.DecimalField(
        max_digits=9, decimal_places=3, allow_null=True, required=False, help_text="Clear height to the ceiling."
    )
    floor_load_kn_m2 = serializers.DecimalField(
        max_digits=6, decimal_places=2, allow_null=True, required=False, help_text="Rated floor load in kN/m²."
    )
    geometry = serializers.JSONField(
        required=False,
        default=dict,
        help_text="Walls, door and window openings and columns in mm; {} if not recorded.",
    )
    floor_tiles = serializers.JSONField(
        required=False, default=dict, help_text="Raised-floor tiles that are not solid; {} if not recorded."
    )
    conditions = MappingConditionsSerializer(allow_null=True, required=False)


@embedded_resource
class MappingRoomSlotSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    room_id = serializers.IntegerField()
    row_index = serializers.IntegerField()
    col_index = serializers.IntegerField()
    slot_code = serializers.CharField()
    x_mm = serializers.IntegerField(allow_null=True)
    y_mm = serializers.IntegerField(allow_null=True)
    width_mm = serializers.IntegerField(allow_null=True)
    depth_mm = serializers.IntegerField(allow_null=True)
    orientation_degrees = serializers.IntegerField()
    slot_type = choice_field(RoomSlot.SLOT_TYPES)  # station, storage, aisle, safety, utility or reserved
    status = choice_field(RoomSlot.STATUSES)  # usable, blocked or retired
    reserved_for = serializers.CharField(
        required=False, help_text="Who holds the slot (team or project); empty if free."
    )
    reserved_until_date = serializers.DateField(
        required=False, allow_null=True, help_text="Last day of the reservation."
    )


class MappingStationLayoutSerializer(serializers.Serializer):
    width_mm = serializers.IntegerField(allow_null=True)
    depth_mm = serializers.IntegerField(allow_null=True)
    height_mm = serializers.IntegerField(allow_null=True)
    orientation_degrees = serializers.IntegerField(allow_null=True)


class MappingStationCapacitySerializer(serializers.Serializer):
    bench_capacity = serializers.IntegerField(allow_null=True)
    rack_units = serializers.IntegerField(allow_null=True)
    rack_units_used = serializers.IntegerField(required=False)
    power_capacity_w = serializers.IntegerField(allow_null=True)
    power_reserved_w = serializers.IntegerField(allow_null=True)
    power_installed_w = serializers.FloatField(required=False, help_text="Rated draw of equipment installed here.")
    max_load_kg = serializers.IntegerField(allow_null=True)
    load_installed_kg = serializers.FloatField(required=False)
    network_port_capacity = serializers.IntegerField(allow_null=True)
    installed_units = serializers.IntegerField(required=False)


class MappingRackItemSizeSerializer(serializers.Serializer):
    width = serializers.FloatField(allow_null=True)
    depth = serializers.FloatField(allow_null=True)
    height = serializers.FloatField(allow_null=True)


class MappingRackItemSerializer(serializers.Serializer):
    equipment_id = serializers.IntegerField()
    sku = serializers.CharField()
    name = serializers.CharField(allow_blank=True)
    category = serializers.CharField(allow_null=True)
    power_draw_w = serializers.IntegerField(allow_null=True)
    rack_unit = serializers.IntegerField()
    rack_unit_height = serializers.IntegerField()
    rack_face = choice_field(RackFace.choices)
    mount_type = choice_field(RackMountType.choices)  # rails, shelf, ears or zero_u
    zero_u_side = choice_field(RackSide.choices, allow_null=True)  # left or right for a 0U unit, else null
    depth_mm = serializers.IntegerField(allow_null=True, help_text="Depth from the mounting face, when known.")
    size_mm = MappingRackItemSizeSerializer(
        allow_null=True, help_text="The unit's recorded or manufacturer size; null when neither is known."
    )
    shelf_offset_mm = serializers.IntegerField(
        allow_null=True, help_text="A unit on a shelf: how far behind the mounting face its front sits."
    )
    visual_model_id = serializers.IntegerField(
        allow_null=True,
        help_text="3D library model of the unit (equipment, then product model, then category). Its asset is in "
        "visual_models on a room read.",
    )


@embedded_resource
class MappingStationTypeSerializer(serializers.Serializer):
    """The station's type in the mapping graph, with the physical kind the dashboard draws from."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    kind = choice_field(StationKind.choices)  # rack, table, cabinet, shelf or generic; only racks have rack units
    default_rack_units = serializers.IntegerField(allow_null=True, required=False)


class MappingBenchRackSerializer(serializers.Serializer):
    rack_unit = serializers.IntegerField(help_text="Lowest unit of the shelf, 1 = bottom.")
    rack_unit_height = serializers.IntegerField()
    rack_face = choice_field(RackFace.choices)  # front or rear


@embedded_resource
class MappingStationSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    uid = serializers.UUIDField(label="UID")
    sku = serializers.CharField()
    name = serializers.CharField(allow_blank=True)
    room_id = serializers.IntegerField(allow_null=True)
    slot_id = serializers.IntegerField(allow_null=True)
    visual_model_id = serializers.IntegerField(
        allow_null=True, required=False, help_text="3D library model shown for this resource, after catalog defaults."
    )
    type = MappingStationTypeSerializer(allow_null=True, required=False)
    layout = MappingStationLayoutSerializer(required=False)
    capacity = MappingStationCapacitySerializer(required=False)
    conditions = MappingConditionsSerializer(allow_null=True, required=False)
    rack = MappingRackItemSerializer(many=True, required=False, help_text="Rack-mounted equipment, bottom unit first.")
    storage_items_count = serializers.IntegerField(
        required=False,
        help_text="Non-rack equipment currently placed in this station (cabinets, drawers, shelves).",
    )


@embedded_resource
class MappingStationSlotSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    station_id = serializers.IntegerField()
    position_index = serializers.IntegerField()
    slot_code = serializers.CharField()

    def get_fields(self):
        fields = super().get_fields()
        fields["label"] = serializers.CharField(allow_blank=True)
        fields["width_mm"] = serializers.IntegerField(allow_null=True, required=False)
        return fields


class SurfaceSerializer(serializers.Serializer):
    level = serializers.IntegerField()
    name = serializers.CharField()
    width_mm = serializers.IntegerField()
    depth_mm = serializers.IntegerField()
    height_mm = serializers.IntegerField()
    origin_x_mm = serializers.IntegerField()
    origin_y_mm = serializers.IntegerField()

    def get_fields(self):
        fields = super().get_fields()
        fields["source"] = serializers.CharField()
        # Set when the tier is a storage compartment of the bench's rack (source "storage_compartment").
        fields["compartment_id"] = serializers.CharField(allow_null=True)
        # The one equipment category the tier takes (a monitor carriage holds "Display"); null takes anything.
        fields["holds"] = serializers.CharField(allow_null=True)
        # How tall a device on the tier may be (a compartment's inside height); null when nothing above limits it.
        fields["clear_height_mm"] = serializers.IntegerField(allow_null=True)
        # The 3D model a device on this tier is drawn as (a monitor hung on a carriage, with no stand); null when
        # devices show their own model.
        fields["mount_visual_model_id"] = serializers.IntegerField(allow_null=True)
        return fields


class EquipmentFootprintSerializer(serializers.Serializer):
    width = serializers.FloatField()
    depth = serializers.FloatField()


class SurfacePositionSerializer(serializers.Serializer):
    x_mm = serializers.IntegerField()
    y_mm = serializers.IntegerField()
    level = serializers.IntegerField()
    rotation_deg = serializers.IntegerField()


@embedded_resource
class MappingBenchSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    uid = serializers.UUIDField(label="UID")
    sku = serializers.CharField()
    name = serializers.CharField(allow_blank=True)
    setup_location_id = serializers.IntegerField(allow_null=True)
    station_slot_id = serializers.IntegerField(allow_null=True)
    visual_model_id = serializers.IntegerField(
        allow_null=True, required=False, help_text="3D library model shown for this resource, after catalog defaults."
    )
    surfaces = SurfaceSerializer(many=True)
    layout_version = serializers.IntegerField()
    rack = MappingBenchRackSerializer(
        allow_null=True,
        required=False,
        help_text="Unit position when the bench is a shelf in a rack station; null when not set.",
    )


class MappingEquipmentCategorySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField(allow_blank=True)


class MappingLicenseCategorySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField(allow_blank=True, allow_null=True)


@embedded_resource
class MappingEquipmentAssignmentSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    role = serializers.CharField()
    position = serializers.IntegerField()
    is_monitored = serializers.BooleanField()
    assigned_at = serializers.DateTimeField()
    layout = SurfacePositionSerializer(allow_null=True)


class MappingStoragePositionSerializer(serializers.Serializer):
    x_mm = serializers.IntegerField()
    y_mm = serializers.IntegerField()
    rotation_deg = serializers.IntegerField()


class MappingStationPlacementSerializer(serializers.Serializer):
    station_id = serializers.IntegerField()
    compartment_id = serializers.CharField(
        allow_null=True, help_text="Storage compartment (drawer, shelf, locker, tray); null when not set."
    )
    position = MappingStoragePositionSerializer(
        allow_null=True, help_text="Place inside the compartment from its front-left corner; null when not arranged."
    )


@embedded_resource
class MappingEquipmentSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    uid = serializers.UUIDField(label="UID")
    sku = serializers.CharField()
    name = serializers.CharField(allow_blank=True)
    category = MappingEquipmentCategorySerializer(allow_null=True)
    product_model = MappingEquipmentCategorySerializer(allow_null=True, required=False)
    bench_id = serializers.IntegerField(allow_null=True)
    bench_assignment = MappingEquipmentAssignmentSerializer(allow_null=True)
    station_placement = MappingStationPlacementSerializer(
        allow_null=True,
        help_text="Set when the unit is placed directly at a station (a cabinet, a shelf, a rack) and not on a bench. "
        "Rack-mounted units of a room or station are in stations[].rack instead.",
    )
    visual_model_id = serializers.IntegerField(
        allow_null=True, required=False, help_text="3D library model shown for this resource, after catalog defaults."
    )
    footprint_mm = EquipmentFootprintSerializer()
    height_mm = serializers.FloatField(
        allow_null=True, help_text="Recorded or manufacturer height, else typical for the category, else null."
    )


@embedded_resource
class MappingLicenseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    uid = serializers.UUIDField(label="UID")
    sku = serializers.CharField()
    name = serializers.CharField(allow_blank=True)
    category = MappingLicenseCategorySerializer(allow_null=True)


@embedded_resource
class MappingLicenseAssignmentSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    equipment_id = serializers.IntegerField()
    license_id = serializers.IntegerField()
    assigned_at = serializers.DateTimeField()


class MappingPaginationSerializer(serializers.Serializer):
    count = serializers.IntegerField(min_value=0)
    page_size = serializers.IntegerField(min_value=1)
    next_cursor = serializers.CharField(allow_null=True)
    previous_cursor = serializers.CharField(allow_null=True)


class FloorplanPaginationSerializer(serializers.Serializer):
    rooms = MappingPaginationSerializer()
    room_slots = MappingPaginationSerializer()
    stations = MappingPaginationSerializer()
    station_slots = MappingPaginationSerializer()
    benches = MappingPaginationSerializer()
    equipment = MappingPaginationSerializer()


class ResourceMappingPaginationSerializer(FloorplanPaginationSerializer):
    licenses = MappingPaginationSerializer()
    license_assignments = MappingPaginationSerializer()


class ResourceMappingMetaSerializer(serializers.Serializer):
    pagination = ResourceMappingPaginationSerializer()


@embedded_resource
class MappingVisualModelSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    url = serializers.SerializerMethodField()
    detail_url = serializers.SerializerMethodField(
        help_text="Close-up GLB with smoother curves, or an empty string: then use url for close-ups too."
    )
    sha256 = serializers.CharField()
    rotation = serializers.FloatField()
    surface = serializers.FloatField()
    storage_spec = serializers.JSONField(
        required=False,
        default=dict,
        help_text="Interactive compartment and actuator metadata for 3D storage cabinets and shelves.",
    )

    def get_url(self, asset) -> str:
        request = self.context.get("request")
        return request.build_absolute_uri(asset["url"]) if request else asset["url"]

    def get_detail_url(self, asset) -> str:
        detail = asset.get("detail_url") or ""
        request = self.context.get("request")
        return request.build_absolute_uri(detail) if request and detail else detail


class FloorplanDataSerializer(serializers.Serializer):
    rooms = MappingRoomSerializer(many=True)
    room_slots = MappingRoomSlotSerializer(many=True)
    stations = MappingStationSerializer(many=True)
    station_slots = MappingStationSlotSerializer(many=True)
    benches = MappingBenchSerializer(many=True)
    equipment = MappingEquipmentSerializer(many=True)
    visual_models = MappingVisualModelSerializer(many=True, required=False)


class ResourceMappingDataSerializer(FloorplanDataSerializer):
    licenses = MappingLicenseSerializer(many=True)
    license_assignments = MappingLicenseAssignmentSerializer(many=True)


class FloorplanMetaSerializer(serializers.Serializer):
    pagination = FloorplanPaginationSerializer()


class FloorplanResponseSerializer(serializers.Serializer):
    def get_fields(self):
        fields = super().get_fields()
        fields["data"] = FloorplanDataSerializer()
        fields["meta"] = FloorplanMetaSerializer()
        return fields


class ResourceMappingResponseSerializer(serializers.Serializer):
    """Response envelope with runtime reserved keys declared dynamically for schema generation."""

    def get_fields(self):
        fields = super().get_fields()
        fields["data"] = ResourceMappingDataSerializer()
        fields["meta"] = ResourceMappingMetaSerializer()
        return fields


_MAPPING_STATE_CHOICES = (
    ("fully_mapped", "Fully mapped"),
    ("needs_equipment", "Needs equipment"),
    ("needs_placement", "Needs placement"),
)


class BenchMappingListQuerySerializer(serializers.Serializer):
    """Allowlisted query of the bench mapping list (COL-3, COL-4)."""

    q = serializers.CharField(
        required=False,
        max_length=100,
        help_text="Matches the SKU or name of the bench, its station, its room or a unit placed on it.",
    )
    room_id = serializers.IntegerField(required=False, min_value=1)
    station_id = serializers.IntegerField(required=False, min_value=1)
    bench_id = serializers.IntegerField(required=False, min_value=1)
    equipment_category_id = serializers.IntegerField(
        required=False, min_value=1, help_text="Benches with at least one unit of this equipment category."
    )
    state = serializers.ChoiceField(
        choices=_MAPPING_STATE_CHOICES,
        required=False,
        help_text="needs_placement: no station in a room. needs_equipment: placed, no units. fully_mapped: both.",
    )
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=25)


class BenchMappingSummarySerializer(serializers.Serializer):
    benches = serializers.IntegerField(min_value=0, help_text="Benches matching the filters (state not applied).")
    fully_mapped = serializers.IntegerField(min_value=0)
    needs_equipment = serializers.IntegerField(min_value=0)
    needs_placement = serializers.IntegerField(min_value=0)
    equipment = serializers.IntegerField(min_value=0, help_text="Units placed on those benches.")


class BenchMappingPageSerializer(serializers.Serializer):
    count = serializers.IntegerField(min_value=0)
    page = serializers.IntegerField(min_value=1)
    page_size = serializers.IntegerField(min_value=1)
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)


class BenchMappingListMetaSerializer(serializers.Serializer):
    pagination = BenchMappingPageSerializer()
    summary = BenchMappingSummarySerializer()


class BenchMappingListResponseSerializer(serializers.Serializer):
    """A page of benches (``data.benches``) and only the rows they reference in the other collections."""

    def get_fields(self):
        fields = super().get_fields()
        fields["data"] = ResourceMappingDataSerializer()
        fields["meta"] = BenchMappingListMetaSerializer()
        return fields


__all__ = (
    "BenchMappingListQuerySerializer",
    "BenchMappingListResponseSerializer",
    "ResourceMappingQuerySerializer",
    "ResourceMappingResponseSerializer",
)
