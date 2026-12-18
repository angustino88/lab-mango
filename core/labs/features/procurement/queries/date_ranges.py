"""Half-open window filters for the procurement registers (requisitions, receiving), request standard QRY-5."""

from datetime import date, datetime

from django.db.models import Q


def window_q(field: str, after: date | datetime | None = None, before: date | datetime | None = None) -> Q:
    """Rows whose ``field`` lies in ``[after, before)``: ``after`` included, ``before`` left out; either may be open.

    Works for date columns (compared as calendar days) and timestamp columns (``after``/``before`` are aware
    instants). With a bound set, a row without a value is outside the window (NULL never matches a comparison).
    """
    condition = Q()
    if after is not None:
        condition &= Q(**{f"{field}__gte": after})
    if before is not None:
        condition &= Q(**{f"{field}__lt": before})
    return condition


__all__ = ["window_q"]
