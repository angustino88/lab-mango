"""Connectivity sweep: store each device's connectivity, publish and alert on changes (proposal §6.9, §7.4).

The live value is always derived on read (`queries/health.py`); this job only records the last published value
(`TelemetryDevice.connectivity`) so changes are announced once. Alerts: a gateway, or a claimed source behind an
online gateway, that becomes `offline`. Race guard: each change is a conditional UPDATE from the old value, so
two concurrent sweeps announce a change once.
"""

from dataclasses import dataclass
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from core.labs.models.telemetry import TelemetryConnectivity, TelemetryDevice, TelemetryDeviceRole

from ..queries.devices import list_devices
from ..queries.health import connectivity
from .alerts import notify_operators
from .live import publish_connectivity


@dataclass(frozen=True, slots=True)
class ConnectivityChange:
    device_id: int
    previous: str
    connectivity: str


def _room_of(device) -> int | None:
    room_id = getattr(device, "installed_room_id", None)
    if room_id is not None:
        return room_id
    scopes = getattr(device, "open_scopes", None) or []
    return scopes[0].target.room_id if scopes and scopes[0].target.room_id else None


@transaction.atomic
def sweep_connectivity(*, now: datetime | None = None) -> list[ConnectivityChange]:
    now = now or timezone.now()
    changes = []
    for device in list_devices():
        current = connectivity(device, now=now)
        previous = device.connectivity
        if current == previous:
            continue
        updated = TelemetryDevice.objects.filter(pk=device.pk, connectivity=previous).update(
            connectivity=current, connectivity_changed_at=now
        )
        if not updated:
            continue
        changes.append(ConnectivityChange(device_id=device.pk, previous=previous, connectivity=current))
        room_id = _room_of(device)
        publish_connectivity(
            room_id=room_id,
            device_id=device.pk,
            device_uid=device.device_uid,
            connectivity=current,
            previous=previous,
        )
        if current == TelemetryConnectivity.OFFLINE and previous in (
            TelemetryConnectivity.ONLINE,
            TelemetryConnectivity.STALE,
        ):
            what = "Gateway" if device.role == TelemetryDeviceRole.GATEWAY else "Sensor"
            label = device.model or (device.equipment.name if device.equipment else "") or device.device_uid
            last_seen = (
                f"{timezone.localtime(device.last_seen_at):%a %d %b %Y, %H:%M}" if device.last_seen_at else "Never"
            )
            notify_operators(
                message=f"{what} offline: {label}",
                details=f"Nothing received since {timezone.localtime(device.last_seen_at):%Y-%m-%d %H:%M}."
                if device.last_seen_at
                else "Nothing received yet.",
                action_path="/telemetry/devices",
                teams={
                    "event_type": "telemetry.device_offline",
                    "title": f"{what} offline: {label}",
                    "summary": "The device stopped sending telemetry.",
                    "tone": "danger",
                    "facts": [
                        ("Device", label),
                        ("Role", what),
                        ("Last data", last_seen),
                        ("Previous state", previous),
                    ],
                    "action": ("Open telemetry devices", "/telemetry/devices"),
                    "data": {
                        "device": label,
                        "role": device.role,
                        "previous": previous,
                        "last_seen_at": device.last_seen_at.isoformat() if device.last_seen_at else None,
                    },
                    "event_key": f"{device.pk}:{now.isoformat()}",
                },
            )
    return changes


__all__ = ["ConnectivityChange", "sweep_connectivity"]
