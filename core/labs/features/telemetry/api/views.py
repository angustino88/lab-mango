"""Telemetry configuration HTTP mapping only; each handler calls one command or selector.

Access: coordinators and admins (`LAB_OPERATIONS_ACCESS`, inherited); approving a device profile additionally
needs the lab admin role, enforced in the command (`ProfileApprovalForbidden`, 403).
"""

from django.urls import reverse
from drf_api_contracts import OperationContract, ResponseContract

from core.common.api.api_views import AppListAPIView
from core.common.api.pagination import PAGE_QUERY_PARAMS, PageNumberQuerySerializer, with_page_query
from core.labs.features.base import DASHBOARD_ACCESS, CommandAPIView, operation
from core.labs.features.telemetry import application as commands
from core.labs.features.telemetry import queries
from core.labs.features.telemetry.queries import energy, readings
from core.labs.features.telemetry.queries.scene import room_scene
from core.labs.models.telemetry import TelemetryThreshold
from core.users.public import LabsPermission, has_permission

from .serializers import (
    BindTargetSerializer,
    ChannelSerializer,
    ChannelsFromProfileSerializer,
    ChannelUpdateSerializer,
    DeviceDetailSerializer,
    DeviceListQuerySerializer,
    DeviceProfileCreateSerializer,
    DeviceProfileListQuerySerializer,
    DeviceProfileSerializer,
    DeviceSerializer,
    EnergyQuerySerializer,
    EnergySerializer,
    GatewayCreateSerializer,
    GatewayUpdateSerializer,
    HistoryQuerySerializer,
    HistorySerializer,
    LatestQuerySerializer,
    LatestReadingsSerializer,
    MetricSerializer,
    SceneSerializer,
    ScopeBindingSerializer,
    SourceClaimSerializer,
    SourceCreateSerializer,
    SourceUpdateSerializer,
    TargetOverviewSerializer,
    ThresholdCreateSerializer,
    ThresholdListQuerySerializer,
    ThresholdSerializer,
    ThresholdUpdateSerializer,
    optional_target,
    required_target,
    target_reference,
)


class TelemetryAPIView(AppListAPIView, CommandAPIView):
    schema_tags = ("Telemetry",)

    def filters(self):
        values, error = self.validate_query()
        filters = {key: value for key, value in (values or {}).items() if key not in PAGE_QUERY_PARAMS}
        if "q" in filters:
            filters["search"] = filters.pop("q")
        return filters, error

    def body(self, *, partial: bool = False):
        serializer, error = self.validate_request(partial=partial)
        return (dict(serializer.validated_data) if serializer is not None else {}), error


class _CreatesDevice:
    # The created gateway or source is read at /telemetry/devices/{id} (HTTP-4, audit F-15). No docstring:
    # a view's docstring becomes its OpenAPI description.

    def created_location_path(self, payload) -> str:
        return reverse("api:telemetry-device-detail", kwargs={"device_id": payload["id"]})


def _device(device):
    return queries.get_device(device_id=device.pk)


def _modbus(values):
    return commands.ModbusSettingsInput(**values) if values else None


# ---- reference data ----------------------------------------------------------------------------


class MetricListAPIView(TelemetryAPIView):
    get_contract = operation("TelemetryMetricList", MetricSerializer, query=PageNumberQuerySerializer, many=True)

    def handle_get(self, request, **kwargs):
        _, error = self.filters()
        return error or self._execute(queries.list_metrics)


class DeviceProfileListCreateAPIView(TelemetryAPIView):
    get_contract = operation(
        "TelemetryDeviceProfileList",
        DeviceProfileSerializer,
        query=with_page_query(DeviceProfileListQuerySerializer),
        many=True,
    )
    post_contract = operation(
        "TelemetryDeviceProfileCreate", DeviceProfileSerializer, request=DeviceProfileCreateSerializer, created=True
    )

    def handle_get(self, request, **kwargs):
        filters, error = self.filters()
        return error or self._execute(lambda: queries.list_device_profiles(**filters))

    def handle_post(self, request, **kwargs):
        values, error = self.body()
        if error is not None:
            return error
        command = commands.CreateDeviceProfileInput(**values)
        return self._execute(
            lambda: commands.create_device_profile(command, actor=self.acting_user),
            project=lambda profile: queries.get_device_profile(profile_id=profile.pk),
        )


