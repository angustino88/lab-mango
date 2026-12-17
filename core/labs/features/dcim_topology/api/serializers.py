"""Request and response serializers for 3D DCIM facility topology endpoints."""

from __future__ import annotations

from decimal import Decimal

from rest_framework import serializers

from core.common.api.summary_serializers import choice_field, embedded_resource
from core.labs.models import (
    AshraeClass,
    CablePathway,
    ContainmentZoneType,
    DcimLinkType,
    DcimNodeKind,
    PowerFeedBus,
)


@embedded_resource
class DcimNodeSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    room_id = serializers.IntegerField(read_only=True)
    code = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)
    kind = choice_field(DcimNodeKind.choices)
    power_feed = choice_field(PowerFeedBus.choices)
    position_x_mm = serializers.IntegerField(read_only=True)
    position_y_mm = serializers.IntegerField(read_only=True)
    elevation_mm = serializers.IntegerField(read_only=True)
    width_mm = serializers.IntegerField(read_only=True)
    depth_mm = serializers.IntegerField(read_only=True)
    height_mm = serializers.IntegerField(read_only=True)
    orientation_degrees = serializers.IntegerField(read_only=True)
    rated_power_w = serializers.IntegerField(allow_null=True, read_only=True)
    rated_cooling_w = serializers.IntegerField(allow_null=True, read_only=True)
    supply_air_temp_c = serializers.DecimalField(max_digits=5, decimal_places=2, allow_null=True, read_only=True)
    airflow_cfm = serializers.IntegerField(allow_null=True, read_only=True)
    is_redundant = serializers.BooleanField(read_only=True)
    metadata = serializers.DictField(read_only=True)
    visual_model_id = serializers.IntegerField(allow_null=True, read_only=True)
    created_at = serializers.DateTimeField(source="created", read_only=True)
    updated_at = serializers.DateTimeField(source="modified", read_only=True)


class DcimNodeCreateSerializer(serializers.Serializer):
    code = serializers.CharField(min_length=1, max_length=32)
    name = serializers.CharField(min_length=1, max_length=120)
    kind = serializers.ChoiceField(choices=DcimNodeKind.choices)
    power_feed = serializers.ChoiceField(choices=PowerFeedBus.choices, required=False, default=PowerFeedBus.NONE)
    position_x_mm = serializers.IntegerField(min_value=-100000, max_value=100000, required=False, default=0)
    position_y_mm = serializers.IntegerField(min_value=-100000, max_value=100000, required=False, default=0)
    elevation_mm = serializers.IntegerField(min_value=-2000, max_value=10000, required=False, default=0)
    width_mm = serializers.IntegerField(min_value=100, max_value=20000, required=False, default=800)
    depth_mm = serializers.IntegerField(min_value=100, max_value=20000, required=False, default=800)
    height_mm = serializers.IntegerField(min_value=50, max_value=6000, required=False, default=2000)
    orientation_degrees = serializers.IntegerField(min_value=0, max_value=359, required=False, default=0)
    rated_power_w = serializers.IntegerField(min_value=1, allow_null=True, required=False, default=None)
    rated_cooling_w = serializers.IntegerField(min_value=1, allow_null=True, required=False, default=None)
    supply_air_temp_c = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=5, max_value=40, allow_null=True, required=False, default=None
    )
    airflow_cfm = serializers.IntegerField(min_value=1, allow_null=True, required=False, default=None)
    is_redundant = serializers.BooleanField(required=False, default=False)
    metadata = serializers.DictField(required=False, default=dict)
    visual_model_id = serializers.IntegerField(min_value=1, allow_null=True, required=False, default=None)


class DcimNodeUpdateSerializer(serializers.Serializer):
    code = serializers.CharField(min_length=1, max_length=32, required=False)
    name = serializers.CharField(min_length=1, max_length=120, required=False)
    kind = serializers.ChoiceField(choices=DcimNodeKind.choices, required=False)
    power_feed = serializers.ChoiceField(choices=PowerFeedBus.choices, required=False)
    position_x_mm = serializers.IntegerField(min_value=-100000, max_value=100000, required=False)
    position_y_mm = serializers.IntegerField(min_value=-100000, max_value=100000, required=False)
    elevation_mm = serializers.IntegerField(min_value=-2000, max_value=10000, required=False)
    width_mm = serializers.IntegerField(min_value=100, max_value=20000, required=False)
    depth_mm = serializers.IntegerField(min_value=100, max_value=20000, required=False)
    height_mm = serializers.IntegerField(min_value=50, max_value=6000, required=False)
    orientation_degrees = serializers.IntegerField(min_value=0, max_value=359, required=False)
    rated_power_w = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    rated_cooling_w = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    supply_air_temp_c = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=5, max_value=40, allow_null=True, required=False
    )
    airflow_cfm = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    is_redundant = serializers.BooleanField(required=False)
    metadata = serializers.DictField(required=False)
    visual_model_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)


