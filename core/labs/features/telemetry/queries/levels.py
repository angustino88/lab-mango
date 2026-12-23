"""Server-side levels (ok / warning / critical / unknown) from current values and thresholds (proposal §7.5).

Every client reads the same levels, so warning colours never depend on browser constants. Values roll up
through placement like `current_conditions`: a station's value combines the fresh readings of everything placed
in it (its own channels, its benches', its equipment's), with the metric's `combine` (power summed, the rest
averaged). Only readings within the gateway's expected interval count for a level; when a target has none, its
level is `unknown`, never `ok` by default.

Threshold lookup, most specific first: the target's own row, its station's, its room's, then the default
(target empty). Bounds relative to `power_capacity` are percentages of the room's or station's
`power_capacity_w`; without a capacity they cannot apply and the metric is judged by its absolute bounds only
(none: `ok`).
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from zlib import crc32

from django.db.models import Count, Max
from django.utils import timezone

from core.labs.models.telemetry import (
    MetricCombination,
    MetricDefinition,
    TelemetryLatest,
    TelemetryLevel,
    TelemetryReadingStatus,
    TelemetryTarget,
    TelemetryTargetLevel,
    TelemetryThreshold,
    ThresholdRelativeTo,
)

from .health import stale_after
from .latest import FRESH_FOR
from .metering import outermost
from .placement import resolve_placement

_RANK: dict[str, int] = {
    TelemetryLevel.UNKNOWN: 0,
    TelemetryLevel.OK: 1,
    TelemetryLevel.WARNING: 2,
    TelemetryLevel.CRITICAL: 3,
}


def room_levels(*, room_ids: Iterable[int]) -> dict[int, str]:
    """The worst stored level of each room and everything located in it, as of the last sweep. At most 7 queries.

    A room's own stored level judges its averages, so one hot rack in a cool room does not show there; this one
    does show it. A room where nothing was heard for `FRESH_FOR` is absent, so levels left behind by a sweep that
    stopped never look like a healthy room. What `resolve_placement` cannot locate does not count.

    Reads every known level: the site map asks for all rooms at once.
    """
    wanted = set(room_ids)
    if not wanted:
        return {}
    stored = dict(TelemetryTargetLevel.objects.exclude(level=TelemetryLevel.UNKNOWN).values_list("target_id", "level"))
    if not stored:
        return {}
    heard = set(
        TelemetryLatest.objects.filter(
            target_id__in=stored, status=TelemetryReadingStatus.OK, observed_at__gte=timezone.now() - FRESH_FOR
        ).values_list("target_id", flat=True)
    )
    per_room: dict[int, list[str]] = defaultdict(list)
    alive: set[int] = set()
    for target_id, placement in resolve_placement(target_ids=stored.keys()).items():
        if placement.room_id in wanted:
            per_room[placement.room_id].append(stored[target_id])
            if target_id in heard:
                alive.add(placement.room_id)
    return {room_id: worst(levels) for room_id, levels in per_room.items() if room_id in alive}


def worst(levels: Iterable[str]) -> str:
    """The most severe level; `unknown` only when nothing is known."""
    known = [level for level in levels if level != TelemetryLevel.UNKNOWN]
    if not known:
        return TelemetryLevel.UNKNOWN
    return max(known, key=lambda level: _RANK[level])


@dataclass(slots=True)
class MetricState:
    value: Decimal | None
    observed_at: datetime | None
    is_stale: bool
    level: str
    capacity: Decimal | None
    channels: int


@dataclass(slots=True)
class FreshReading:
    target_id: int
    target_type: str
    metric_id: str
    value: Decimal
    observed_at: datetime
    is_stale: bool
    room_id: int
    station_id: int | None


@dataclass(slots=True)
class Thresholds:
    """All threshold rows, indexed for the most-specific-first lookup."""

    default: dict[str, TelemetryThreshold] = field(default_factory=dict)
    by_target: dict[tuple[int, str], TelemetryThreshold] = field(default_factory=dict)
    room_target: dict[int, int] = field(default_factory=dict)
    station_target: dict[int, int] = field(default_factory=dict)

    def lookup(self, metric: str, *, target_id: int | None, station_id: int | None, room_id: int | None):
        for candidate in (
            target_id,
            self.station_target.get(station_id) if station_id is not None else None,
            self.room_target.get(room_id) if room_id is not None else None,
        ):
            if candidate is not None and (candidate, metric) in self.by_target:
                return self.by_target[(candidate, metric)]
        return self.default.get(metric)


def load_thresholds() -> Thresholds:
    result = Thresholds()
    rows = list(TelemetryThreshold.objects.all())
    for row in rows:
        if row.target_id is None:
            result.default[row.metric_id] = row
        else:
            result.by_target[(row.target_id, row.metric_id)] = row
    targets = TelemetryTarget.objects.filter(pk__in={row.target_id for row in rows if row.target_id})
    for target in targets.values("pk", "room_id", "station_id"):
        if target["room_id"]:
            result.room_target[target["room_id"]] = target["pk"]
        if target["station_id"]:
            result.station_target[target["station_id"]] = target["pk"]
    return result


def thresholds_version() -> int:
    """Changes whenever a threshold is added, changed or removed; clients refetch the scene on a change."""
    summary = TelemetryThreshold.objects.aggregate(count=Count("pk"), changed=Max("modified"), last=Max("pk"))
    return crc32(f"{summary['count']}:{summary['changed']}:{summary['last']}".encode())


def level_of(value: Decimal | None, threshold: TelemetryThreshold | None, capacity: Decimal | None) -> str:
    if value is None:
        return TelemetryLevel.UNKNOWN
    if threshold is None:
        return TelemetryLevel.OK
    scale: Decimal | None = Decimal(1)
    if threshold.relative_to == ThresholdRelativeTo.POWER_CAPACITY:
        scale = capacity / Decimal(100) if capacity else None
    if scale is None:
        return TelemetryLevel.OK

    def beyond(low, high) -> bool:
        return (low is not None and value < low * scale) or (high is not None and value > high * scale)

    if beyond(threshold.critical_low, threshold.critical_high):
        return TelemetryLevel.CRITICAL
    if beyond(threshold.warning_low, threshold.warning_high):
        return TelemetryLevel.WARNING
    return TelemetryLevel.OK


def fresh_readings(*, now: datetime | None = None) -> list[FreshReading]:
    """`ok` readings newer than `FRESH_FOR`, placed; `is_stale` when older than the gateway's interval."""
    now = now or timezone.now()
    rows = list(
        TelemetryLatest.objects.filter(status=TelemetryReadingStatus.OK, observed_at__gte=now - FRESH_FOR).values(
            "target_id",
            "target__target_type",
            "metric_id",
            "value",
            "observed_at",
            "gateway__poll_interval_s",
            "gateway__push_interval_s",
        )
    )
    placements = resolve_placement(target_ids={row["target_id"] for row in rows}) if rows else {}
    result = []
    for row in rows:
        placement = placements.get(row["target_id"])
        if placement is None or row["value"] is None:
            continue
        limit = stale_after(row["gateway__poll_interval_s"], row["gateway__push_interval_s"])
        result.append(
            FreshReading(
                target_id=row["target_id"],
                target_type=row["target__target_type"],
                metric_id=row["metric_id"],
                value=row["value"],
                observed_at=row["observed_at"],
                is_stale=now - row["observed_at"] > limit,
                room_id=placement.room_id,
                station_id=placement.station_id,
            )
        )
    return result


