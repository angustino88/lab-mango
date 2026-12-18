"""Calendar-day range filters shared by the procurement registers (requisitions, receiving)."""

from datetime import date, datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone


def day_range_q(field: str, start: date | None = None, end: date | None = None) -> Q:
    """Rows whose date ``field`` falls on a day from ``start`` to ``end``, both ends included; either end may be open.

    With an end set, a row without a date is outside the range (a NULL never matches a comparison).
    """
    condition = Q()
    if start is not None:
        condition &= Q(**{f"{field}__gte": start})
    if end is not None:
        condition &= Q(**{f"{field}__lte": end})
    return condition


def timestamp_day_range_q(field: str, start: date | None = None, end: date | None = None) -> Q:
    """Rows whose timestamp ``field`` falls on a day from ``start`` to ``end`` in the server's time zone, ends included.

    The days become half-open instant bounds (``start`` midnight, inclusive; the day after ``end``, exclusive), so an
    index on the column still serves the filter.
    """
    zone = timezone.get_current_timezone()
    condition = Q()
    if start is not None:
        condition &= Q(**{f"{field}__gte": timezone.make_aware(datetime.combine(start, time.min), zone)})
    if end is not None:
        after = timezone.make_aware(datetime.combine(end + timedelta(days=1), time.min), zone)
        condition &= Q(**{f"{field}__lt": after})
    return condition


__all__ = ["day_range_q", "timestamp_day_range_q"]