class WaypointsField(serializers.ListField):
    def __init__(self, **kwargs):
        super().__init__(
            child=serializers.ListField(
                child=serializers.IntegerField(min_value=-100000, max_value=100000),
                min_length=3,
                max_length=3,
            ),
            max_length=32,
            **kwargs,
        )


@embedded_resource
class DcimLinkSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    room_id = serializers.IntegerField(read_only=True)
    label = serializers.CharField(allow_blank=True, read_only=True)  # type: ignore[assignment]
    link_type = choice_field(DcimLinkType.choices)
    power_feed = choice_field(PowerFeedBus.choices)
    pathway = choice_field(CablePathway.choices)
    source_node_id = serializers.IntegerField(allow_null=True, read_only=True)
    source_station_id = serializers.IntegerField(allow_null=True, read_only=True)
    target_node_id = serializers.IntegerField(allow_null=True, read_only=True)
    target_station_id = serializers.IntegerField(allow_null=True, read_only=True)
    rated_capacity_w = serializers.IntegerField(allow_null=True, read_only=True)
    bandwidth_gbps = serializers.DecimalField(max_digits=8, decimal_places=2, allow_null=True, read_only=True)
    source_port = serializers.CharField(allow_blank=True, read_only=True)
    target_port = serializers.CharField(allow_blank=True, read_only=True)
    waypoints_mm = WaypointsField(read_only=True)
    created_at = serializers.DateTimeField(source="created", read_only=True)
    updated_at = serializers.DateTimeField(source="modified", read_only=True)


class DcimLinkCreateSerializer(serializers.Serializer):
    label = serializers.CharField(max_length=64, allow_blank=True, required=False, default="")  # type: ignore[assignment]
    link_type = serializers.ChoiceField(choices=DcimLinkType.choices)
    power_feed = serializers.ChoiceField(choices=PowerFeedBus.choices, required=False, default=PowerFeedBus.NONE)
    pathway = serializers.ChoiceField(choices=CablePathway.choices, required=False, default=CablePathway.OVERHEAD)
    source_node_id = serializers.IntegerField(min_value=1, allow_null=True, required=False, default=None)
    source_station_id = serializers.IntegerField(min_value=1, allow_null=True, required=False, default=None)
    target_node_id = serializers.IntegerField(min_value=1, allow_null=True, required=False, default=None)
    target_station_id = serializers.IntegerField(min_value=1, allow_null=True, required=False, default=None)
    rated_capacity_w = serializers.IntegerField(min_value=1, allow_null=True, required=False, default=None)
    bandwidth_gbps = serializers.DecimalField(
        max_digits=8, decimal_places=2, min_value=Decimal("0.01"), allow_null=True, required=False, default=None
    )
    source_port = serializers.CharField(max_length=64, allow_blank=True, required=False, default="")
    target_port = serializers.CharField(max_length=64, allow_blank=True, required=False, default="")
    waypoints_mm = WaypointsField(required=False, default=list)


class DcimLinkUpdateSerializer(serializers.Serializer):
    label = serializers.CharField(max_length=64, allow_blank=True, required=False)  # type: ignore[assignment]
    link_type = serializers.ChoiceField(choices=DcimLinkType.choices, required=False)
    power_feed = serializers.ChoiceField(choices=PowerFeedBus.choices, required=False)
    pathway = serializers.ChoiceField(choices=CablePathway.choices, required=False)
    source_node_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    source_station_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    target_node_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    target_station_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    rated_capacity_w = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    bandwidth_gbps = serializers.DecimalField(
        max_digits=8, decimal_places=2, min_value=Decimal("0.01"), allow_null=True, required=False
    )
    source_port = serializers.CharField(max_length=64, allow_blank=True, required=False)
    target_port = serializers.CharField(max_length=64, allow_blank=True, required=False)
    waypoints_mm = WaypointsField(required=False)


@embedded_resource
class DcimContainmentZoneSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    room_id = serializers.IntegerField(read_only=True)
    code = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)
    zone_type = choice_field(ContainmentZoneType.choices)
    ashrae_class = choice_field(AshraeClass.choices)
    x_mm = serializers.IntegerField(read_only=True)
    y_mm = serializers.IntegerField(read_only=True)
    width_mm = serializers.IntegerField(read_only=True)
    depth_mm = serializers.IntegerField(read_only=True)
    height_mm = serializers.IntegerField(read_only=True)
    target_temp_min_c = serializers.DecimalField(max_digits=5, decimal_places=2, read_only=True)
    target_temp_max_c = serializers.DecimalField(max_digits=5, decimal_places=2, read_only=True)
    is_enclosed = serializers.BooleanField(read_only=True)
    created_at = serializers.DateTimeField(source="created", read_only=True)
    updated_at = serializers.DateTimeField(source="modified", read_only=True)


