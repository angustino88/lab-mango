"""When benches are down in a time window, for the booking calendar.

Everyone who can book a bench may read this, so a window carries only the facts a refused booking also names
(``bench_downtime_blocker``): what is down, its condition and reason, and when. Notes and the people who
recorded or ended the window stay behind ``GET /api/labs/downtimes`` (lab operators).

Two queries whatever the number of benches: the benches with their station and room, and the windows.
"""

from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta

from core.labs.models import Bench, ResourceDowntime, Room, Station

MAX_WINDOW = timedelta(days=62)
MAX_BENCHES = 20
MAX_RESULTS = 200
SCOPE_CHOICES = (("bench", "Bench"), ("station", "Station"), ("room", "Room"))


@dataclass(frozen=True, slots=True)
class BenchDowntime:
    id: int
    bench_ids: list[int]
    scope: str
    condition: str
    reason: str
    booking_access: str
    starts_at: datetime
    ends_at: datetime | None


@dataclass(frozen=True, slots=True)
class BenchDowntimeResult:
    window_starts_at: datetime
    window_ends_at: datetime
    is_truncated: bool
    downtimes: list[BenchDowntime]


def list_bench_downtimes(
    *, bench_ids: Collection[int], starts_at: datetime, ends_at: datetime, limit: int = MAX_RESULTS
) -> BenchDowntimeResult:
    """Windows of the benches, their stations and their rooms that overlap ``[starts_at, ends_at)``.

    A cancelled window never happened and is left out; an ended one is kept, with the time it really ended. A
    bench id that matches nothing adds nothing. Station and room are the bench's current ones, also for the past.
    Order: start, then id.
    """
    covered: dict[str, dict[int, list[int]]] = {scope: defaultdict(list) for scope, _label in SCOPE_CHOICES}
    benches = Bench.objects.filter(pk__in=bench_ids, deleted_at__isnull=True).order_by("pk")
    for bench_id, station_id, room_id in benches.values_list("pk", "setup_location_id", "setup_location__room_id"):
        covered["bench"][bench_id].append(bench_id)
        if station_id is not None:
            covered["station"][station_id].append(bench_id)
        if room_id is not None:
            covered["room"][room_id].append(bench_id)
    if not covered["bench"]:
        return BenchDowntimeResult(starts_at, ends_at, False, [])

    windows = ResourceDowntime.objects.for_resources(Bench, covered["bench"])
    for scope, model in (("station", Station), ("room", Room)):
        windows |= ResourceDowntime.objects.for_resources(model, covered[scope])
    rows = list(
        windows.overlapping(starts_at, ends_at)
        .order_by("starts_at", "pk")
        .values_list(
            "pk",
            "resource_content_type__model",
            "resource_object_id",
            "condition",
            "reason",
            "booking_access",
            "starts_at",
            "ends_at",
        )[: limit + 1]
    )
    downtimes = [
        BenchDowntime(
            id=pk,
            bench_ids=covered[scope][int(object_id)],
            scope=scope,
            condition=condition,
            reason=reason,
            booking_access=booking_access,
            starts_at=down_from,
            ends_at=down_until,
        )
        for pk, scope, object_id, condition, reason, booking_access, down_from, down_until in rows[:limit]
    ]
    return BenchDowntimeResult(starts_at, ends_at, len(rows) > limit, downtimes)
