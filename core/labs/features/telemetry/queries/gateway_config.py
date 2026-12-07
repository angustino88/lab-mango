"""The configuration a gateway downloads (docs/proposals/environment-telemetry.md §7.1, P1/P2).

What a gateway may read follows the same `within(placement, scope)` rule ingest applies (§6.5): sources whose
install location is inside the gateway's scope, and of those only enabled channels whose open binding
measures a target inside the scope. Targets never appear in the result (P2): the gateway reports channel ids
and the server attributes them. Read-only; a fixed number of queries for any number of sources.
"""

from collections import defaultdict
from typing import Any

from django.db.models import Q
from django.utils import timezone

from core.labs.features.telemetry.contracts import Placement
from core.labs.features.telemetry.exceptions import GatewayHasNoScope, GatewayNotRegistered
from core.labs.models.telemetry import (
    ChannelTargetBinding,
    GatewayScopeBinding,
    ModbusChannelSettings,
    TelemetryDevice,
    TelemetryDeviceKind,
    TelemetryDeviceRole,
    TelemetryDeviceState,
    TelemetryTarget,
    TelemetryTargetType,
)

from .placement import resolve_placement

# Collector cadence (proposal D4: 10 s each). Not yet configurable per gateway.
POLL_INTERVAL_S = 10
PUSH_INTERVAL_S = 10


def gateway_device_uid(equipment_id: int) -> str:
    """Gateways are keyed by their equipment, which agent authentication already resolves."""
    return f"equipment-{equipment_id}"


def require_gateway_scope(*, gateway_equipment_id: int) -> tuple[TelemetryDevice, GatewayScopeBinding]:
    """The claimed gateway of an authenticated agent's computer and its current scope, or a stable error."""
    gateway = TelemetryDevice.objects.filter(
        device_uid=gateway_device_uid(gateway_equipment_id),
        role=TelemetryDeviceRole.GATEWAY,
        state=TelemetryDeviceState.CLAIMED,
    ).first()
    if gateway is None:
        raise GatewayNotRegistered()
    now = timezone.now()
    scope = (
        GatewayScopeBinding.objects.select_related("target__room", "target__station", "target__equipment")
        .filter(gateway=gateway, valid_from__lte=now)
        .filter(Q(valid_to__isnull=True) | Q(valid_to__gt=now))
        .first()
    )
    if scope is None:
        raise GatewayHasNoScope()
    return gateway, scope


def within_scope(scope_target: TelemetryTarget, target_id: int, placement: Placement | None) -> bool:
    """§6.5: room scope → same room; station scope → same station; equipment scope → that target."""
    if placement is None:
        return False
    if scope_target.target_type == TelemetryTargetType.ROOM:
        return placement.room_id == scope_target.room_id
    if scope_target.target_type == TelemetryTargetType.STATION:
        return placement.station_id == scope_target.station_id
    return target_id == scope_target.pk


def _modbus_settings(device: TelemetryDevice) -> dict[str, Any]:
    settings = device.modbus_settings
    values: dict[str, Any] = {
        "network_host": settings.network_host,
        "port": settings.port,
        "framing": settings.framing,
        "request_timeout_ms": settings.request_timeout_ms,
        "serialize_requests": settings.serialize_requests,
    }
    if settings.serial_interface:
        values.update(
            serial_interface=settings.serial_interface,
            baud_rate=settings.baud_rate,
            parity=settings.parity,
            data_bits=settings.data_bits,
            stop_bits=settings.stop_bits,
        )
    return values


def _scope_reference(target: TelemetryTarget) -> dict[str, Any]:
    resource = getattr(target, target.target_type, None)
    name = (getattr(resource, "name", "") or str(resource)) if resource is not None else ""
    return {"id": target.resource_id, "name": name, "type": target.target_type}


def gateway_config(*, gateway_equipment_id: int) -> dict[str, Any]:
    """Sources, channels and profiles the gateway of `gateway_equipment_id` polls, as one document."""
    gateway, scope = require_gateway_scope(gateway_equipment_id=gateway_equipment_id)

    sources = list(
        TelemetryDevice.objects.select_related("modbus_settings")
        .filter(
            role=TelemetryDeviceRole.SOURCE,
            state=TelemetryDeviceState.CLAIMED,
            installed_at__isnull=False,
            kind=TelemetryDeviceKind.MODBUS_TCP,
            modbus_settings__isnull=False,
        )
        .order_by("pk")
    )
    install_placements = resolve_placement(target_ids={source.installed_at_id for source in sources})
    sources = [
        source
        for source in sources
        if within_scope(scope.target, source.installed_at_id, install_placements.get(source.installed_at_id))
    ]

    channel_rows = list(
        ModbusChannelSettings.objects.select_related("profile", "channel")
        .filter(source__in=sources, channel__is_enabled=True)
        .order_by("channel_id")
    )
    bound_target = dict(
        ChannelTargetBinding.objects.filter(
            channel_id__in=[row.channel_id for row in channel_rows], valid_to__isnull=True
        ).values_list("channel_id", "target_id")
    )
    measured_placements = resolve_placement(target_ids=set(bound_target.values()))

    channels_by_source: dict[int, list[dict[str, Any]]] = defaultdict(list)
    profiles: dict[str, dict[str, Any]] = {}
    for row in channel_rows:
        target_id = bound_target.get(row.channel_id)
        if target_id is None or not within_scope(scope.target, target_id, measured_placements.get(target_id)):
            continue  # not measuring anything this gateway may report
        profile_key = f"{row.profile.key}@{row.profile.version}"
        profiles.setdefault(profile_key, {"protocol": row.profile.protocol, "read_map": row.profile.read_map})
        channels_by_source[row.source_id].append(
            {
                "channel_id": row.channel_id,
                "metric": row.metric_id,
                "address": {"unit_id": row.unit_id},
                "profile": profile_key,
            }
        )

    return {
        "config_version": gateway.config_version,
        "scope": _scope_reference(scope.target),
        "poll_interval_s": POLL_INTERVAL_S,
        "push_interval_s": PUSH_INTERVAL_S,
        "sources": [
            {
                "device_uid": source.device_uid,
                "kind": source.kind,
                "settings": _modbus_settings(source),
                "channels": channels_by_source.get(source.pk, []),
            }
            for source in sources
        ],
        "profiles": profiles,
    }


__all__ = ["gateway_config", "gateway_device_uid", "require_gateway_scope", "within_scope"]
