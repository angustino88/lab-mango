"""Current environment and power per room and station, from each channel's latest reading."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.utils import timezone

from core.labs.models.telemetry import TelemetryLatest, TelemetryReadingStatus, TelemetryTarget

from .metering import outermost
from .placement import resolve_placement

#: A reading older than this is not "current": dashboards show no data instead of a stale value.
FRESH_FOR = timedelta(minutes=15)
METRICS = ("temperature_c", "humidity_percent", "power_w")


@dataclass(frozen=True, slots=True)
class CurrentConditions:
    temperature_c: float | None
    humidity_percent: float | None
    power_w: float | None
    observed_at: datetime | None
    channel_count: int


@dataclass(frozen=True, slots=True)
class _Placed:
    """A latest row with its target's type and placement, for `metering.outermost`."""

    row: Any
    target_type: str
    room_id: int | None
    station_id: int | None


def _summarise(items: list[_Placed]) -> CurrentConditions:
    by_metric: dict[str, list[float]] = {metric: [] for metric in METRICS}
    meters = outermost(item for item in items if item.row["metric_id"] == "power_w")
    for item in [*(item for item in items if item.row["metric_id"] != "power_w"), *meters]:
        by_metric[item.row["metric_id"]].append(float(item.row["value"]))
    rows = [item.row for item in items]

    def mean(values):
        return round(sum(values) / len(values), 2) if values else None

    power = by_metric["power_w"]
    return CurrentConditions(
        temperature_c=mean(by_metric["temperature_c"]),
        humidity_percent=mean(by_metric["humidity_percent"]),
        power_w=round(sum(power), 1) if power else None,
        observed_at=max((row["observed_at"] for row in rows), default=None),
        channel_count=len(rows),
    )


def current_conditions(*, room_ids=(), station_ids=()) -> dict[str, dict[int, CurrentConditions]]:
    """Mean temperature and humidity and total power of fresh readings placed in each room and station.

    Power adds the outermost meters only (`metering.outermost`): a room feed or station PDU meter stands for
    everything inside it.

    Readings roll up through placement (equipment → bench → station → room), so a sensor on a bench counts for
    its station and room. Two to six queries whatever the number of rooms and stations.
    """
    rooms, stations = set(room_ids), set(station_ids)
    if not rooms and not stations:
        return {"rooms": {}, "stations": {}}
    rows = list(
        TelemetryLatest.objects.filter(
            metric_id__in=METRICS,
            status=TelemetryReadingStatus.OK,
            observed_at__gte=timezone.now() - FRESH_FOR,
        ).values("target_id", "target__target_type", "metric_id", "value", "observed_at")
    )
    placements = resolve_placement(target_ids={row["target_id"] for row in rows}) if rows else {}
    per_room: dict[int, list[_Placed]] = {}
    per_station: dict[int, list[_Placed]] = {}
    for row in rows:
        placement = placements.get(row["target_id"])
        if placement is None:
            continue
        item = _Placed(row, row["target__target_type"], placement.room_id, placement.station_id)
        if placement.room_id in rooms:
            per_room.setdefault(placement.room_id, []).append(item)
        if placement.station_id is not None and placement.station_id in stations:
            per_station.setdefault(placement.station_id, []).append(item)
    return {
        "rooms": {room_id: _summarise(items) for room_id, items in per_room.items()},
        "stations": {station_id: _summarise(items) for station_id, items in per_station.items()},
    }


def room_feed_power(*, room_ids) -> dict[int, float]:
    """Total fresh `power_w` of channels bound to each room itself: the room's incoming feed meters.

    Unlike `current_conditions`, readings of stations, benches and equipment inside the room are not added,
    so this is the facility's draw (IT load plus cooling, UPS losses and the rest) where the feed is metered.
    A room without such a channel is absent from the result. Two queries whatever the number of rooms.
    """
    targets = dict(TelemetryTarget.objects.filter(room_id__in=set(room_ids)).values_list("pk", "room_id"))
    if not targets:
        return {}
    totals: dict[int, float] = {}
    for target_id, value in TelemetryLatest.objects.filter(
        target_id__in=targets,
        metric_id="power_w",
        status=TelemetryReadingStatus.OK,
        observed_at__gte=timezone.now() - FRESH_FOR,
    ).values_list("target_id", "value"):
        if value is None:  # an ok reading always has a value; the column is nullable for other statuses
            continue
        room_id = targets[target_id]
        totals[room_id] = round(totals.get(room_id, 0.0) + float(value), 1)
    return totals
