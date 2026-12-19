"""Energy consumption per room, station, bench or equipment item over a period (metering only, §12).

Consumption comes from the hour rollups of counter metrics (default `energy_wh`): each bucket's `delta` is the
exact rise since the channel's previous reading, with a drop counted as a meter reset (see `storage.roll_up`),
so the sum over buckets is the consumption of the period. Channels are attributed as when they were measured,
like history. Meters do not add up twice: a meter on a room's feed or a station supersedes the meters placed
inside it (`metering.outermost`), while `targets` still lists every meter. `interval=day` groups hours by local calendar day (settings.TIME_ZONE). No money: tariffs and
cost belong to a separate finance change.

Bounds: `hour` spans at most 31 days, `day` at most 731 days; at most `MAX_TARGETS` targets in the breakdown.
One fixed set of queries per call.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from django.utils import timezone

from core.labs.features.telemetry.exceptions import HistoryTooLarge
from core.labs.models.telemetry import (
    MetricDefinition,
    MetricKind,
    TelemetryRollup,
    TelemetryRollupResolution,
    TelemetryTarget,
)

from .metering import outermost
from .placement import resolve_placement
from .readings import resource, target_ids_within

HOUR = "hour"
DAY = "day"
MAX_SPAN = {HOUR: timedelta(days=31), DAY: timedelta(days=731)}
MAX_TARGETS = 50
DEFAULT_METRIC = "energy_wh"


@dataclass(frozen=True, slots=True)
class _Meter:
    target_id: int
    target_type: str
    room_id: int | None
    station_id: int | None


def _bucket(at: datetime, interval: str) -> datetime:
    if interval == HOUR:
        return at
    local = timezone.localtime(at)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def consumption(
    *,
    target_type: str,
    resource_id: int,
    start: datetime | None = None,
    end: datetime | None = None,
    interval: str = DAY,
    metric: str = DEFAULT_METRIC,
    include_descendants: bool = True,
) -> dict[str, Any]:
    end = end or timezone.now()
    start = start or _bucket(end, DAY) - timedelta(days=6)
    if start >= end:
        raise HistoryTooLarge("The start of the window must be before its end.")
    if end - start > MAX_SPAN[interval]:
        raise HistoryTooLarge(f"Per {interval}, a range may span at most {MAX_SPAN[interval].days} days.")
    definition = MetricDefinition.objects.filter(pk=metric, kind=MetricKind.COUNTER).first()
    if definition is None:
        raise HistoryTooLarge(f"{metric} is not a counter metric.")
    res = resource(target_type=target_type, resource_id=resource_id)
    window = {
        "resolution": TelemetryRollupResolution.HOUR,
        "metric_id": metric,
        "bucket_start__gte": start,
        "bucket_start__lt": end,
    }
    candidates = set(TelemetryRollup.objects.filter(**window).values_list("target_id", flat=True).distinct())
    target_ids = target_ids_within(res, candidates, include_descendants=include_descendants)
    if len(target_ids) > MAX_TARGETS:
        raise HistoryTooLarge(f"More than {MAX_TARGETS} metered targets; choose a smaller area.")

    # Only the outermost meters add to the consumption (a feed or PDU meter stands for what is inside it);
    # every meter still appears in the per-target breakdown.
    placements = resolve_placement(target_ids=target_ids)
    types = dict(TelemetryTarget.objects.filter(pk__in=target_ids).values_list("pk", "target_type"))
    counted = {
        meter.target_id
        for meter in outermost(
            _Meter(target_id, types[target_id], placement.room_id, placement.station_id)
            for target_id, placement in placements.items()
            if target_id in types
        )
    }
    counted |= set(target_ids) - set(placements)  # not located now: nothing to supersede it with

    by_bucket: dict[datetime, Decimal] = defaultdict(Decimal)
    by_target: dict[int, Decimal] = defaultdict(Decimal)
    channels: set[int] = set()
    for row in TelemetryRollup.objects.filter(**window, target_id__in=target_ids).values(
        "bucket_start", "target_id", "channel_id", "delta"
    ):
        value = row["delta"] or Decimal(0)
        if row["target_id"] in counted:
            by_bucket[_bucket(row["bucket_start"], interval)] += value
        by_target[row["target_id"]] += value
        channels.add(row["channel_id"])

    targets = TelemetryTarget.objects.filter(pk__in=by_target).select_related("room", "station", "bench", "equipment")
    return {
        "target": {"type": res.type, "id": res.id, "name": res.name},
        "metric": definition,
        "interval": interval,
        "from": start,
        "to": end,
        "total": sum(by_bucket.values(), Decimal(0)),
        "channel_count": len(channels),
        "buckets": [{"at": at, "value": value} for at, value in sorted(by_bucket.items())],
        "targets": sorted(
            ({"target": target, "value": by_target[target.pk]} for target in targets),
            key=lambda item: (-item["value"], item["target"].pk),
        ),
    }


__all__ = ["DAY", "HOUR", "MAX_SPAN", "consumption"]
