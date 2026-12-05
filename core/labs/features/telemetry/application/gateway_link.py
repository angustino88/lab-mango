"""What a gateway pulls and reports besides readings: its configuration and discovered devices (proposal §7.1).

Configuration (`gateway_config`) is a pure read: the sources installed inside the gateway's scope, their enabled
channels bound to targets inside the scope (the same rule ingest enforces), and the approved device profiles
those channels use. It is versioned by `TelemetryDevice.config_version`, which every configuration change that
affects a gateway increments (`targets.bump_gateways`, scope binding, interval change), so the HTTP layer can
answer `If-None-Match` with 304.

Discovery (`record_discoveries`) is an idempotent upsert keyed by the unique `device_uid`: an unknown UID becomes a
`discovered` source; a discovered one refreshes its address and reporter; a claimed or retired one is only
reported back as `known` and never changed or reassigned. Race guard: concurrent first reports of one UID meet
the unique constraint and fall back to the existing row.

Scans (§7.3): a source with `scan_requested_at` is listed in the configuration's `scans`; the gateway answers
through discovery with `probe`, which is stored on the source and clears the request. On a claimed source only
the probe is written, and only from the gateway that reaches it.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from core.labs.features.telemetry.exceptions import GatewayHasNoScope, GatewayNotRegistered
from core.labs.models.telemetry import (
    SOURCE_KINDS,
    GatewayScopeBinding,
    TelemetryChannel,
    TelemetryDevice,
    TelemetryDeviceRole,
    TelemetryDeviceState,
    TelemetryTargetType,
)

from ..queries.devices import channel_queryset, list_devices
from ..queries.placement import resolve_placement
from .gateways import gateway_uid
from .sources import gateway_reaching, normalize_device_uid

MAX_DISCOVERIES = 200
MAX_PROBE_BYTES = 8192


def authenticated_gateway(equipment_id: int) -> TelemetryDevice:
    """The claimed gateway of the agent's computer, or `GatewayNotRegistered` (403)."""
    gateway = TelemetryDevice.objects.filter(
        device_uid=gateway_uid(equipment_id),
        role=TelemetryDeviceRole.GATEWAY,
        state=TelemetryDeviceState.CLAIMED,
    ).first()
    if gateway is None:
        raise GatewayNotRegistered()
    return gateway


def current_scope(gateway: TelemetryDevice, now: datetime | None = None) -> GatewayScopeBinding:
    now = now or timezone.now()
    scope = (
        GatewayScopeBinding.objects.select_related("target")
        .filter(gateway=gateway, valid_from__lte=now)
        .filter(Q(valid_to__isnull=True) | Q(valid_to__gt=now))
        .first()
    )
    if scope is None:
        raise GatewayHasNoScope()
    return scope


def placement_within_scope(scope: GatewayScopeBinding, target_id: int, placement) -> bool:
    scope_target = scope.target
    if scope_target.target_type == TelemetryTargetType.ROOM:
        return placement.room_id == scope_target.room_id
    if scope_target.target_type == TelemetryTargetType.STATION:
        return placement.station_id == scope_target.station_id
    return target_id == scope_target.pk


def config_version(equipment_id: int) -> int:
    """The version a gateway's configuration is at; cheap, for conditional requests."""
    return authenticated_gateway(equipment_id).config_version


def _modbus_settings(device: TelemetryDevice) -> dict[str, Any]:
    settings = getattr(device, "modbus_settings", None)
    if settings is None:
        return {}
    return {
        "host": settings.network_host,
        "port": settings.port,
        "framing": settings.framing,
        "serial_interface": settings.serial_interface or None,
        "baud_rate": settings.baud_rate,
        "parity": settings.parity or None,
        "data_bits": settings.data_bits,
        "stop_bits": settings.stop_bits,
        "request_timeout_ms": settings.request_timeout_ms,
        "has_shared_bus": settings.serialize_requests,
    }