class DeviceProfileDetailAPIView(TelemetryAPIView):
    get_contract = operation("TelemetryDeviceProfileDetail", DeviceProfileSerializer)

    def handle_get(self, request, profile_id, **kwargs):
        return self._execute(lambda: queries.get_device_profile(profile_id=profile_id))


class DeviceProfileApproveAPIView(TelemetryAPIView):
    post_contract = operation("TelemetryDeviceProfileApprove", DeviceProfileSerializer, forbidden=True)

    def handle_post(self, request, profile_id, **kwargs):
        return self._execute(
            lambda: commands.approve_device_profile(
                commands.ApproveDeviceProfileInput(profile_id), actor=self.acting_user
            ),
            project=lambda profile: queries.get_device_profile(profile_id=profile.pk),
        )


# ---- devices -----------------------------------------------------------------------------------


class DeviceListAPIView(TelemetryAPIView):
    get_contract = operation(
        "TelemetryDeviceList", DeviceSerializer, query=with_page_query(DeviceListQuerySerializer), many=True
    )

    def handle_get(self, request, **kwargs):
        filters, error = self.filters()
        return error or self._execute(lambda: queries.list_devices(**filters))


class DeviceDetailAPIView(TelemetryAPIView):
    get_contract = operation("TelemetryDeviceDetail", DeviceDetailSerializer)

    def handle_get(self, request, device_id, **kwargs):
        return self._execute(lambda: queries.get_device(device_id=device_id))


class DeviceClaimAPIView(TelemetryAPIView):
    post_contract = operation("TelemetryDeviceClaim", DeviceDetailSerializer, request=SourceClaimSerializer)

    def handle_post(self, request, device_id, **kwargs):
        values, error = self.body()
        if error is not None:
            return error
        installed_at = required_target(values, "install_location")
        command = commands.ClaimSourceInput(
            device_id=device_id, installed_at=installed_at, **{**values, "modbus": _modbus(values.get("modbus"))}
        )
        return self._execute(lambda: commands.claim_source(command, actor=self.acting_user), project=_device)


class DeviceRetireAPIView(TelemetryAPIView):
    post_contract = operation("TelemetryDeviceRetire", DeviceDetailSerializer)

    def handle_post(self, request, device_id, **kwargs):
        command = commands.RetireDeviceInput(device_id)
        return self._execute(lambda: commands.retire_device(command, actor=self.acting_user), project=_device)


class SourceScanRequestAPIView(TelemetryAPIView):
    """Ask the gateway that reaches this source to probe it; the result arrives as the device's `last_probe`."""

    post_contract = operation("TelemetrySourceRequestScan", DeviceDetailSerializer)

    def handle_post(self, request, device_id, **kwargs):
        return self._execute(lambda: commands.request_scan(device_id, actor=self.acting_user), project=_device)


class GatewayCreateAPIView(_CreatesDevice, TelemetryAPIView):
    post_contract = operation(
        "TelemetryGatewayCreate", DeviceDetailSerializer, request=GatewayCreateSerializer, created=True
    )

    def handle_post(self, request, **kwargs):
        values, error = self.body()
        if error is not None:
            return error
        command = commands.RegisterGatewayInput(**values)
        return self._execute(lambda: commands.register_gateway(command, actor=self.acting_user), project=_device)


class GatewayDetailAPIView(TelemetryAPIView):
    patch_contract = operation("TelemetryGatewayUpdate", DeviceDetailSerializer, request=GatewayUpdateSerializer)

    def handle_patch(self, request, device_id, **kwargs):
        values, error = self.body(partial=True)
        if error is not None:
            return error
        command = commands.UpdateGatewayInput(gateway_id=device_id, **values)
        return self._execute(lambda: commands.update_gateway(command, actor=self.acting_user), project=_device)


