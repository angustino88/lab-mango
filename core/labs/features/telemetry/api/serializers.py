"""Telemetry request and response payloads; serializers validate shape and never save models.

Wire rules (docs/api/response-standard.md): relations are `{id, name}` (targets add `type`, REL-13), enums are
`{value, label}`, date-times end in `_at`, booleans start with `is_`/`has_`, free-text search is `q`.
Requests name polymorphic targets with flat `<role>_type` / `<role>_id` pairs.
"""

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.fields import empty

from core.common.api.summary_serializers import UserReferenceSerializer, embedded_resource
from core.common.api.temporal_query import TemporalBoundField, TemporalRangeQueryMixin
from core.common.api.wire_names import relation_name
from core.labs.features.base.serializers import (
    AppModelSerializer,
    ChoiceReferenceSerializer,
    NamedReferenceSerializer,
    to_choice_reference,
)
from core.labs.features.telemetry.contracts import TargetRef
from core.labs.features.telemetry.queries.health import CONNECTIVITY_CHOICES, connectivity
from core.labs.models.telemetry import (
    GATEWAY_KINDS,
    SOURCE_KINDS,
    DeviceProfile,
    DeviceProfileStatus,
    DeviceProtocol,
    MetricAggregation,
    MetricCombination,
    MetricDefinition,
    MetricKind,
    ModbusFraming,
    SerialInterface,
    SerialParity,
    TelemetryChannel,
    TelemetryDevice,
    TelemetryDeviceKind,
    TelemetryDeviceRole,
    TelemetryDeviceState,
    TelemetryLevel,
    TelemetryReadingStatus,
    TelemetryRollupResolution,
    TelemetryTargetType,
    TelemetryThreshold,
    ThresholdRelativeTo,
)

# ---- relations ---------------------------------------------------------------------------------


