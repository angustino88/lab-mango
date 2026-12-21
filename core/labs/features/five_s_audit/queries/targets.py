"""Rooms, stations and benches as 5S audit targets (decision D1).

Reads ``labs.Room``, ``labs.Station`` and ``labs.Bench`` (owned by the locations and benches features) through the
ORM: a documented same-app read edge, since neither feature exports a target lookup yet.
"""

from __future__ import annotations

import uuid
from typing import Any

from core.labs.features.five_s_audit.exceptions import FiveSTargetNotFoundError
from core.labs.models.auditing.five_s import FiveSTargetKind
from core.labs.models.resource.bench.bench import Bench
from core.labs.models.resource.location.room import Room
from core.labs.models.resource.location.station import Station

TARGET_MODELS: dict[str, Any] = {
    FiveSTargetKind.ROOM: Room,
    FiveSTargetKind.STATION: Station,
    FiveSTargetKind.BENCH: Bench,
}


def get_target(kind: str, target_id: int) -> Any:
    """The active room, station or bench, or ``FiveSTargetNotFoundError``."""
    model = TARGET_MODELS.get(kind)
    if model is None:
        raise FiveSTargetNotFoundError()
    target = model.objects.filter(pk=target_id).first()  # default manager hides soft-deleted resources
    if target is None:
        raise FiveSTargetNotFoundError()
    return target


def get_target_by_uid(target_uid: uuid.UUID) -> tuple[str, Any]:
    """Resolve a scanned QR code (a resource uid) to ``(kind, target)``."""
    for kind, model in TARGET_MODELS.items():
        target = model.objects.filter(uid=target_uid).first()
        if target is not None:
            return kind, target
    raise FiveSTargetNotFoundError()


def target_location(kind: str, target: Any) -> str:
    """Where the target is: the room of a station, the station and room of a bench; blank for a room."""
    if kind == FiveSTargetKind.STATION:
        room = getattr(target, "room", None)
        return str(room) if room is not None else ""
    if kind == FiveSTargetKind.BENCH:
        station = getattr(target, "setup_location", None)
        if station is None:
            return ""
        room = getattr(station, "room", None)
        return f"{station} · {room}" if room is not None else str(station)
    return ""


__all__ = ["TARGET_MODELS", "get_target", "get_target_by_uid", "target_location"]
