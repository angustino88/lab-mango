"""Session log list (work package A6, flat view of proposal §5.4)."""

from __future__ import annotations

from datetime import date, datetime, time

from django.db.models import QuerySet
from django.utils import timezone

from core.common.queries.text_search import text_search_q
from core.labs.models.session.lab_session import LabSessionLog

# Accepted ``ordering`` values. Every ordering ends with the row id, so pages are stable.
SESSION_LOG_ORDERINGS: dict[str, tuple[str, ...]] = {
    "-login_time": ("-login_time", "-id"),
    "login_time": ("login_time", "id"),
    "-logout_time": ("-logout_time", "-id"),
    "logout_time": ("logout_time", "id"),
    "-active_duration_seconds": ("-active_duration_seconds", "-id"),
    "active_duration_seconds": ("active_duration_seconds", "id"),
}
DEFAULT_ORDERING = "-login_time"


def _start_of(day: date) -> datetime:
    return timezone.make_aware(datetime.combine(day, time.min))


def list_session_logs(
    *,
    login_at_gte: date,
    login_at_lt: date,
    bench_id: int | None = None,
    computer_id: int | None = None,
    user_id: int | None = None,
    access_type: str | None = None,
    q: str | None = None,
    ordering: str | None = None,
) -> QuerySet[LabSessionLog]:
    """Sessions logged in on or after the day ``login_at_gte`` and before the day ``login_at_lt`` (server time zone).

    Bounded read: the date range is required (the caller caps its length) and the result is paged by
    the view. Related rows are joined in the same query, so a page costs one query plus the count.
    """
    queryset = LabSessionLog.objects.select_related("computing_equipment", "bench", "user", "booking__project").filter(
        login_time__gte=_start_of(login_at_gte),
        login_time__lt=_start_of(login_at_lt),
    )
    if bench_id is not None:
        queryset = queryset.filter(bench_id=bench_id)
    if computer_id is not None:
        queryset = queryset.filter(computing_equipment_id=computer_id)
    if user_id is not None:
        queryset = queryset.filter(user_id=user_id)
    if access_type:
        queryset = queryset.filter(access_type=access_type)
    if q:
        queryset = queryset.filter(
            text_search_q(
                q,
                (
                    "remote_user",
                    "remote_user_display_name",
                    "host_name",
                    "booking_code",
                    "computing_equipment__sku",
                    "computing_equipment__name",
                    "bench__sku",
                    "bench__name",
                ),
            )
        )

    return queryset.order_by(*SESSION_LOG_ORDERINGS[ordering or DEFAULT_ORDERING])


__all__ = ["DEFAULT_ORDERING", "SESSION_LOG_ORDERINGS", "list_session_logs"]
