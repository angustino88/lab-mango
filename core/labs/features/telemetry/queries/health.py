"""Connectivity of gateways and sources, derived from when each was last heard from (proposal §6.9).

Connectivity is its own state machine: it is not the device's registration state (`discovered` / `claimed` /
`retired`), not the linked equipment's lifecycle status and not computing live activity (AGENTS.md rule 2).
It is computed on read from `last_seen_at`, so no background job has to run for it to be right.

- `online`: heard from within `stale_after` = 3 × poll interval + push interval of the gateway (at least
  `STALE_AFTER`).
- `stale`: silent for longer than that, but not yet `OFFLINE_AFTER`.
- `offline`: silent for `OFFLINE_AFTER` or more, or retired.
- `unknown`: never heard from; or a source whose gateway is not online (a source behind a silent gateway
  cannot be judged, as missing telemetry is unknown).

Gateways poll every 10 s by default and push every 10 s (§7.1), so a reading can be ~20 s old when it lands;
the floor `STALE_AFTER` keeps short intervals from flapping.
"""

from datetime import datetime, timedelta

from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from core.labs.models.telemetry import TelemetryDeviceRole, TelemetryDeviceState

STALE_AFTER = timedelta(seconds=60)
OFFLINE_AFTER = timedelta(minutes=10)

ONLINE, STALE, OFFLINE, UNKNOWN = "online", "stale", "offline", "unknown"
CONNECTIVITY_CHOICES = (
    (ONLINE, _("Online")),
    (STALE, _("Stale")),
    (OFFLINE, _("Offline")),
    (UNKNOWN, _("Unknown")),
)


def stale_after(poll_interval_s: int | None, push_interval_s: int | None) -> timedelta:
    expected = timedelta(seconds=3 * (poll_interval_s or 10) + (push_interval_s or 10))
    return max(STALE_AFTER, expected)


def _by_age(last_seen_at: datetime | None, now: datetime, limit: timedelta = STALE_AFTER) -> str:
    if last_seen_at is None:
        return UNKNOWN
    age = now - last_seen_at
    if age <= limit:
        return ONLINE
    if age < OFFLINE_AFTER:
        return STALE
    return OFFLINE


def connectivity(device, *, now: datetime | None = None) -> str:
    """Connectivity of a device from `list_devices` (sources read `gateway_last_seen_at` from it)."""
    now = now or timezone.now()
    if device.state == TelemetryDeviceState.RETIRED:
        return OFFLINE
    if device.role == TelemetryDeviceRole.GATEWAY:
        return _by_age(device.last_seen_at, now, stale_after(device.poll_interval_s, device.push_interval_s))
    limit = stale_after(
        getattr(device, "gateway_poll_interval_s", None), getattr(device, "gateway_push_interval_s", None)
    )
    own = _by_age(device.last_seen_at, now, limit)
    if own == ONLINE:
        return own
    if _by_age(getattr(device, "gateway_last_seen_at", None), now, limit) != ONLINE:
        return UNKNOWN
    return own


def reading_gateway_filter(*, room_ref, station_ref) -> Q:
    """Open gateway scopes that cover a source installed in `room_ref` / `station_ref` (outer references)."""
    return Q(valid_to__isnull=True) & (Q(target__room_id=room_ref) | Q(target__station_id=station_ref))


__all__ = [
    "CONNECTIVITY_CHOICES",
    "OFFLINE",
    "OFFLINE_AFTER",
    "ONLINE",
    "STALE",
    "STALE_AFTER",
    "UNKNOWN",
    "connectivity",
    "reading_gateway_filter",
    "stale_after",
]
