"""Fair-use booking limits (P2.4): horizon, active bookings per person, booked hours per week.

Design: docs/proposals/booking-scheduling.md, section P2.4. With no ``BenchBookingLimit`` row nothing is
limited, so deployed behaviour is unchanged until an administrator adds one.

Race guard: ``lock_holder_quota`` takes a transaction-scoped advisory lock per holder, after the bench row lock.
Two writes by the same person (on any bench) therefore count each other's bookings; the bench lock still
serializes writes per bench. Every writer takes the bench lock first and the holder lock last, so they cannot
deadlock on each other.
"""

import hashlib
from datetime import datetime, timedelta
from typing import Any

from django.db import connection
from django.utils import timezone

from core.common.domain.errors import DetailMessage
from core.labs.features.bench_bookings.exceptions import BenchBookingLimitExceeded
from core.labs.features.bench_bookings.queries.limits import (
    BookingLimitRule,
    booked_seconds_in_week,
    count_active_bookings,
    limit_rule_for_bench,
)
from core.users.public import LabsPermission, has_permission

from .policies import format_duration


def is_limit_exempt(holder: Any) -> bool:
    """Coordinators and administrators plan for others, so fair-use limits do not apply to them."""
    return holder is None or has_permission(holder, LabsPermission.BENCH_BOOKING_MANAGE_ANY)


def lock_holder_quota(holder: Any) -> None:
    lock_name = f"bench-booking-quota:{holder.pk}"
    lock_number = int.from_bytes(hashlib.sha256(lock_name.encode()).digest()[:8], "big", signed=True)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_number])


def week_start(moment: datetime) -> datetime:
    """Monday 00:00 local time of the week ``moment`` falls in."""
    local = timezone.localtime(moment)
    monday = local.date() - timedelta(days=local.weekday())
    return timezone.make_aware(datetime.combine(monday, datetime.min.time()))


def ensure_within_limits(
    *,
    holder: Any,
    bench: Any,
    starts_at: datetime,
    ends_at: datetime,
    now: datetime,
    exclude_id: int | None = None,
    lock: bool = True,
) -> BookingLimitRule | None:
    """Refuse a booking for ``holder`` that breaks the rule for ``bench``. Returns the rule that applied.

    ``lock=False`` is for the preview (check), which takes no locks.
    """
    if is_limit_exempt(holder):
        return None
    rule = limit_rule_for_bench(bench=bench)
    if rule is None or rule.is_unlimited:
        return rule
    if lock:
        lock_holder_quota(holder)

    if rule.max_horizon_days is not None and starts_at > now + timedelta(days=rule.max_horizon_days):
        _refuse(
            "max_horizon_days",
            f"Bookings can start at most {rule.max_horizon_days} day{'' if rule.max_horizon_days == 1 else 's'} ahead.",
        )
    if rule.max_active_bookings is not None:
        active = count_active_bookings(holder=holder, rule=rule, now=now, exclude_id=exclude_id)
        if active >= rule.max_active_bookings:
            _refuse(
                "max_active_bookings",
                f"You already hold {active} upcoming booking{'' if active == 1 else 's'}; "
                f"the limit is {rule.max_active_bookings}.",
            )
    if rule.max_hours_per_week is not None:
        start = week_start(starts_at)
        booked = booked_seconds_in_week(
            holder=holder, rule=rule, week_start=start, week_end=start + timedelta(days=7), exclude_id=exclude_id
        )
        limit = timedelta(hours=rule.max_hours_per_week)
        if timedelta(seconds=booked) + (ends_at - starts_at) > limit:
            _refuse(
                "max_hours_per_week",
                f"This would take you over {format_duration(limit)} of bookings in the week of "
                f"{timezone.localtime(start).date().isoformat()}.",
            )
    return rule


def _refuse(rule_name: str, message: str) -> None:
    raise BenchBookingLimitExceeded(message, details={"limits": {rule_name: DetailMessage(message, rule_name)}})
