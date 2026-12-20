"""Operator reads of measurements: current values and history per room, station, bench or equipment (§7.2).

A request names one resource; `include_descendants` widens it to every target placed inside it (a room's
stations, benches and equipment; a station's benches and equipment; a bench's equipment). Placement is the
current one; history rows carry the attribution they had when they were measured, so a moved sensor's past
stays where it was.

Bounds (query-performance rules): at most `MAX_LATEST_CHANNELS` latest rows; history spans at most 24 h raw,
30 days at 1 minute and 2 years at 1 hour, and at most `MAX_SERIES` series; anything larger is refused with
`telemetry_history_too_large` (422), never truncated silently. Every read is a fixed number of queries.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from django.db.models import Q
from django.utils import timezone

from core.labs.features.equipment.public import active_bench_ids
from core.labs.features.telemetry.exceptions import HistoryTooLarge, TargetNotFound
from core.labs.models import Bench, Equipment, Room, Station
from core.labs.models.telemetry import (
    MetricCombination,
    MetricDefinition,
    MetricKind,
    TelemetryLatest,
    TelemetryReading,
    TelemetryRollup,
    TelemetryRollupResolution,
    TelemetryTarget,
    TelemetryTargetType,
)

from .health import stale_after
from .placement import resolve_placement

MAX_LATEST_CHANNELS = 200
MAX_SERIES = 50
RAW = "raw"
MAX_SPAN = {
    RAW: timedelta(hours=24),
    TelemetryRollupResolution.MINUTE.value: timedelta(days=30),
    TelemetryRollupResolution.HOUR.value: timedelta(days=730),
}
_MODELS = {"room": Room, "station": Station, "bench": Bench, "equipment": Equipment}


@dataclass(frozen=True, slots=True)
class Resource:
    type: str
    id: int
    name: str
    target: TelemetryTarget | None


def resource(*, target_type: str, resource_id: int) -> Resource:
    model = _MODELS.get(target_type)
    instance = model.objects.filter(pk=resource_id).first() if model is not None else None
    if instance is None:
        raise TargetNotFound()
    target = TelemetryTarget.objects.filter(**{target_type: resource_id}).first()
    name = getattr(instance, "name", "") or getattr(instance, "sku", "") or str(instance)
    return Resource(type=target_type, id=resource_id, name=name, target=target)


def target_ids_within(res: Resource, candidate_ids: set[int], *, include_descendants: bool) -> set[int]:
    """Which of `candidate_ids` are the resource's own target or (optionally) placed inside it."""
    own = {res.target.pk} if res.target is not None else set()
    if not include_descendants or res.type == TelemetryTargetType.EQUIPMENT:
        return own & candidate_ids
    others = candidate_ids - own
    if res.type == TelemetryTargetType.BENCH:
        equipment = dict(
            TelemetryTarget.objects.filter(pk__in=others, target_type=TelemetryTargetType.EQUIPMENT).values_list(
                "pk", "equipment_id"
            )
        )
        bench_of = active_bench_ids(equipment_ids=set(equipment.values())) if equipment else {}
        inside = {pk for pk, equipment_id in equipment.items() if bench_of.get(equipment_id) == res.id}
        return (own & candidate_ids) | inside
    placements = resolve_placement(target_ids=others)
    key = "room_id" if res.type == TelemetryTargetType.ROOM else "station_id"
    return (own & candidate_ids) | {pk for pk, placement in placements.items() if getattr(placement, key) == res.id}


def _metric_filter(metrics: list[str] | None) -> Q:
    return Q(metric_id__in=metrics) if metrics else Q()


def latest(*, target_type: str, resource_id: int, metrics=None, include_descendants=False) -> dict[str, Any]:
    """The newest reading of every channel about the resource (and what is inside it, on request)."""
    res = resource(target_type=target_type, resource_id=resource_id)
    candidates = set(TelemetryLatest.objects.filter(_metric_filter(metrics)).values_list("target_id", flat=True))
    target_ids = target_ids_within(res, candidates, include_descendants=include_descendants)
    rows = list(
        TelemetryLatest.objects.filter(_metric_filter(metrics), target_id__in=target_ids)
        .select_related(
            "channel",
            "metric",
            "gateway",
            "target__room",
            "target__station",
            "target__bench",
            "target__equipment",
        )
        .order_by("target_id", "metric_id", "channel_id")[: MAX_LATEST_CHANNELS + 1]
    )
    if len(rows) > MAX_LATEST_CHANNELS:
        raise HistoryTooLarge(f"More than {MAX_LATEST_CHANNELS} measurements; narrow the metrics or the target.")
    now = timezone.now()
    for row in rows:
        # Read-time attribute for LatestReadingSerializer.
        row.is_stale = now - row.observed_at > stale_after(  # type: ignore[attr-defined]
            row.gateway.poll_interval_s, row.gateway.push_interval_s
        )
    return {"target": {"type": res.type, "id": res.id, "name": res.name}, "readings": rows}