class GatewayScopeAPIView(TelemetryAPIView):
    post_contract = operation("TelemetryGatewayBindScope", ScopeBindingSerializer, request=BindTargetSerializer)

    def handle_post(self, request, device_id, **kwargs):
        values, error = self.body()
        if error is not None:
            return error
        target = required_target(values, "target")
        command = commands.BindGatewayScopeInput(gateway_id=device_id, target=target)
        return self._execute(
            lambda: commands.bind_gateway_scope(command, actor=self.acting_user),
            project=lambda binding: {
                "gateway_id": binding.gateway_id,
                "target": target_reference(binding.target),
                "started_at": binding.valid_from,
            },
        )


class SourceCreateAPIView(_CreatesDevice, TelemetryAPIView):
    post_contract = operation(
        "TelemetrySourceCreate", DeviceDetailSerializer, request=SourceCreateSerializer, created=True
    )

    def handle_post(self, request, **kwargs):
        values, error = self.body()
        if error is not None:
            return error
        installed_at = required_target(values, "install_location")
        command = commands.RegisterSourceInput(
            installed_at=installed_at, **{**values, "modbus": _modbus(values.get("modbus"))}
        )
        return self._execute(lambda: commands.register_source(command, actor=self.acting_user), project=_device)


class SourceDetailAPIView(TelemetryAPIView):
    patch_contract = operation("TelemetrySourceUpdate", DeviceDetailSerializer, request=SourceUpdateSerializer)

    def handle_patch(self, request, device_id, **kwargs):
        values, error = self.body(partial=True)
        if error is not None:
            return error
        installed_at = optional_target(values, "install_location")
        modbus_changes = values.pop("modbus", None)
        command = commands.UpdateSourceInput(
            device_id=device_id, installed_at=installed_at, modbus_changes=modbus_changes, **values
        )
        return self._execute(lambda: commands.update_source(command, actor=self.acting_user), project=_device)


class SourceChannelListAPIView(TelemetryAPIView):
    get_contract = operation(
        "TelemetrySourceChannelList", ChannelSerializer, query=PageNumberQuerySerializer, many=True
    )
    post_contract = operation(
        "TelemetrySourceChannelsFromProfile",
        DeviceDetailSerializer,
        request=ChannelsFromProfileSerializer,
        created=True,
    )

    def handle_get(self, request, device_id, **kwargs):
        _, error = self.filters()
        return error or self._execute(lambda: queries.list_source_channels(source_id=device_id))

    def created_location_path(self, payload) -> str:
        # Several channels are created and the body is their source, so ``Location`` names the channel list
        # (HTTP-4, audit F-15); there is no ``/sources/{id}/channels/{id}`` route.
        return self.request.path

    def handle_post(self, request, device_id, **kwargs):
        values, error = self.body()
        if error is not None:
            return error
        metrics = values.pop("metrics", None)
        target = optional_target(values, "target")
        command = commands.CreateChannelsFromProfileInput(
            source_id=device_id, metrics=tuple(metrics) if metrics else None, target=target, **values
        )
        return self._execute(
            lambda: commands.create_channels_from_profile(command, actor=self.acting_user),
            project=lambda _: queries.get_device(device_id=device_id),
        )


class SourceBindTargetAPIView(TelemetryAPIView):
    post_contract = operation("TelemetrySourceBindTarget", DeviceDetailSerializer, request=BindTargetSerializer)

    def handle_post(self, request, device_id, **kwargs):
        values, error = self.body()
        if error is not None:
            return error
        target = required_target(values, "target")
        command = commands.BindSourceTargetInput(source_id=device_id, target=target)
        return self._execute(
            lambda: commands.bind_source_target(command, actor=self.acting_user),
            project=lambda _: queries.get_device(device_id=device_id),
        )


# ---- channels ----------------------------------------------------------------------------------