def _resource_name(target) -> str:
    resource = getattr(target, target.target_type, None)
    return (getattr(resource, "name", "") or getattr(resource, "sku", "") or str(resource)) if resource else ""


def gateway_config(equipment_id: int) -> dict[str, Any]:
    """The configuration document of the agent's gateway (proposal §7.1, Part B §13.4)."""
    gateway = authenticated_gateway(equipment_id)
    scope = current_scope(gateway)
    scope_target = scope.target
    claimed = list_devices(role=TelemetryDeviceRole.SOURCE, state=TelemetryDeviceState.CLAIMED)
    # `installed_room_id` / `installed_station_id` are annotations of `list_devices`.
    if scope_target.target_type == TelemetryTargetType.ROOM:
        claimed = claimed.filter(installed_room_id=scope_target.room_id)  # type: ignore[misc]
    elif scope_target.target_type == TelemetryTargetType.STATION:
        claimed = claimed.filter(installed_station_id=scope_target.station_id)  # type: ignore[misc]
    else:
        claimed = claimed.filter(installed_at=scope_target)
    sources: list[TelemetryDevice] = list(claimed)
    channels: list[TelemetryChannel] = list(
        channel_queryset().filter(source__in=[source.pk for source in sources], is_enabled=True)
    )
    # `open_bindings` is the prefetch (to_attr) of `channel_queryset`.
    bound: dict[int, int] = {
        channel.pk: channel.open_bindings[0].target_id  # type: ignore[attr-defined]
        for channel in channels
        if channel.open_bindings  # type: ignore[attr-defined]
    }
    placements = resolve_placement(target_ids=set(bound.values()))
    by_source: dict[int, list[dict]] = {}
    profiles: dict[str, dict] = {}
    for channel in channels:
        target_id = bound.get(channel.pk)
        if target_id is None:
            continue
        placement = placements.get(target_id)
        if placement is None or not placement_within_scope(scope, target_id, placement):
            continue
        settings = getattr(channel, "modbus_settings", None)
        profile = settings.profile if settings is not None else None
        entry: dict[str, Any] = {"channel_id": channel.pk, "metric": channel.metric_id}
        if settings is not None:
            entry["address"] = {"unit_id": settings.unit_id}
        if profile is not None:
            entry["profile"] = profile.reference
            profiles[profile.reference] = {"protocol": profile.protocol, "read_map": profile.read_map}
        by_source.setdefault(channel.source_id, []).append(entry)
    return {
        "config_version": gateway.config_version,
        "scope": {
            "id": scope_target.resource_id,
            "name": _resource_name(scope_target),
            "type": scope_target.target_type,
        },
        "poll_interval_s": gateway.poll_interval_s,
        "push_interval_s": gateway.push_interval_s,
        "sources": [
            {
                "device_uid": source.device_uid,
                "kind": source.kind,
                "settings": _modbus_settings(source),
                "channels": by_source.get(source.pk, []),
            }
            for source in sources
        ],
        "profiles": profiles,
        "scans": _pending_scans(gateway, sources),
    }


def _pending_scans(gateway: TelemetryDevice, sources: list[TelemetryDevice]) -> list[dict[str, Any]]:
    """Sources staff asked this gateway to probe: claimed ones in its scope and discovered ones it reported."""
    claimed = [source for source in sources if source.scan_requested_at is not None]
    discovered = TelemetryDevice.objects.filter(
        reported_by=gateway, state=TelemetryDeviceState.DISCOVERED, scan_requested_at__isnull=False
    ).order_by("pk")
    scans = []
    for source in [*claimed, *discovered]:
        settings = getattr(source, "modbus_settings", None)
        address = settings.network_host if settings is not None and settings.network_host else source.last_seen_address
        scans.append({"device_uid": source.device_uid, "kind": source.kind, "address": address})
    return scans


@dataclass(frozen=True, slots=True)
class DiscoveredDevice:
    kind: str
    device_uid: str
    address: str = ""
    manufacturer: str = ""
    model: str = ""
    probe: dict[str, Any] | None = None


