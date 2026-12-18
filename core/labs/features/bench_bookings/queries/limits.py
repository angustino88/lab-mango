"""Read-only facts for fair-use booking limits (P2.4)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.db.models import DurationField, ExpressionWrapper, F, QuerySet, Sum

from core.labs.models import BenchBooking, BenchBookingLimit, Booking


@dataclass(frozen=True, slots=True)
class BookingLimitRule:
    """The limits for one bench. ``bench_type_id`` None: the default rule, which counts bookings on any bench
    without a rule of its own type; otherwise the rule counts bookings on benches of that type."""

    bench_type_id: int | None
    max_horizon_days: int | None
    max_active_bookings: int | None
    max_hours_per_week: int | None
    overridden_type_ids: tuple[int, ...] = ()

    @property
    def is_unlimited(self) -> bool:
        return self.max_horizon_days is None and self.max_active_bookings is None and self.max_hours_per_week is None


def _rule(row: BenchBookingLimit, *, overridden: tuple[int, ...] = ()) -> BookingLimitRule:
    return BookingLimitRule(
        bench_type_id=row.bench_type_id,
        max_horizon_days=row.max_horizon_days,
        max_active_bookings=row.max_active_bookings,
        max_hours_per_week=row.max_hours_per_week,
        overridden_type_ids=overridden,
    )


def default_limit_rule() -> BookingLimitRule | None:
    row = BenchBookingLimit.objects.filter(bench_type__isnull=True).first()
    if row is None:
        return None
    overridden = tuple(
        BenchBookingLimit.objects.filter(bench_type__isnull=False).values_list("bench_type_id", flat=True)
    )
    return _rule(row, overridden=overridden)


def limit_rule_for_bench(*, bench: Any) -> BookingLimitRule | None:
    """The bench type's rule, else the default rule, else None (no limits). One or two queries."""
    if bench.type_id is not None:
        row = BenchBookingLimit.objects.filter(bench_type_id=bench.type_id).first()
        if row is not None:
            return _rule(row)
    return default_limit_rule()


def _scoped(holder: Any, rule: BookingLimitRule, *, exclude_id: int | None) -> QuerySet[BenchBooking]:
    bookings = BenchBooking.objects.filter(
        creator_id=holder.pk,
        status__in=Booking.ACTIVE_STATUSES,
        approval_status__in=Booking.RESERVING_APPROVAL_STATUSES,
    )
    if rule.bench_type_id is not None:
        bookings = bookings.filter(bench__type_id=rule.bench_type_id)
    elif rule.overridden_type_ids:
        bookings = bookings.exclude(bench__type_id__in=rule.overridden_type_ids)
    if exclude_id is not None:
        bookings = bookings.exclude(pk=exclude_id)
    return bookings


def count_active_bookings(*, holder: Any, rule: BookingLimitRule, now: datetime, exclude_id: int | None) -> int:
    """Upcoming or running bookings that still hold a bench (served by ``bench_booking_state_idx``)."""
    return _scoped(holder, rule, exclude_id=exclude_id).filter(ends_at__gt=now).count()


def booked_seconds_in_week(
    *, holder: Any, rule: BookingLimitRule, week_start: datetime, week_end: datetime, exclude_id: int | None
) -> float:
    """Booked time of bookings that start in ``[week_start, week_end)``; each counts fully in its start week."""
    total = (
        _scoped(holder, rule, exclude_id=exclude_id)
        .filter(starts_at__gte=week_start, starts_at__lt=week_end)
        .aggregate(total=Sum(ExpressionWrapper(F("ends_at") - F("starts_at"), output_field=DurationField())))
    )["total"]
    return total.total_seconds() if total else 0.0