class DcimContainmentZoneCreateSerializer(serializers.Serializer):
    code = serializers.CharField(min_length=1, max_length=32)
    name = serializers.CharField(min_length=1, max_length=120)
    zone_type = serializers.ChoiceField(choices=ContainmentZoneType.choices)
    ashrae_class = serializers.ChoiceField(
        choices=AshraeClass.choices, required=False, default=AshraeClass.RECOMMENDED
    )
    x_mm = serializers.IntegerField(min_value=-100000, max_value=100000, required=False, default=0)
    y_mm = serializers.IntegerField(min_value=-100000, max_value=100000, required=False, default=0)
    width_mm = serializers.IntegerField(min_value=200, max_value=50000, required=False, default=2400)
    depth_mm = serializers.IntegerField(min_value=200, max_value=50000, required=False, default=1200)
    height_mm = serializers.IntegerField(min_value=500, max_value=6000, required=False, default=2400)
    target_temp_min_c = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=0, max_value=60, required=False, default=Decimal("18.00")
    )
    target_temp_max_c = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=0, max_value=65, required=False, default=Decimal("27.00")
    )
    is_enclosed = serializers.BooleanField(required=False, default=True)


class DcimContainmentZoneUpdateSerializer(serializers.Serializer):
    code = serializers.CharField(min_length=1, max_length=32, required=False)
    name = serializers.CharField(min_length=1, max_length=120, required=False)
    zone_type = serializers.ChoiceField(choices=ContainmentZoneType.choices, required=False)
    ashrae_class = serializers.ChoiceField(choices=AshraeClass.choices, required=False)
    x_mm = serializers.IntegerField(min_value=-100000, max_value=100000, required=False)
    y_mm = serializers.IntegerField(min_value=-100000, max_value=100000, required=False)
    width_mm = serializers.IntegerField(min_value=200, max_value=50000, required=False)
    depth_mm = serializers.IntegerField(min_value=200, max_value=50000, required=False)
    height_mm = serializers.IntegerField(min_value=500, max_value=6000, required=False)
    target_temp_min_c = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=0, max_value=60, required=False
    )
    target_temp_max_c = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=0, max_value=65, required=False
    )
    is_enclosed = serializers.BooleanField(required=False)


class DcimPowerSummarySerializer(serializers.Serializer):
    capacity_w = serializers.IntegerField(min_value=0)
    it_load_w = serializers.FloatField(min_value=0)
    feed_a_load_w = serializers.FloatField(min_value=0)
    feed_b_load_w = serializers.FloatField(min_value=0)
    estimated_pue = serializers.FloatField(allow_null=True)
    measured_pue = serializers.FloatField(
        allow_null=True, help_text="Metered room feed power over metered IT load; null unless both are metered."
    )
    pue_basis = serializers.ChoiceField(
        choices=["measured", "estimated"],
        allow_null=True,
        help_text="Which PUE the dashboard should show: measured when available, else estimated.",
    )
    facility_power_w = serializers.FloatField(
        allow_null=True, min_value=0, help_text="Current power of the channels bound to the room's own feed."
    )
    metered_station_count = serializers.IntegerField(
        min_value=0, help_text="Placed stations whose load comes from a live power reading."
    )
    redundant_station_count = serializers.IntegerField(min_value=0)
    unfed_station_count = serializers.IntegerField(min_value=0)
    spof_station_ids = serializers.ListField(child=serializers.IntegerField())


class DcimThermalSummarySerializer(serializers.Serializer):
    cooling_capacity_w = serializers.IntegerField(min_value=0)
    heat_load_w = serializers.FloatField(min_value=0)
    cooling_utilization_ratio = serializers.FloatField(allow_null=True)
    ashrae_compliant_count = serializers.IntegerField(min_value=0)
    ashrae_excursion_count = serializers.IntegerField(min_value=0)
    avg_dew_point_c = serializers.FloatField(allow_null=True)
    max_inlet_temp_c = serializers.FloatField(allow_null=True)


@embedded_resource
class DcimVisualModelSerializer(serializers.Serializer):
    """3D model of a node, as the room mapping sends station models."""

    id = serializers.IntegerField()
    url = serializers.SerializerMethodField()
    detail_url = serializers.SerializerMethodField(help_text="Close-up GLB, or an empty string: then use url.")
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


class RoomDcimTopologySerializer(serializers.Serializer):
    room_id = serializers.IntegerField()
    nodes = DcimNodeSerializer(many=True)
    visual_models = DcimVisualModelSerializer(
        many=True, required=False, help_text="Models of the nodes that have one."
    )
    links = DcimLinkSerializer(many=True)
    containment_zones = DcimContainmentZoneSerializer(many=True)
    power_summary = DcimPowerSummarySerializer()
    thermal_summary = DcimThermalSummarySerializer()
    can_edit = serializers.BooleanField()


class BootstrapRoomTopologySerializer(serializers.Serializer):
    is_replace = serializers.BooleanField(
        required=False,
        default=False,
        help_text="When true, replaces existing facility nodes, links, and containment zones in the room.",
    )
