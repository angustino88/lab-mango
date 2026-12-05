"""Which meters count when the readings of a summed metric (power, energy) are added up over an area.

A meter on a room's own feed already measures everything inside the room, and a meter on a station (its PDU)
everything placed in the station, so adding the meters inside them as well would count the same energy twice.
The rule, applied per metric over the readings being added: the outermost meter wins.

- A reading of the room itself is always kept, and supersedes every other reading placed in that room.
- Otherwise a reading of a station itself is kept, and supersedes the readings placed in that station.
- Everything else (benches, equipment) is kept.

Placement records only the room and station of a target, so a bench meter and the equipment meters on that bench
are both kept; meter one level or the other there.
"""

from collections.abc import Iterable
from typing import Protocol, TypeVar

from core.labs.models.telemetry import TelemetryTargetType


class Placed(Protocol):
    @property
    def target_type(self) -> str: ...

    @property
    def room_id(self) -> int | None: ...

    @property
    def station_id(self) -> int | None: ...


P = TypeVar("P", bound=Placed)


def outermost(items: Iterable[P]) -> list[P]:
    """The readings to add up, in their original order (see the module docstring)."""
    items = list(items)
    metered_rooms = {item.room_id for item in items if item.target_type == TelemetryTargetType.ROOM}
    metered_stations = {item.station_id for item in items if item.target_type == TelemetryTargetType.STATION}
    kept = []
    for item in items:
        if item.target_type == TelemetryTargetType.ROOM:
            kept.append(item)
        elif item.room_id in metered_rooms:
            continue
        elif item.target_type == TelemetryTargetType.STATION or item.station_id not in metered_stations:
            kept.append(item)
    return kept


__all__ = ["outermost"]
