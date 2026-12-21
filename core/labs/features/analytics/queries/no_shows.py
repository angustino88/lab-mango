"""No-show report (P2.3): approved bench bookings nobody checked in to, per person or per bench.

Derived data only: a no-show is an existing booking whose status the reconciliation job set to ``expired``
(reserved, approved, and nobody checked in within 10 minutes of the start). Nothing new is stored and no
status is added (AGENTS.md rule 2). Pending bookings that expired never held an approval, so they are not
counted against the person.
"""

from datetime import datetime
from typing import Any

from django.contrib.auth import get_user_model
from django.db.models import Count, Q

from core.labs.models import Bench, BenchBooking, BookingApprovalStatus, BookingStatus

MAX_ROWS = 200


def get_no_show_report(
    *, starts_at_gte: datetime, starts_at_lt: datetime, group_by: str = "user", limit: int = 50
) -> dict[str, Any]:
    """Rows with ``no_shows`` > 0, most first. Counts bookings with ``starts_at_gte <= starts_at < starts_at_lt``.

    Three queries.
    """
    field = "creator_id" if group_by == "user" else "bench_id"
    started = BenchBooking.objects.filter(
        starts_at__gte=starts_at_gte,
        starts_at__lt=starts_at_lt,
        approval_status=BookingApprovalStatus.APPROVED,
    ).exclude(status=BookingStatus.CANCELLED)
    if group_by == "user":
        started = started.filter(creator_id__isnull=False)
    grouped = (
        started.values(field)
        .annotate(bookings=Count("pk"), no_shows=Count("pk", filter=Q(status=BookingStatus.EXPIRED)))
        .filter(no_shows__gt=0)
        .order_by("-no_shows", "-bookings", field)
    )
    rows = [{**row, "subject_id": row[field]} for row in grouped[: min(limit, MAX_ROWS)]]
    totals = started.aggregate(bookings=Count("pk"), no_shows=Count("pk", filter=Q(status=BookingStatus.EXPIRED)))
    subjects = _subjects(group_by, [row["subject_id"] for row in rows])
    return {
        "period_start": starts_at_gte,
        "period_end": starts_at_lt,
        "group_by": group_by,
        "total_bookings": totals["bookings"],
        "total_no_shows": totals["no_shows"],
        "rows": [
            {
                **subjects[row["subject_id"]],
                "bookings": row["bookings"],
                "no_shows": row["no_shows"],
                "no_show_rate": round(row["no_shows"] / row["bookings"], 3),
            }
            for row in rows
            if row["subject_id"] in subjects
        ],
    }


def _subjects(group_by: str, ids: list[int]) -> dict[int, dict[str, Any]]:
    if group_by == "user":
        users = get_user_model().objects.filter(pk__in=ids)
        return {user.pk: {"user": user, "bench": None} for user in users}
    return {bench.pk: {"user": None, "bench": bench} for bench in Bench.all_objects.filter(pk__in=ids)}
