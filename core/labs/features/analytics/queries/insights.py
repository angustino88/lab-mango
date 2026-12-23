"""Read-only KPI queries for dashboard summary, booked-vs-used, and equipment availability."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from django.db.models import DateTimeField, F, FloatField, Sum, Value
from django.db.models.functions import Cast, Coalesce, Extract, Greatest, Least
from django.utils import timezone

from core.labs.features.equipment.public import equipment_state_timelines
from core.labs.models import (
    BenchBooking,
    BookingStatus,
    LaboratoryVisitEvent,
    LabSessionLog,
)

from .calculations import calculate_official_working_hours

# Bookings that consumed (or still hold) bench time. Cancelled and expired bookings do not.
_HOLDING_STATUSES = (BookingStatus.RESERVED, BookingStatus.IN_PROGRESS, BookingStatus.COMPLETED)

# Equipment statuses that mean the item is not available for use.
_UNAVAILABLE_STATUSES = frozenset({"maintenance", "broken", "lost"})


def _previous_window(window_start: datetime, window_end: datetime) -> tuple[datetime, datetime]:
    """Return the equal-length window immediately before the requested one."""
    span = window_end - window_start
    return window_start - span, window_start


def _count_bookings(start: datetime, end: datetime) -> int:
    return BenchBooking.objects.filter(
        created__gte=start,
        created__lt=end,
    ).count()


def _count_visits(start: datetime, end: datetime) -> int:
    return LaboratoryVisitEvent.objects.filter(
        occurred_at__gte=start,
        occurred_at__lt=end,
    ).count()


def get_booked_vs_used(*, window_start: datetime, window_end: datetime) -> dict[str, Any]:
    """Compare reserved bench hours with recorded session hours over ``[window_start, window_end)``.

    Bookings and sessions count when ``ends_at >= window_start`` and ``starts_at < window_end``
    (sessions: ``logout_time`` / ``login_time``).

    Booked hours are reported per bench. Session logs carry no bench link, so used hours
    are reported as a single laboratory total; per-bench usage is not derivable from current data.
    Booked time is clipped to the requested range before summing; a booking with none inside is left out.
    """
    bookings = BenchBooking.objects.filter(
        starts_at__lt=window_end,
        ends_at__gte=window_start,
        status__in=_HOLDING_STATUSES,
    ).select_related("bench")

    booked_hours: dict[str, float] = defaultdict(float)
    bench_names: dict[str, str] = {}
    for booking in bookings:
        clipped_start = max(booking.starts_at, window_start)
        clipped_end = min(booking.ends_at, window_end)
        hours = max(0.0, (clipped_end - clipped_start).total_seconds() / 3600.0)
        if hours <= 0:
            continue  # only touches the window: no booked time inside it
        key = str(booking.bench_id)
        booked_hours[key] += hours
        bench_names[key] = booking.bench.name or booking.bench.sku or key

    benches = [
        {
            "bench_id": int(key),
            "bench_name": bench_names[key],
            "booked_hours": round(hours, 2),
        }
        for key, hours in booked_hours.items()
    ]
    benches.sort(key=lambda row: row["booked_hours"], reverse=True)

    # Only the part of each session inside the window counts: its active time is scaled by that share,
    # summed in SQL. A check constraint keeps logout_time > login_time, so the divisor is never zero.
    start = Value(window_start, output_field=DateTimeField())
    end = Value(window_end, output_field=DateTimeField())
    inside = Extract(Least(F("logout_time"), end) - Greatest(F("login_time"), start), "epoch")
    total = Extract(F("logout_time") - F("login_time"), "epoch")
    used_seconds = LabSessionLog.objects.filter(
        login_time__lt=window_end,
        logout_time__gte=window_start,
    ).aggregate(
        used=Coalesce(
            Sum(Cast(Coalesce(F("active_duration_seconds"), 0), FloatField()) * inside / total),
            0.0,
            output_field=FloatField(),
        )
    )["used"]
    used_hours = used_seconds / 3600.0
    total_booked_hours = sum(booked_hours.values())
    working_hours = calculate_official_working_hours(timezone.localtime(window_start), timezone.localtime(window_end))

    return {
        "period_start": window_start,
        "period_end": window_end,
        "total_booked_hours": round(total_booked_hours, 2),
        "total_used_hours": round(used_hours, 2),
        "used_to_booked_ratio": round(min(used_hours / total_booked_hours, 1.0), 2) if total_booked_hours > 0 else None,
        "official_working_hours": round(working_hours, 2),
        "benches": benches,
    }


def get_equipment_availability(*, window_start: datetime, window_end: datetime) -> dict[str, Any]:
    """Estimate equipment availability from lifecycle and condition history over ``[window_start, window_end)``.

    Equipment owns the history (``equipment_state_timelines``): each non-deleted unit created
    before the window end has a known state from its creation onwards. Time in maintenance,
    out of service (broken) or lost counts against uptime.
    """
    total_seconds = (window_end - window_start).total_seconds()
    if total_seconds <= 0:
        return {"period_start": window_start, "period_end": window_end, "equipment_count": 0,
                "average_uptime_percent": None, "items": []}

    timelines = equipment_state_timelines(until=window_end)

    items = []
    for equipment_id, entry in timelines.items():
        history = entry["timeline"]
        # Status in force at window start is the last record created before the window.
        before = [(ts, st) for ts, st in history if ts <= window_start]
        inside = [(ts, st) for ts, st in history if window_start < ts < window_end]
        if not before and not inside:
            continue

        timeline: list[tuple[datetime, str]] = []
        if before:
            timeline.append((window_start, before[-1][1]))
        timeline.extend(inside)

        unavailable_seconds = 0.0
        outage_count = 0
        previous_unavailable = False
        for index, (start, status) in enumerate(timeline):
            end = timeline[index + 1][0] if index + 1 < len(timeline) else window_end
            is_unavailable = status in _UNAVAILABLE_STATUSES
            if is_unavailable:
                unavailable_seconds += (end - start).total_seconds()
                if not previous_unavailable:
                    outage_count += 1
            previous_unavailable = is_unavailable

        uptime = max(0.0, 1.0 - unavailable_seconds / total_seconds)
        items.append({
            "equipment_id": equipment_id,
            "equipment_name": entry["name"] or str(equipment_id),
            "uptime_percent": round(uptime * 100, 2),
            "unavailable_hours": round(unavailable_seconds / 3600.0, 2),
            "outage_count": outage_count,
            "current_status": timeline[-1][1],
        })

    items.sort(key=lambda row: row["uptime_percent"])
    average = round(sum(row["uptime_percent"] for row in items) / len(items), 2) if items else None
    return {
        "period_start": window_start,
        "period_end": window_end,
        "equipment_count": len(items),
        "average_uptime_percent": average,
        "items": items,
    }


__all__ = [
    "get_booked_vs_used",
    "get_equipment_availability",
]