def _channel(channel):
    return queries.get_channel(channel_id=channel.pk)


class ChannelDetailAPIView(TelemetryAPIView):
    get_contract = operation("TelemetryChannelDetail", ChannelSerializer)
    patch_contract = operation("TelemetryChannelUpdate", ChannelSerializer, request=ChannelUpdateSerializer)

    def handle_get(self, request, channel_id, **kwargs):
        return self._execute(lambda: queries.get_channel(channel_id=channel_id))

    def handle_patch(self, request, channel_id, **kwargs):
        values, error = self.body(partial=True)
        if error is not None:
            return error
        command = commands.UpdateChannelInput(
            channel_id=channel_id,
            label=values.get("label"),
            is_enabled=values.get("is_enabled"),
            field_device_equipment_id=values.get("field_device_equipment_id"),
            set_field_device="field_device_equipment_id" in values,
        )
        return self._execute(lambda: commands.update_channel(command, actor=self.acting_user), project=_channel)


class ChannelBindTargetAPIView(TelemetryAPIView):
    post_contract = operation("TelemetryChannelBindTarget", ChannelSerializer, request=BindTargetSerializer)

    def handle_post(self, request, channel_id, **kwargs):
        values, error = self.body()
        if error is not None:
            return error
        target = required_target(values, "target")
        command = commands.BindChannelTargetInput(channel_id=channel_id, target=target)
        return self._execute(
            lambda: commands.bind_channel_target(command, actor=self.acting_user),
            project=lambda _: queries.get_channel(channel_id=channel_id),
        )


class ChannelUnbindAPIView(TelemetryAPIView):
    post_contract = operation("TelemetryChannelUnbind", ChannelSerializer)

    def handle_post(self, request, channel_id, **kwargs):
        command = commands.UnbindChannelInput(channel_id)
        return self._execute(
            lambda: commands.unbind_channel(command, actor=self.acting_user),
            project=lambda _: queries.get_channel(channel_id=channel_id),
        )


# ---- per-target overview -----------------------------------------------------------------------


class TargetOverviewAPIView(TelemetryAPIView):
    get_contract = operation("TelemetryTargetOverview", TargetOverviewSerializer)

    def handle_get(self, request, target_type, resource_id, **kwargs):
        return self._execute(lambda: queries.target_overview(target_type=target_type, resource_id=resource_id))


# ---- measurements (§7.2) -----------------------------------------------------------------------


def _read_operation(name, payload, query) -> OperationContract:
    """A single-object read with query parameters: 400 for unknown parameters, 422 for invalid or too large."""
    return OperationContract(
        query=query,
        success=ResponseContract.success(name, payload),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
    )


class TargetLatestAPIView(TelemetryAPIView):
    """The newest reading of each channel about this room, station, bench or equipment item (≤ 200)."""

    get_contract = _read_operation("TelemetryTargetLatest", LatestReadingsSerializer, LatestQuerySerializer)

    def handle_get(self, request, target_type, resource_id, **kwargs):
        values, error = self.validate_query()
        if error is not None:
            return error
        assert values is not None
        return self._execute(
            lambda: readings.latest(
                target_type=target_type,
                resource_id=resource_id,
                metrics=values.get("metrics"),
                include_descendants=values.get("include_descendants", False),
            )
        )


class TargetHistoryAPIView(TelemetryAPIView):
    """Series per target and metric; raw ≤ 24 h, 1m ≤ 30 d, 1h ≤ 2 y, ≤ 50 series, else 422."""

    get_contract = _read_operation("TelemetryTargetHistory", HistorySerializer, HistoryQuerySerializer)

    def handle_get(self, request, target_type, resource_id, **kwargs):
        values, error = self.validate_query()
        if error is not None:
            return error
        assert values is not None
        return self._execute(
            lambda: readings.history(
                target_type=target_type,
                resource_id=resource_id,
                start=values.get("observed_at_after"),
                end=values.get("observed_at_before"),
                resolution=values.get("resolution"),
                metrics=values.get("metrics"),
                include_descendants=values.get("include_descendants", False),
            )
        )


