"""Record devices a gateway found on its network (docs/proposals/environment-telemetry.md §7.1 Discovery).

A report never claims, moves or reassigns anything: unknown UIDs become `discovered` sources for staff to
claim; a UID already known (claimed elsewhere, retired, discovered by another gateway) only gets its
"last seen" facts refreshed. Gateway UIDs are never touched.

Race guard: the reporting gateway row is locked; `UNIQUE device_uid` with `INSERT … ON CONFLICT DO NOTHING`, then
one bulk `UPDATE` of the seen-facts of known source rows, so concurrent reports of one device converge on one row. Idempotency: repeating a
report changes only `last_seen_at`.
"""

from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from core.labs.models.telemetry import (
    SOURCE_KINDS,
    TelemetryDevice,
    TelemetryDeviceRole,
    TelemetryDeviceState,
)

from ..exceptions import GatewayNotRegistered
from ..queries.gateway_config import gateway_device_uid
from .sources import normalize_device_uid
from .targets import raise_invalid

MAX_DEVICES = 200


@dataclass(frozen=True, slots=True)
class DiscoveredDevice:
    kind: str
    device_uid: str
    address: str = ""  # informational, e.g. "192.168.50.21:502"
    manufacturer: str = ""
    model: str = ""


@dataclass(frozen=True, slots=True)
class DiscoveryOutcome:
    device_uid: str
    state: str  # the device's registration state after the report
    is_new: bool


@transaction.atomic
def record_discoveries(*, gateway_equipment_id: int, devices: list[DiscoveredDevice]) -> list[DiscoveryOutcome]:
    """Upsert the reported devices as discovered sources; existing rows only get their seen-facts refreshed."""
    if len(devices) > MAX_DEVICES:
        raise_invalid({"devices": f"Report at most {MAX_DEVICES} devices at once."})
    gateway = (
        TelemetryDevice.objects.select_for_update()
        .filter(device_uid=gateway_device_uid(gateway_equipment_id), role=TelemetryDeviceRole.GATEWAY)
        .exclude(state=TelemetryDeviceState.RETIRED)
        .first()
    )
    if gateway is None:
        raise GatewayNotRegistered()

    errors: dict[str, str] = {}
    reported: dict[str, DiscoveredDevice] = {}
    for index, device in enumerate(devices):
        uid = normalize_device_uid(device.device_uid)
        if device.kind not in SOURCE_KINDS:
            errors[f"devices[{index}].kind"] = f"Select one of: {', '.join(SOURCE_KINDS)}."
        if not uid or len(uid) > 64:
            errors[f"devices[{index}].device_uid"] = "Enter the device MAC address or serial (1-64 characters)."
        reported[uid] = device  # a UID listed twice counts once; the last entry wins
    if errors:
        raise_invalid(errors)

    now = timezone.now()
    existing_uids = set(TelemetryDevice.objects.filter(device_uid__in=reported).values_list("device_uid", flat=True))
    TelemetryDevice.objects.bulk_create(
        [
            TelemetryDevice(
                role=TelemetryDeviceRole.SOURCE,
                kind=device.kind,
                device_uid=uid,
                state=TelemetryDeviceState.DISCOVERED,
                manufacturer=device.manufacturer.strip()[:120],
                model=device.model.strip()[:120],
                reported_by=gateway,
                last_seen_address=device.address.strip()[:255],
                first_seen_at=now,
                last_seen_at=now,
            )
            for uid, device in reported.items()
            if uid not in existing_uids
        ],
        ignore_conflicts=True,
    )
    # Seen-facts only; state, kind, install location and asset link stay as staff set them.
    known_sources = list(TelemetryDevice.objects.filter(device_uid__in=existing_uids, role=TelemetryDeviceRole.SOURCE))
    for source in known_sources:
        source.reported_by = gateway
        source.last_seen_address = reported[source.device_uid].address.strip()[:255]
        source.last_seen_at = now
        source.modified = now
    TelemetryDevice.objects.bulk_update(
        known_sources, ["reported_by", "last_seen_address", "last_seen_at", "modified"]
    )
    states = dict(TelemetryDevice.objects.filter(device_uid__in=reported).values_list("device_uid", "state"))
    return [
        DiscoveryOutcome(
            device_uid=uid, state=states.get(uid, TelemetryDeviceState.DISCOVERED), is_new=uid not in existing_uids
        )
        for uid in reported
    ]


__all__ = ["MAX_DEVICES", "DiscoveredDevice", "DiscoveryOutcome", "record_discoveries"]
