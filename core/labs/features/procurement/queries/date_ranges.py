"""Half-open window filters for the procurement registers (requisitions, receiving), request standard QRY-5."""

from datetime import date, datetime

from django.db.models import Q


def window_q(field: str, gte: date | datetime | None = None, lt: date | datetime | None = None) -> Q:
    """Rows whose ``field`` lies in ``[gte, lt)``: the ``<field>_gte`` bound included, ``<field>_lt`` left out.

    Either bound may be open. Works for date columns (compared as calendar days) and timestamp columns
    (``gte``/``lt`` are aware instants). With a bound set, a row without a value is outside the window (NULL never matches a comparison).
    """
    condition = Q()
    if gte is not None:
        condition &= Q(**{f"{field}__gte": gte})
    if lt is not None:
        condition &= Q(**{f"{field}__lt": lt})
    return condition


__all__ = ["window_q"]
