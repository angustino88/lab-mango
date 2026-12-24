"""Pure helper functions for leaderboard analytics (no DB access)."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone
from rest_framework.exceptions import ValidationError

# Longest accepted window, about five years: the same limit as the Bench utilization report.
MAX_WINDOW = timedelta(days=1830)


def _extended_hours_overlap_seconds(login_dt: datetime, logout_dt: datetime, tz: ZoneInfo) -> float:
    """Return seconds of [login_dt, logout_dt] that fall in 20:00–06:00 local time."""
    total = 0.0
    cur = login_dt.astimezone(tz).date()
    end_date = logout_dt.astimezone(tz).date()

    while cur <= end_date:
        w1_start = datetime(cur.year, cur.month, cur.day, 0, 0, 0, tzinfo=tz)
        w1_end = datetime(cur.year, cur.month, cur.day, 6, 0, 0, tzinfo=tz)
        s, e = max(login_dt, w1_start), min(logout_dt, w1_end)
        if e > s:
            total += (e - s).total_seconds()

        next_day = cur + timedelta(days=1)
        w2_start = datetime(cur.year, cur.month, cur.day, 20, 0, 0, tzinfo=tz)
        w2_end = datetime(next_day.year, next_day.month, next_day.day, 0, 0, 0, tzinfo=tz)
        s, e = max(login_dt, w2_start), min(logout_dt, w2_end)
        if e > s:
            total += (e - s).total_seconds()

        cur = next_day

    return total


def calculate_extended_hours_rate_from_tuples(session_tuples: list[tuple]) -> float:
    """Compute the extended-hours rate from list of (login_time, logout_time) tuples."""
    tz = ZoneInfo(settings.TIME_ZONE)
    total_seconds = 0.0
    extended_seconds = 0.0
    for login_time, logout_time in session_tuples:
        duration = (logout_time - login_time).total_seconds()
        if duration <= 0:
            continue
        total_seconds += duration
        extended_seconds += _extended_hours_overlap_seconds(login_time, logout_time, tz)
    return round(extended_seconds / total_seconds, 4) if total_seconds > 0 else 0


def count_weekdays(start: datetime, end: datetime) -> int:
    """Return number of Mon–Fri days the half-open window [start, end) touches (``end`` is excluded)."""
    last_day = (end - timedelta(microseconds=1)).date()
    return sum(
        1 for i in range((last_day - start.date()).days + 1) if (start.date() + timedelta(days=i)).weekday() < 5
    )


def clamp(value: float) -> float:
    """Clamp a numeric value to [0.0, 1.0]."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, value))


def parse_date_range(date_gte: date | None, date_lt: date | None, baseline: datetime) -> tuple[datetime, datetime]:
    """Return the half-open window [start, end) for the ``date_gte`` / ``date_lt`` query days.

    ``date_gte`` is midnight at the start of that day (included) and ``date_lt`` midnight at the start of that
    day (excluded), server time zone. A missing bound falls back to ``baseline`` / now.
    """
    local_tz = ZoneInfo(settings.TIME_ZONE)
    start = datetime.combine(date_gte, time.min, tzinfo=local_tz) if date_gte else baseline
    end = datetime.combine(date_lt, time.min, tzinfo=local_tz) if date_lt else timezone.now()
    if end - start > MAX_WINDOW:
        field = "date_lt" if date_lt else "date_gte"
        raise ValidationError({field: [f"The window may cover at most {MAX_WINDOW.days} days."]})
    return start, end


__all__ = [
    "calculate_extended_hours_rate_from_tuples",
    "clamp",
    "count_weekdays",
    "parse_date_range",
]