def _combine(how: str, values: list[Decimal]) -> Decimal:
    if how == MetricCombination.SUM:
        return sum(values, Decimal(0))
    if how == MetricCombination.MAX:
        return max(values)
    if how == MetricCombination.MIN:
        return min(values)
    return (sum(values, Decimal(0)) / len(values)).quantize(Decimal("0.01"))


def metric_states(
    readings: list[FreshReading],
    *,
    metrics: dict[str, MetricDefinition],
    thresholds: Thresholds,
    target_id: int | None,
    station_id: int | None,
    room_id: int | None,
    capacity: Decimal | None = None,
) -> dict[str, MetricState]:
    """One state per metric from `readings` (already narrowed to what is inside the target)."""
    by_metric: dict[str, list[FreshReading]] = defaultdict(list)
    for reading in readings:
        by_metric[reading.metric_id].append(reading)
    states = {}
    for metric_id, items in sorted(by_metric.items()):
        metric = metrics.get(metric_id)
        if metric is None:
            continue
        current = [item for item in items if not item.is_stale]
        shown = current or items
        if metric.combine == MetricCombination.SUM:
            shown = outermost(shown)  # a feed or PDU meter already measures what is inside it
        value = _combine(metric.combine, [item.value for item in shown])
        threshold = thresholds.lookup(metric_id, target_id=target_id, station_id=station_id, room_id=room_id)
        uses_capacity = threshold is not None and threshold.relative_to == ThresholdRelativeTo.POWER_CAPACITY
        states[metric_id] = MetricState(
            value=value,
            observed_at=max(item.observed_at for item in shown),
            is_stale=not current,
            level=level_of(value, threshold, capacity) if current else TelemetryLevel.UNKNOWN,
            capacity=capacity if uses_capacity else None,
            channels=len(items),
        )
    return states


def target_levels(readings: list[FreshReading], *, metrics, thresholds) -> dict[int, str]:
    """Level of every target from its own channels only (used for children and level change detection)."""
    by_target: dict[int, list[FreshReading]] = defaultdict(list)
    for reading in readings:
        by_target[reading.target_id].append(reading)
    result = {}
    for target_id, items in by_target.items():
        states = metric_states(
            items,
            metrics=metrics,
            thresholds=thresholds,
            target_id=target_id,
            station_id=items[0].station_id,
            room_id=items[0].room_id,
        )
        result[target_id] = worst(state.level for state in states.values())
    return result


__all__ = [
    "FreshReading",
    "MetricState",
    "Thresholds",
    "fresh_readings",
    "level_of",
    "load_thresholds",
    "metric_states",
    "room_levels",
    "target_levels",
    "thresholds_version",
    "worst",
]
