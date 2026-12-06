"""Live pushes to dashboards (proposal §7.4): newest readings, level changes and connectivity changes.

Publishing is best effort and never raises (the publisher logs Redis errors): clients refetch the latest and
scene endpoints on (re)connect, so a lost message is only a short delay. Messages go out only after the writes
they describe are committed (`transaction.on_commit`), coalesced to the newest reading per channel per batch.
Each message is sent to its own target and to the station and room it is placed in, so a room dashboard sees
everything inside the room.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from functools import partial

from django.core.cache import cache
from django.db import transaction

from core.labs.features.telemetry.contracts import Placement
from core.websocket.publish_service import publish_telemetry

LATEST = "telemetry.latest"
STATUS_CHANGED = "telemetry.status_changed"
CONNECTIVITY = "telemetry.connectivity"
_LEVEL_NUDGE_KEY = "telemetry:levels:nudged"
_LEVEL_NUDGE_SECONDS = 5


@dataclass(frozen=True, slots=True)
class PublishedReading:
    channel_id: int
    target_type: str
    target_id: int
    metric: str
    observed_at: datetime
    value: Decimal | None
    status: str
    placement: Placement


def audiences(target_type: str, target_id: int, placement: Placement | None) -> list[tuple[str, int]]:
    """The target's own channel, then its station's and room's (without repeats)."""
    channels = [(target_type, target_id)]
    if placement is not None:
        if placement.station_id is not None:
            channels.append(("station", placement.station_id))
        channels.append(("room", placement.room_id))
    unique: list[tuple[str, int]] = []
    for channel in channels:
        if channel not in unique:
            unique.append(channel)
    return unique


def _send_readings(readings: list[PublishedReading]) -> None:
    for reading in readings:
        data = {
            "target": {"type": reading.target_type, "id": reading.target_id},
            "channel_id": reading.channel_id,
            "metric": reading.metric,
            "observed_at": reading.observed_at.isoformat(),
            "value": None if reading.value is None else str(reading.value),
            "status": reading.status,
        }
        for target_type, target_id in audiences(reading.target_type, reading.target_id, reading.placement):
            publish_telemetry(target_type, target_id, LATEST, data)


def publish_readings(readings: Iterable[PublishedReading]) -> None:
    newest: dict[int, PublishedReading] = {}
    for reading in readings:
        current = newest.get(reading.channel_id)
        if current is None or reading.observed_at > current.observed_at:
            newest[reading.channel_id] = reading
    if newest:
        transaction.on_commit(partial(_send_readings, list(newest.values())))


def publish_level_change(*, target_type: str, target_id: int, placement: Placement | None, level: str, previous: str):
    data = {"target": {"type": target_type, "id": target_id}, "level": level, "previous_level": previous}
    for audience in audiences(target_type, target_id, placement):
        transaction.on_commit(partial(publish_telemetry, *audience, STATUS_CHANGED, data))


def publish_connectivity(*, room_id: int | None, device_id: int, device_uid: str, connectivity: str, previous: str):
    if room_id is None:
        return
    data = {"device": {"id": device_id, "uid": device_uid}, "connectivity": connectivity, "previous": previous}
    transaction.on_commit(partial(publish_telemetry, "room", room_id, CONNECTIVITY, data))


def nudge_level_evaluation() -> None:
    """Ask for a level evaluation soon after new readings, at most once per few seconds (cache-deduplicated)."""
    if cache.add(_LEVEL_NUDGE_KEY, 1, timeout=_LEVEL_NUDGE_SECONDS):
        from core.labs.features.telemetry.tasks import evaluate_levels_task

        transaction.on_commit(evaluate_levels_task.delay)


__all__ = [
    "CONNECTIVITY",
    "LATEST",
    "STATUS_CHANGED",
    "PublishedReading",
    "audiences",
    "nudge_level_evaluation",
    "publish_connectivity",
    "publish_level_change",
    "publish_readings",
]