class TargetSerializer(serializers.Serializer):
    """REL-13 polymorphic relation to a room, station, bench or equipment item."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    type = serializers.ChoiceField(choices=TelemetryTargetType.choices)

    class Meta:
        ref_name = "TelemetryTarget"


def target_reference(target) -> dict | None:
    if target is None:
        return None
    resource = getattr(target, target.target_type, None)
    name = relation_name(resource) if resource is not None else f"Deleted {target.target_type}"
    return {"id": target.resource_id, "name": name, "type": target.target_type}


def named(instance, name: str) -> dict | None:
    return {"id": instance.pk, "name": name} if instance is not None else None


def equipment_reference(equipment) -> dict | None:
    return named(equipment, equipment.name or equipment.sku) if equipment is not None else None


def optional_target(data: dict, role: str) -> TargetRef | None:
    """Turn `<role>_type` / `<role>_id` into a `TargetRef`; both or neither."""
    target_type, target_id = data.pop(f"{role}_type", None), data.pop(f"{role}_id", None)
    if target_type is None and target_id is None:
        return None
    if target_type is None or target_id is None:
        raise serializers.ValidationError({f"{role}_type": "Provide both the type and the ID."})
    return TargetRef(type=target_type, id=target_id)


def required_target(data: dict, role: str) -> TargetRef:
    target = optional_target(data, role)
    if target is None:
        raise serializers.ValidationError({f"{role}_type": "This field is required."})
    return target


def _target_fields(role: str, *, required: bool, help_text: str) -> dict:
    return {
        f"{role}_type": serializers.ChoiceField(
            choices=TelemetryTargetType.choices, required=required, help_text=help_text
        ),
        f"{role}_id": serializers.IntegerField(min_value=1, required=required),
    }


# ---- metrics and profiles ----------------------------------------------------------------------


class MetricSerializer(AppModelSerializer):
    kind = serializers.SerializerMethodField()
    aggregation = serializers.SerializerMethodField()
    combine = serializers.SerializerMethodField()

    class Meta:
        model = MetricDefinition
        fields = ("key", "name", "unit", "value_min", "value_max", "kind", "aggregation", "combine", "decimals")
        read_only_fields = fields

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_kind(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.kind, MetricKind.choices)

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_aggregation(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.aggregation, MetricAggregation.choices)

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_combine(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.combine, MetricCombination.choices)


class DeviceProfileSerializer(AppModelSerializer):
    reference = serializers.CharField(read_only=True, help_text="`key@version`, recorded on every reading.")
    protocol = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    channel_count = serializers.IntegerField(read_only=True)
    created_by = UserReferenceSerializer(source="creator", read_only=True, allow_null=True)
    updated_by = UserReferenceSerializer(source="last_modified_by", read_only=True, allow_null=True)

    class Meta:
        model = DeviceProfile
        fields = (
            "id",
            "key",
            "version",
            "reference",
            "protocol",
            "manufacturer",
            "model",
            "status",
            "read_map",
            "comm_defaults",
            "notes",
            "approved_at",
            "channel_count",
            "created_by",
            "updated_by",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_protocol(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.protocol, DeviceProtocol.choices)

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_status(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.status, DeviceProfileStatus.choices)


class DeviceProfileCreateSerializer(serializers.Serializer):
    # BDY-7: keys the server sets. A request that sends one is refused with 422 read_only_field.
    id = serializers.IntegerField(read_only=True)
    version = serializers.IntegerField(read_only=True)
    reference = serializers.CharField(read_only=True)
    status = ChoiceReferenceSerializer(read_only=True)
    approved_at = serializers.DateTimeField(read_only=True)
    channel_count = serializers.IntegerField(read_only=True)
    created_by = UserReferenceSerializer(read_only=True)
    updated_by = UserReferenceSerializer(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)

    key = serializers.CharField(max_length=64, help_text="Model code; an existing key gets a new version.")
    protocol = serializers.ChoiceField(choices=DeviceProtocol.choices)
    manufacturer = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    model = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    read_map = serializers.DictField(
        child=serializers.DictField(),
        allow_empty=False,
        help_text="Per metric key, how to read it (protocol-specific).",
    )
    comm_defaults = serializers.DictField(required=False, default=dict)
    notes = serializers.CharField(max_length=4000, required=False, allow_blank=True, default="")


class DeviceProfileListQuerySerializer(serializers.Serializer):
    key = serializers.CharField(required=False)
    status = serializers.ChoiceField(choices=DeviceProfileStatus.choices, required=False)
    protocol = serializers.ChoiceField(choices=DeviceProtocol.choices, required=False)
    q = serializers.CharField(required=False, help_text="Free-text search in key, manufacturer and model.")


# ---- channels ----------------------------------------------------------------------------------


class MeasuresSerializer(serializers.Serializer):
    target = TargetSerializer()
    started_at = serializers.DateTimeField()

    class Meta:
        ref_name = "TelemetryChannelMeasures"


class ChannelSerializer(AppModelSerializer):
    metric = serializers.SerializerMethodField()
    unit = serializers.CharField(source="metric.unit", read_only=True)
    unit_id = serializers.SerializerMethodField()
    profile = serializers.SerializerMethodField()
    measures = serializers.SerializerMethodField()
    field_device = serializers.SerializerMethodField()

    class Meta:
        model = TelemetryChannel
        fields = (
            "id",
            "label",
            "source",
            "metric",
            "unit",
            "is_enabled",
            "unit_id",
            "profile",
            "measures",
            "field_device",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_fields(self):
        fields = super().get_fields()
        fields["source"] = serializers.SerializerMethodField()  # declared here: `source` is a Field attribute
        return fields

    @extend_schema_field(NamedReferenceSerializer)
    def get_source(self, obj) -> dict | None:
        return named(obj.source, obj.source.model or obj.source.device_uid)

    @extend_schema_field(serializers.DictField(help_text="Relation `{id, name}`; `id` is the metric key."))
    def get_metric(self, obj) -> dict:
        return {"id": obj.metric.key, "name": obj.metric.name}

    @extend_schema_field(serializers.IntegerField(allow_null=True, help_text="Modbus unit ID (bus address)."))
    def get_unit_id(self, obj) -> int | None:
        settings = getattr(obj, "modbus_settings", None)
        return settings.unit_id if settings is not None else None

    @extend_schema_field(NamedReferenceSerializer(allow_null=True))
    def get_profile(self, obj) -> dict | None:
        settings = getattr(obj, "modbus_settings", None)
        return named(settings.profile, settings.profile.reference) if settings is not None else None

    @extend_schema_field(MeasuresSerializer(allow_null=True))
    def get_measures(self, obj) -> dict | None:
        bindings = getattr(obj, "open_bindings", None)
        if not bindings:
            return None
        return {"target": target_reference(bindings[0].target), "started_at": bindings[0].valid_from}

    @extend_schema_field(NamedReferenceSerializer(allow_null=True))
    def get_field_device(self, obj) -> dict | None:
        return equipment_reference(obj.field_device_equipment)


@embedded_resource
class EmbeddedChannelSerializer(ChannelSerializer):
    class Meta(ChannelSerializer.Meta):
        ref_name = "TelemetryEmbeddedChannel"


class ChannelsFromProfileSerializer(serializers.Serializer):
    unit_id = serializers.IntegerField(min_value=1, max_value=247, help_text="Modbus unit ID (bus address).")
    profile_id = serializers.IntegerField(min_value=1)
    metrics = serializers.ListField(
        child=serializers.CharField(), required=False, allow_empty=False, help_text="Default: all profile metrics."
    )
    field_device_equipment_id = serializers.IntegerField(required=False, allow_null=True, default=None)

    def get_fields(self):
        fields = super().get_fields()
        fields["label"] = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
        fields.update(_target_fields("target", required=False, help_text="What the new channels measure."))
        return fields


class ChannelUpdateSerializer(serializers.Serializer):
    # BDY-7: keys the server sets. A request that sends one is refused with 422 read_only_field.
    id = serializers.IntegerField(read_only=True)
    metric = serializers.DictField(read_only=True, help_text="Relation `{id, name}`; `id` is the metric key.")
    unit = serializers.CharField(read_only=True)
    unit_id = serializers.IntegerField(read_only=True)
    profile = NamedReferenceSerializer(read_only=True)
    measures = serializers.DictField(read_only=True, help_text="What the channel measures now, and since when.")
    field_device = NamedReferenceSerializer(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)

    is_enabled = serializers.BooleanField(required=False)
    field_device_equipment_id = serializers.IntegerField(required=False, allow_null=True)

    def get_fields(self):
        fields = super().get_fields()
        fields["label"] = serializers.CharField(max_length=120, required=False, allow_blank=True)
        fields["source"] = NamedReferenceSerializer(read_only=True)  # declared here: `source` is a Field attribute
        return fields


class BindTargetSerializer(serializers.Serializer):
    def get_fields(self):
        return _target_fields("target", required=True, help_text="Room, station, bench or equipment.")


# ---- devices -----------------------------------------------------------------------------------


class ModbusSettingsInputSerializer(serializers.Serializer):
    network_host = serializers.CharField(max_length=253, help_text="IP address or host name.")
    port = serializers.IntegerField(min_value=1, max_value=65535, required=False, default=502)
    framing = serializers.ChoiceField(choices=ModbusFraming.choices, required=False, default=ModbusFraming.MBAP)
    serial_interface = serializers.ChoiceField(
        choices=SerialInterface.choices, required=False, allow_blank=True, default=SerialInterface.NONE
    )
    baud_rate = serializers.IntegerField(required=False, allow_null=True, default=None)
    parity = serializers.ChoiceField(choices=SerialParity.choices, required=False, allow_blank=True, default="")
    data_bits = serializers.IntegerField(required=False, allow_null=True, default=None)
    stop_bits = serializers.IntegerField(required=False, allow_null=True, default=None)
    request_timeout_ms = serializers.IntegerField(required=False, default=800)
    has_shared_bus = serializers.BooleanField(
        required=False, default=True, help_text="A half-duplex bus is behind the device: one request at a time."
    )

    class Meta:
        ref_name = "TelemetryModbusSettingsInput"

    def to_internal_value(self, data):
        values = super().to_internal_value(data)
        # A partial update (PATCH) carries only the fields sent, so the rename applies only when present.
        if "has_shared_bus" in values:
            values["serialize_requests"] = values.pop("has_shared_bus")
        return values


class ModbusSettingsPatchSerializer(ModbusSettingsInputSerializer):
    """Merge patch of Modbus settings: every field is optional and a field not sent keeps its current value."""

    class Meta:
        ref_name = "TelemetryModbusSettingsPatch"

    def get_fields(self):
        fields = super().get_fields()
        for field in fields.values():
            # No defaults: a default would overwrite a stored value the client did not send.
            field.required = False
            field.default = empty
        return fields


class ModbusSettingsSerializer(serializers.Serializer):
    network_host = serializers.CharField()
    port = serializers.IntegerField()
    framing = serializers.SerializerMethodField()
    serial_interface = serializers.SerializerMethodField()
    baud_rate = serializers.IntegerField(allow_null=True)
    parity = serializers.SerializerMethodField()
    data_bits = serializers.IntegerField(allow_null=True)
    stop_bits = serializers.IntegerField(allow_null=True)
    request_timeout_ms = serializers.IntegerField()
    has_shared_bus = serializers.BooleanField(source="serialize_requests")

    class Meta:
        ref_name = "TelemetryModbusSettings"

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_framing(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.framing, ModbusFraming.choices)

    @extend_schema_field(ChoiceReferenceSerializer(allow_null=True))
    def get_serial_interface(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.serial_interface or None, SerialInterface.choices)

    @extend_schema_field(ChoiceReferenceSerializer(allow_null=True))
    def get_parity(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.parity or None, SerialParity.choices)


class DeviceSerializer(AppModelSerializer):
    role = serializers.SerializerMethodField()
    kind = serializers.SerializerMethodField()
    state = serializers.SerializerMethodField()
    equipment = serializers.SerializerMethodField()
    install_location = serializers.SerializerMethodField()
    room = serializers.SerializerMethodField()
    scope = serializers.SerializerMethodField()
    modbus = serializers.SerializerMethodField()
    channel_count = serializers.IntegerField(read_only=True)
    reported_by = serializers.SerializerMethodField()
    connectivity = serializers.SerializerMethodField(
        help_text="online, stale, offline or unknown; derived from last_seen_at (and, for a source, from its "
        "gateway). Separate from state and from the equipment's status."
    )
    last_probe = serializers.DictField(
        read_only=True, help_text="Sources: what the latest scan found (Modbus: `unit_ids` that answered)."
    )

    class Meta:
        model = TelemetryDevice
        fields: tuple[str, ...] = (
            "id",
            "role",
            "kind",
            "device_uid",
            "state",
            "manufacturer",
            "model",
            "equipment",
            "install_location",
            "room",
            "scope",
            "modbus",
            "channel_count",
            "config_version",
            "config_version_applied",
            "poll_interval_s",
            "push_interval_s",
            "reported_by",
            "last_seen_address",
            "first_seen_at",
            "last_seen_at",
            "connectivity",
            "scan_requested_at",
            "last_probe",
            "last_probe_at",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_connectivity(self, obj) -> dict[str, str] | None:
        return to_choice_reference(connectivity(obj), CONNECTIVITY_CHOICES)

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_role(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.role, TelemetryDeviceRole.choices)

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_kind(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.kind, TelemetryDeviceKind.choices)

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_state(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.state, TelemetryDeviceState.choices)

    @extend_schema_field(NamedReferenceSerializer(allow_null=True))
    def get_equipment(self, obj) -> dict | None:
        return equipment_reference(obj.equipment)

    @extend_schema_field(TargetSerializer(allow_null=True))
    def get_install_location(self, obj) -> dict | None:
        return target_reference(obj.installed_at)

    @extend_schema_field(NamedReferenceSerializer(allow_null=True))
    def get_room(self, obj) -> dict | None:
        room_id = getattr(obj, "installed_room_id", None)
        if room_id is not None:
            return {"id": room_id, "name": obj.installed_room_name}
        scopes = getattr(obj, "open_scopes", None) or []
        if scopes and scopes[0].target.room_id:
            return {"id": scopes[0].target.room_id, "name": scopes[0].target.room.name}
        return None

    @extend_schema_field(TargetSerializer(allow_null=True))
    def get_scope(self, obj) -> dict | None:
        scopes = getattr(obj, "open_scopes", None) or []
        return target_reference(scopes[0].target) if scopes else None

    @extend_schema_field(ModbusSettingsSerializer(allow_null=True))
    def get_modbus(self, obj) -> dict | None:
        settings = getattr(obj, "modbus_settings", None)
        return ModbusSettingsSerializer(settings).data if settings is not None else None

    @extend_schema_field(NamedReferenceSerializer(allow_null=True))
    def get_reported_by(self, obj) -> dict | None:
        return named(obj.reported_by, obj.reported_by.device_uid) if obj.reported_by else None


@embedded_resource
class EmbeddedDeviceSerializer(DeviceSerializer):
    class Meta(DeviceSerializer.Meta):
        ref_name = "TelemetryEmbeddedDevice"


class DeviceDetailSerializer(DeviceSerializer):
    channels = EmbeddedChannelSerializer(source="channel_list", many=True, read_only=True)

    class Meta(DeviceSerializer.Meta):
        fields = (*DeviceSerializer.Meta.fields, "channels")
        read_only_fields = fields


class DeviceListQuerySerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=TelemetryDeviceRole.choices, required=False)
    kind = serializers.ChoiceField(choices=TelemetryDeviceKind.choices, required=False)
    state = serializers.ChoiceField(choices=TelemetryDeviceState.choices, required=False)
    room_id = serializers.IntegerField(required=False, min_value=1, help_text="Installed in, or covering, this room.")
    q = serializers.CharField(required=False, help_text="Free-text search: UID, model, asset, IP address.")


class _DeviceWriteSerializer(serializers.Serializer):
    """BDY-7: keys the server sets on a device. A request that sends one is refused with 422 read_only_field."""

    id = serializers.IntegerField(read_only=True)
    role = ChoiceReferenceSerializer(read_only=True)
    state = ChoiceReferenceSerializer(read_only=True, help_text="Changes through the device actions.")
    connectivity = ChoiceReferenceSerializer(read_only=True)
    config_version = serializers.IntegerField(read_only=True)
    config_version_applied = serializers.IntegerField(read_only=True)
    first_seen_at = serializers.DateTimeField(read_only=True)
    last_seen_at = serializers.DateTimeField(read_only=True)
    last_seen_address = serializers.CharField(read_only=True)
    last_probe = serializers.DictField(read_only=True)
    last_probe_at = serializers.DateTimeField(read_only=True)
    scan_requested_at = serializers.DateTimeField(read_only=True)
    channel_count = serializers.IntegerField(read_only=True)
    channels = serializers.ListField(child=serializers.DictField(), read_only=True)
    reported_by = NamedReferenceSerializer(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)


class GatewayCreateSerializer(_DeviceWriteSerializer):
    equipment_id = serializers.IntegerField(min_value=1, help_text="The gateway PC's inventory asset.")
    kind = serializers.ChoiceField(choices=[(kind.value, kind.label) for kind in GATEWAY_KINDS])


class GatewayUpdateSerializer(_DeviceWriteSerializer):
    poll_interval_s = serializers.IntegerField(min_value=1, max_value=3600, required=False)
    push_interval_s = serializers.IntegerField(min_value=1, max_value=3600, required=False)


class _SourceWriteSerializer(_DeviceWriteSerializer):
    modbus = ModbusSettingsInputSerializer(required=False, allow_null=True, default=None)
    manufacturer = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    model = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")

    def get_fields(self):
        fields = super().get_fields()
        fields.update(_target_fields("install_location", required=True, help_text="Where the device physically is."))
        return fields


class SourceCreateSerializer(_SourceWriteSerializer):
    kind = serializers.ChoiceField(choices=[(kind.value, kind.label) for kind in SOURCE_KINDS])
    device_uid = serializers.CharField(max_length=64, help_text="MAC address or serial number from the label.")
    equipment_id = serializers.IntegerField(min_value=1, help_text="The device's inventory asset.")


class SourceClaimSerializer(_SourceWriteSerializer):
    equipment_id = serializers.IntegerField(min_value=1, help_text="The device's inventory asset.")


class SourceUpdateSerializer(_DeviceWriteSerializer):
    # No help_text: on a nested serializer it wraps the $ref in allOf, which oasdiff reports as breaking. The
    # TelemetryModbusSettingsPatch component's own description says that it is a merge patch.
    modbus = ModbusSettingsPatchSerializer(required=False)
    manufacturer = serializers.CharField(max_length=120, required=False, allow_blank=True)
    model = serializers.CharField(max_length=120, required=False, allow_blank=True)

    def get_fields(self):
        fields = super().get_fields()
        fields.update(_target_fields("install_location", required=False, help_text="Move the device."))
        return fields


class ScopeBindingSerializer(serializers.Serializer):
    gateway_id = serializers.IntegerField()
    target = TargetSerializer()
    started_at = serializers.DateTimeField()

    class Meta:
        ref_name = "TelemetryScopeBinding"


# ---- target overview ---------------------------------------------------------------------------


class TargetOverviewSerializer(serializers.Serializer):
    target = TargetSerializer()
    installed_devices = EmbeddedDeviceSerializer(many=True, help_text="Devices installed at this target.")
    channels = EmbeddedChannelSerializer(many=True, help_text="Measurements currently about this target.")

    class Meta:
        ref_name = "TelemetryTargetOverview"


# ---- measurements: current values and history (§7.2) ------------------------------------------


class _MeasurementQuerySerializer(serializers.Serializer):
    metrics = serializers.CharField(
        required=False, help_text="Comma-separated metric keys, e.g. power_w,temperature_c."
    )
    include_descendants = serializers.BooleanField(
        required=False, default=False, help_text="Also what is placed inside (stations, benches, equipment)."
    )

    def validate_metrics(self, value):
        keys = sorted({key.strip() for key in value.split(",") if key.strip()})
        unknown = set(keys) - set(MetricDefinition.objects.filter(pk__in=keys).values_list("pk", flat=True))
        if unknown:
            raise serializers.ValidationError(f"Unknown metrics: {', '.join(sorted(unknown))}.")
        return keys


class LatestQuerySerializer(_MeasurementQuerySerializer):
    pass


class HistoryQuerySerializer(TemporalRangeQueryMixin, _MeasurementQuerySerializer):
    temporal_range_fields = ("observed_at_gte", "observed_at_lt")

    resolution = serializers.ChoiceField(
        choices=[("raw", "Raw readings"), *TelemetryRollupResolution.choices],
        required=False,
        help_text="raw (≤ 24 h), 1m (≤ 30 d) or 1h (≤ 2 y); default 1m up to 2 days, else 1h.",
    )

    observed_at_gte = TemporalBoundField(
        required=False,
        help_text=(
            "Inclusive lower bound: points observed (or buckets starting) at or after this instant; default 24 h "
            "before observed_at_lt. YYYY-MM-DD (midnight in the server time zone) or an offset-aware RFC 3339 datetime."
        ),
    )
    observed_at_lt = TemporalBoundField(
        required=False,
        help_text=(
            "Exclusive upper bound: points observed (or buckets starting) before this instant; default now. "
            "YYYY-MM-DD (midnight in the server time zone) or an offset-aware RFC 3339 datetime."
        ),
    )


_METRIC_RELATION = serializers.DictField(help_text="Relation `{id, name}`; `id` is the metric key.")


def _metric_reference(metric) -> dict:
    return {"id": metric.key, "name": metric.name}


class LatestReadingSerializer(serializers.Serializer):
    channel = serializers.SerializerMethodField()
    target = serializers.SerializerMethodField()
    metric = serializers.SerializerMethodField()
    unit = serializers.CharField(source="metric.unit")
    value = serializers.DecimalField(max_digits=14, decimal_places=4, allow_null=True)
    status = serializers.SerializerMethodField()
    observed_at = serializers.DateTimeField()
    is_stale = serializers.BooleanField(help_text="Older than the gateway's expected reporting interval.")

    @extend_schema_field(NamedReferenceSerializer)
    def get_channel(self, obj) -> dict:
        return {"id": obj.channel_id, "name": obj.channel.label or obj.metric.name}

    @extend_schema_field(TargetSerializer)
    def get_target(self, obj) -> dict | None:
        return target_reference(obj.target)

    @extend_schema_field(_METRIC_RELATION)
    def get_metric(self, obj) -> dict:
        return _metric_reference(obj.metric)

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_status(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.status, TelemetryReadingStatus.choices)


class LatestReadingsSerializer(serializers.Serializer):
    target = TargetSerializer()
    readings = LatestReadingSerializer(many=True)

    class Meta:
        ref_name = "TelemetryLatestReadings"


class HistoryPointSerializer(serializers.Serializer):
    observed_at = serializers.DateTimeField(source="at", help_text="Bucket start, or the reading time when raw.")
    value = serializers.DecimalField(max_digits=18, decimal_places=4, help_text="Mean (counters: increase).")
    min = serializers.DecimalField(max_digits=18, decimal_places=4)
    max = serializers.DecimalField(max_digits=18, decimal_places=4)


class HistorySeriesSerializer(serializers.Serializer):
    target = serializers.SerializerMethodField()
    metric = serializers.SerializerMethodField()
    unit = serializers.CharField(source="metric.unit")
    channel = serializers.SerializerMethodField(help_text="Raw series only: the channel; otherwise channels combined.")
    points = HistoryPointSerializer(many=True)

    @extend_schema_field(TargetSerializer)
    def get_target(self, obj) -> dict | None:
        return target_reference(obj.target)

    @extend_schema_field(_METRIC_RELATION)
    def get_metric(self, obj) -> dict:
        return _metric_reference(obj.metric)

    @extend_schema_field(NamedReferenceSerializer(allow_null=True))
    def get_channel(self, obj) -> dict | None:
        return {"id": obj.channel_id, "name": f"channel {obj.channel_id}"} if obj.channel_id else None


class HistorySerializer(serializers.Serializer):
    target = TargetSerializer()
    resolution = serializers.SerializerMethodField()
    starts_at = serializers.DateTimeField(source="from")
    ends_at = serializers.DateTimeField(source="to")
    series = HistorySeriesSerializer(many=True)

    class Meta:
        ref_name = "TelemetryHistory"

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_resolution(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj["resolution"], [("raw", "Raw readings"), *TelemetryRollupResolution.choices])


# ---- energy consumption (metering only) ---------------------------------------------------------

ENERGY_INTERVALS = [("hour", "Per hour"), ("day", "Per day")]


class EnergyQuerySerializer(TemporalRangeQueryMixin, serializers.Serializer):
    temporal_range_fields = ("starts_at_gte", "starts_at_lt")

    interval = serializers.ChoiceField(
        choices=ENERGY_INTERVALS, required=False, default="day", help_text="hour (≤ 31 d) or day (≤ 731 d)."
    )
    metric = serializers.SlugField(required=False, default="energy_wh", help_text="A counter metric key.")
    include_descendants = serializers.BooleanField(
        required=False, default=True, help_text="Include what is placed inside (default yes)."
    )

    starts_at_gte = TemporalBoundField(
        required=False,
        help_text=(
            "Inclusive lower bound: hourly buckets starting at or after this instant; default local midnight 6 days "
            "before starts_at_lt. YYYY-MM-DD (midnight in the server time zone) or an offset-aware RFC 3339 datetime."
        ),
    )
    starts_at_lt = TemporalBoundField(
        required=False,
        help_text=(
            "Exclusive upper bound: hourly buckets starting before this instant; default now. YYYY-MM-DD (midnight "
            "in the server time zone) or an offset-aware RFC 3339 datetime."
        ),
    )


class EnergyBucketSerializer(serializers.Serializer):
    starts_at = serializers.DateTimeField(source="at", help_text="Hour, or local midnight per day.")
    value = serializers.DecimalField(max_digits=18, decimal_places=4)


class EnergyTargetSerializer(serializers.Serializer):
    target = serializers.SerializerMethodField()
    value = serializers.DecimalField(max_digits=18, decimal_places=4)

    @extend_schema_field(TargetSerializer)
    def get_target(self, obj) -> dict | None:
        return target_reference(obj["target"])


class EnergySerializer(serializers.Serializer):
    target = TargetSerializer()
    metric = serializers.SerializerMethodField()
    unit = serializers.CharField(source="metric.unit")
    interval = serializers.SerializerMethodField()
    starts_at = serializers.DateTimeField(source="from")
    ends_at = serializers.DateTimeField(source="to")
    consumption = serializers.DecimalField(
        source="total",
        max_digits=18,
        decimal_places=4,
        help_text=(
            "Consumed over the period, in `unit`. A meter on a room's feed or a station supersedes the meters "
            "inside it, so nothing is counted twice."
        ),
    )
    channel_count = serializers.IntegerField(help_text="Meter channels that contributed.")
    buckets = EnergyBucketSerializer(many=True)
    targets = EnergyTargetSerializer(
        many=True, help_text="Every metered target, largest first (≤ 50), including superseded meters."
    )

    class Meta:
        ref_name = "TelemetryEnergy"

    @extend_schema_field(_METRIC_RELATION)
    def get_metric(self, obj) -> dict:
        return _metric_reference(obj["metric"])

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_interval(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj["interval"], ENERGY_INTERVALS)


# ---- thresholds and the room scene (§7.5) ------------------------------------------------------

_BOUND_HELP = "In the metric's unit, or percent of power capacity when relative to it."


class ThresholdSerializer(AppModelSerializer):
    metric = serializers.SerializerMethodField()
    target = serializers.SerializerMethodField(help_text="Empty: the default for every target.")
    relative_to = serializers.SerializerMethodField()

    class Meta:
        model = TelemetryThreshold
        fields = (
            "id",
            "metric",
            "target",
            "relative_to",
            "critical_low",
            "warning_low",
            "warning_high",
            "critical_high",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    @extend_schema_field(_METRIC_RELATION)
    def get_metric(self, obj) -> dict:
        return _metric_reference(obj.metric)

    @extend_schema_field(TargetSerializer(allow_null=True))
    def get_target(self, obj) -> dict | None:
        return target_reference(obj.target)

    @extend_schema_field(ChoiceReferenceSerializer(allow_null=True))
    def get_relative_to(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.relative_to or None, ThresholdRelativeTo.choices)


class _ThresholdBoundsSerializer(serializers.Serializer):
    # BDY-7: keys the server sets. A request that sends one is refused with 422 read_only_field.
    id = serializers.IntegerField(read_only=True)
    metric = serializers.DictField(read_only=True, help_text="Relation `{id, name}`; `id` is the metric key.")
    target = serializers.DictField(read_only=True, help_text="Relation `{id, name, type}`.")
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)

    relative_to = serializers.ChoiceField(
        choices=ThresholdRelativeTo.choices, required=False, allow_blank=True, help_text="Empty: absolute."
    )
    critical_low = serializers.DecimalField(14, 4, required=False, allow_null=True, help_text=_BOUND_HELP)
    warning_low = serializers.DecimalField(14, 4, required=False, allow_null=True, help_text=_BOUND_HELP)
    warning_high = serializers.DecimalField(14, 4, required=False, allow_null=True, help_text=_BOUND_HELP)
    critical_high = serializers.DecimalField(14, 4, required=False, allow_null=True, help_text=_BOUND_HELP)


class ThresholdCreateSerializer(_ThresholdBoundsSerializer):
    metric_id = serializers.CharField(max_length=64, help_text="Metric key, e.g. temperature_c.")

    def get_fields(self):
        fields = super().get_fields()
        fields.update(_target_fields("target", required=False, help_text="Omit both for the default."))
        return fields


class ThresholdUpdateSerializer(_ThresholdBoundsSerializer):
    # BDY-7: what a threshold is about is fixed at creation; sending it on a change is 422 read_only_field.
    metric_id = serializers.CharField(read_only=True)
    target_type = serializers.CharField(read_only=True)
    target_id = serializers.IntegerField(read_only=True)


class ThresholdListQuerySerializer(serializers.Serializer):
    metric_id = serializers.CharField(required=False)


class MetricStateSerializer(serializers.Serializer):
    value = serializers.DecimalField(max_digits=18, decimal_places=4, allow_null=True)
    observed_at = serializers.DateTimeField(allow_null=True)
    is_stale = serializers.BooleanField(help_text="No reading within the gateway's expected interval.")
    level = serializers.SerializerMethodField()
    capacity = serializers.DecimalField(
        max_digits=18, decimal_places=4, allow_null=True, help_text="Power capacity the bands are relative to."
    )
    channel_count = serializers.IntegerField(source="channels")

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_level(self, obj) -> dict[str, str] | None:
        return to_choice_reference(obj.level, TelemetryLevel.choices)


def _level(value) -> dict[str, str] | None:
    return to_choice_reference(value, TelemetryLevel.choices)


@embedded_resource
class SceneRoomSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    metrics = serializers.DictField(child=MetricStateSerializer(), help_text="Keyed by metric key.")
    level = serializers.SerializerMethodField(help_text="Worst level of the metrics; unknown without fresh data.")

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_level(self, obj) -> dict[str, str] | None:
        return _level(obj["level"])


class SceneChildrenSerializer(serializers.Serializer):
    benches_with_telemetry = serializers.IntegerField()
    equipment_with_telemetry = serializers.IntegerField()
    worst_level = serializers.SerializerMethodField()

    @extend_schema_field(ChoiceReferenceSerializer)
    def get_worst_level(self, obj) -> dict[str, str] | None:
        return _level(obj["worst_level"])


@embedded_resource
class SceneStationSerializer(SceneRoomSerializer):
    children = SceneChildrenSerializer(help_text="Benches and equipment inside with their own measurements.")

    class Meta:
        ref_name = "TelemetrySceneStation"


class SceneSerializer(serializers.Serializer):
    room = SceneRoomSerializer()
    stations = SceneStationSerializer(many=True)
    devices = EmbeddedDeviceSerializer(many=True, help_text="Sources installed in the room, with connectivity.")
    gateway = EmbeddedDeviceSerializer(allow_null=True, help_text="The room's gateway, if any.")
    thresholds_version = serializers.IntegerField(help_text="Changes when thresholds change; refetch then.")

    class Meta:
        ref_name = "TelemetryScene"