class TargetEnergyAPIView(TelemetryAPIView):
    """Energy consumed by this room, station, bench or equipment item, per hour or day (metering, no cost)."""

    get_contract = _read_operation("TelemetryTargetEnergy", EnergySerializer, EnergyQuerySerializer)

    def handle_get(self, request, target_type, resource_id, **kwargs):
        values, error = self.validate_query()
        if error is not None:
            return error
        assert values is not None
        return self._execute(
            lambda: energy.consumption(
                target_type=target_type,
                resource_id=resource_id,
                start=values.get("observed_at_after"),
                end=values.get("observed_at_before"),
                interval=values["interval"],
                metric=values["metric"],
                include_descendants=values["include_descendants"],
            )
        )


# ---- thresholds and the room scene (§7.5) ------------------------------------------------------


def _threshold(threshold):
    return TelemetryThreshold.objects.select_related(
        "metric", "target__room", "target__station", "target__bench", "target__equipment"
    ).get(pk=threshold.pk)


class ThresholdListCreateAPIView(TelemetryAPIView):
    """Warning and critical bands: defaults per metric, and overrides per room, station, bench or item."""

    get_contract = operation(
        "TelemetryThresholdList", ThresholdSerializer, query=with_page_query(ThresholdListQuerySerializer), many=True
    )
    post_contract = operation(
        "TelemetryThresholdCreate", ThresholdSerializer, request=ThresholdCreateSerializer, created=True
    )

    def handle_get(self, request, **kwargs):
        filters, error = self.filters()
        if error is not None:
            return error
        queryset = TelemetryThreshold.objects.select_related(
            "metric", "target__room", "target__station", "target__bench", "target__equipment"
        ).order_by("metric_id", "target_id", "pk")
        if filters.get("metric_id"):
            queryset = queryset.filter(metric_id=filters["metric_id"])
        return self._execute(lambda: queryset)

    def handle_post(self, request, **kwargs):
        values, error = self.body()
        if error is not None:
            return error
        target = optional_target(values, "target")
        command = commands.CreateThresholdInput(metric=values.pop("metric_id"), target=target, **values)
        return self._execute(lambda: commands.create_threshold(command, actor=self.acting_user), project=_threshold)


class ThresholdDetailAPIView(TelemetryAPIView):
    patch_contract = operation("TelemetryThresholdUpdate", ThresholdSerializer, request=ThresholdUpdateSerializer)
    delete_contract = operation("TelemetryThresholdDelete", None, delete=True)

    def handle_patch(self, request, threshold_id, **kwargs):
        values, error = self.body(partial=True)
        if error is not None:
            return error
        command = commands.UpdateThresholdInput(threshold_id=threshold_id, changes=values)
        return self._execute(lambda: commands.update_threshold(command, actor=self.acting_user), project=_threshold)

    def handle_delete(self, request, threshold_id, **kwargs):
        return self._execute(lambda: commands.delete_threshold(threshold_id, actor=self.acting_user), delete=True)


class RoomSceneAPIView(TelemetryAPIView):
    """Current values and server-computed levels of a room and its stations for the 3D view (≤ 200 stations).
    Layout stays on `/api/labs/rooms/{id}/mapping`; merge by station id. Refetch on reconnect and whenever
    `thresholds_version` changes.

    Dashboard readers read it too (owner decision 2026-12-04), so every 3D view shows the same levels. Device
    configuration is operator data: for anyone without `lab_operations.manage`, `devices` is empty and
    `gateway` is null."""

    permission_classes = DASHBOARD_ACCESS
    get_contract = operation("TelemetryRoomScene", SceneSerializer)

    def handle_get(self, request, room_id, **kwargs):
        is_operator = has_permission(request.user, LabsPermission.LAB_OPERATIONS_MANAGE)
        return self._execute(lambda: room_scene(room_id=room_id, include_devices=is_operator))