@dataclass(slots=True)
class Series:
    target: TelemetryTarget
    metric: MetricDefinition
    channel_id: int | None
    points: list[dict] = field(default_factory=list)


def _resolution_for(start: datetime, end: datetime, requested: str | None) -> str:
    if requested:
        return requested
    return TelemetryRollupResolution.MINUTE if end - start <= timedelta(days=2) else TelemetryRollupResolution.HOUR


def _combine(how: str, values: list[Decimal]) -> Decimal:
    if how == MetricCombination.SUM:
        return sum(values, Decimal(0))
    if how == MetricCombination.MAX:
        return max(values)
    if how == MetricCombination.MIN:
        return min(values)
    return (sum(values, Decimal(0)) / len(values)).quantize(Decimal("0.0001"))


def history(
    *,
    target_type: str,
    resource_id: int,
    start: datetime | None = None,
    end: datetime | None = None,
    resolution: str | None = None,
    metrics=None,
    include_descendants=False,
) -> dict[str, Any]:
    """Series per (target, metric) over [start, end); raw series are per channel (no common timestamps)."""
    end = end or timezone.now()
    start = start or end - timedelta(hours=24)
    if start >= end:
        raise HistoryTooLarge("`observed_at_gte` must be before `observed_at_lt`.")
    resolution = _resolution_for(start, end, resolution)
    if end - start > MAX_SPAN[resolution]:
        raise HistoryTooLarge(f"At {resolution} resolution a range may span at most {MAX_SPAN[resolution]}.")
    res = resource(target_type=target_type, resource_id=resource_id)
    window = (
        Q(observed_at__gte=start, observed_at__lt=end)
        if resolution == RAW
        else Q(bucket_start__gte=start, bucket_start__lt=end, resolution=resolution)
    )
    model = TelemetryReading if resolution == RAW else TelemetryRollup
    candidates = set(
        model.objects.filter(window, _metric_filter(metrics)).values_list("target_id", flat=True).distinct()
    )
    target_ids = target_ids_within(res, candidates, include_descendants=include_descendants)
    targets = {
        target.pk: target
        for target in TelemetryTarget.objects.filter(pk__in=target_ids).select_related(
            "room", "station", "bench", "equipment"
        )
    }
    metric_defs = {metric.key: metric for metric in MetricDefinition.objects.all()}
    series: dict[tuple, Series] = {}

    def series_for(key: tuple, target_id: int, metric_id: str, channel_id: int | None) -> Series:
        if key not in series:
            if len(series) >= MAX_SERIES:
                raise HistoryTooLarge(f"More than {MAX_SERIES} series; narrow the metrics or the target.")
            series[key] = Series(targets[target_id], metric_defs[metric_id], channel_id)
        return series[key]

    if resolution == RAW:
        for row in (
            TelemetryReading.objects.filter(window, _metric_filter(metrics), target_id__in=target_ids)
            .order_by("target_id", "metric_id", "channel_id", "observed_at")
            .values("target_id", "metric_id", "channel_id", "observed_at", "value")
            .iterator(chunk_size=5000)
        ):
            key = (row["target_id"], row["metric_id"], row["channel_id"])
            series_for(key, row["target_id"], row["metric_id"], row["channel_id"]).points.append(
                {"at": row["observed_at"], "value": row["value"], "min": row["value"], "max": row["value"]}
            )
    else:
        buckets: dict[tuple, dict[datetime, list[dict]]] = defaultdict(lambda: defaultdict(list))
        for bucket_row in (
            TelemetryRollup.objects.filter(window, _metric_filter(metrics), target_id__in=target_ids)
            .order_by("target_id", "metric_id", "bucket_start")
            .values("target_id", "metric_id", "bucket_start", "avg", "min", "max", "delta")
            .iterator(chunk_size=5000)
        ):
            buckets[(bucket_row["target_id"], bucket_row["metric_id"])][bucket_row["bucket_start"]].append(
                dict(bucket_row)
            )
        for (target_id, metric_id), by_bucket in buckets.items():
            metric = metric_defs[metric_id]
            how = metric.combine
            current = series_for((target_id, metric_id, None), target_id, metric_id, None)
            for at, rows in sorted(by_bucket.items()):
                if metric.kind == MetricKind.COUNTER:
                    value = sum((row["delta"] or Decimal(0) for row in rows), Decimal(0))
                    current.points.append({"at": at, "value": value, "min": value, "max": value})
                    continue
                current.points.append(
                    {
                        "at": at,
                        "value": _combine(how, [row["avg"] for row in rows]),
                        "min": _combine(how if how == MetricCombination.SUM else "min", [row["min"] for row in rows]),
                        "max": _combine(how if how == MetricCombination.SUM else "max", [row["max"] for row in rows]),
                    }
                )
    return {
        "target": {"type": res.type, "id": res.id, "name": res.name},
        "resolution": resolution,
        "from": start,
        "to": end,
        "series": list(series.values()),
    }


__all__ = ["MAX_LATEST_CHANNELS", "MAX_SERIES", "MAX_SPAN", "history", "latest", "resource", "target_ids_within"]