@dataclass(slots=True)
class DiscoveryResult:
    device_uid: str
    status: str  # discovered | refreshed | known | rejected
    errors: list[dict] = field(default_factory=list)


def record_discoveries(*, gateway_equipment_id: int, devices: list[DiscoveredDevice]) -> list[DiscoveryResult]:
    """Upsert devices a gateway found on its network as `discovered` sources (claimed ones are never changed)."""
    if len(devices) > MAX_DISCOVERIES:
        raise ValueError(f"At most {MAX_DISCOVERIES} devices per report.")
    gateway = authenticated_gateway(gateway_equipment_id)
    current_scope(gateway)
    now = timezone.now()
    results: list[DiscoveryResult] = []
    for device in devices:
        uid = normalize_device_uid(device.device_uid)
        if device.kind not in SOURCE_KINDS or not uid:
            results.append(DiscoveryResult(uid or device.device_uid, "rejected", [{"code": "unsupported_kind"}]))
            continue
        if device.probe is not None and len(json.dumps(device.probe)) > MAX_PROBE_BYTES:
            results.append(DiscoveryResult(uid, "rejected", [{"code": "probe_too_large"}]))
            continue
        results.append(_upsert(gateway=gateway, uid=uid, device=device, now=now))
    TelemetryDevice.objects.filter(pk=gateway.pk).update(last_seen_at=now)
    return results


def _upsert(*, gateway: TelemetryDevice, uid: str, device: DiscoveredDevice, now: datetime) -> DiscoveryResult:
    with transaction.atomic():
        existing = TelemetryDevice.objects.select_for_update().filter(device_uid=uid).first()
        if existing is None:
            try:
                with transaction.atomic():
                    TelemetryDevice.objects.create(
                        role=TelemetryDeviceRole.SOURCE,
                        kind=device.kind,
                        device_uid=uid,
                        state=TelemetryDeviceState.DISCOVERED,
                        manufacturer=device.manufacturer[:120],
                        model=device.model[:120],
                        reported_by=gateway,
                        last_seen_address=device.address[:255],
                        first_seen_at=now,
                        last_probe=device.probe or {},
                        last_probe_at=now if device.probe is not None else None,
                    )
                return DiscoveryResult(uid, "discovered")
            except IntegrityError:
                existing = TelemetryDevice.objects.select_for_update().get(device_uid=uid)
        if existing.state != TelemetryDeviceState.DISCOVERED or existing.role != TelemetryDeviceRole.SOURCE:
            # A claimed source is never changed by discovery, except for the probe staff asked this gateway for.
            is_requested = (
                device.probe is not None
                and existing.state == TelemetryDeviceState.CLAIMED
                and existing.scan_requested_at is not None
                and getattr(gateway_reaching(existing), "pk", None) == gateway.pk
            )
            if is_requested and device.probe is not None:
                _store_probe(existing, device.probe, now)
                existing.save(update_fields=["last_probe", "last_probe_at", "scan_requested_at", "modified"])
            return DiscoveryResult(uid, "known")
        existing.reported_by = gateway
        existing.last_seen_address = device.address[:255]
        existing.manufacturer = existing.manufacturer or device.manufacturer[:120]
        existing.model = existing.model or device.model[:120]
        fields = ["reported_by", "last_seen_address", "manufacturer", "model", "modified"]
        if device.probe is not None:
            _store_probe(existing, device.probe, now)
            fields += ["last_probe", "last_probe_at", "scan_requested_at"]
        existing.save(update_fields=fields)
        return DiscoveryResult(uid, "refreshed")


def _store_probe(device: TelemetryDevice, probe: dict[str, Any], now: datetime) -> None:
    device.last_probe = probe
    device.last_probe_at = now
    device.scan_requested_at = None


__all__ = [
    "DiscoveredDevice",
    "DiscoveryResult",
    "authenticated_gateway",
    "config_version",
    "current_scope",
    "gateway_config",
    "placement_within_scope",
    "record_discoveries",
]
