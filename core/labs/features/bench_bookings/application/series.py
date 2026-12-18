"""Recurring bench bookings (P2.1): expand a weekly rule into ordinary bookings, check them, create, cancel.

Design: docs/proposals/booking-scheduling.md, section P2.1.

Race guards:
- create locks the bench row (``lock_benches``) for the whole series, so two series or a single booking on the
  same bench serialize, and every occurrence is still refused by ``bench_booking_no_overlap`` if anything slips;
- a retried create with the same ``Idempotency-Key`` finds the stored series (unique constraint
  ``bench_series_creator_key_uniq``) and returns it instead of booking again;
- cancel goes through ``update_bench_booking`` per occurrence (bench and booking row locks), and an occurrence
  already cancelled or finished is skipped, so a repeat is a no-op.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, transaction

from core.common.domain.errors import DetailMessage, DomainError
from core.labs.features.bench_bookings.exceptions import (
    BenchBookingIdempotencyKeyReuse,
    BenchBookingPermissionDenied,
    BenchBookingSeriesNotBookable,
)
from core.labs.models import BenchBooking, BenchBookingSeries, BookingStatus
from core.labs.models.booking import MAX_INTERVAL_WEEKS, MAX_SERIES_OCCURRENCES, MAX_SERIES_SPAN
from core.users.public import LabsPermission, has_permission

from .check_booking import (
    BenchBookingCheck,
    BookingPeriod,
    BookingProblem,
    CheckBenchBookingInput,
    check_bench_booking,
)
from .create_booking import CreateBenchBookingInput, create_bench_booking
from .locks import lock_benches
from .update_booking import UpdateBenchBookingInput, update_bench_booking


@dataclass(frozen=True, slots=True)
class BenchBookingSeriesRule:
    """A weekly rule in the server time zone. Give ``ends_on`` or ``count`` (count wins when both are set)."""

    bench_id: int
    project_id: int | None
    reason: str
    weekdays: tuple[int, ...]
    starts_on: date
    start_time: time
    end_time: time
    interval_weeks: int = 1
    ends_on: date | None = None
    count: int | None = None


@dataclass(frozen=True, slots=True)
class SeriesSkip:
    starts_at: datetime
    ends_at: datetime
    problems: list[BookingProblem]


@dataclass(frozen=True, slots=True)
class BenchBookingSeriesCheck:
    periods: list[BookingPeriod]
    check: BenchBookingCheck

    @property
    def can_book_all(self) -> bool:
        return self.check.can_book_all


@dataclass(frozen=True, slots=True)
class BenchBookingSeriesResult:
    series: BenchBookingSeries
    bookings: list[BenchBooking]
    skipped: list[SeriesSkip] = field(default_factory=list)
    replayed: bool = False


@dataclass(frozen=True, slots=True)
class CancelBenchBookingSeriesInput:
    series_id: int
    from_booking_id: int | None = None
    reason: str = ""


def expand_series(rule: BenchBookingSeriesRule, *, time_zone: str | None = None) -> list[BookingPeriod]:
    """The periods the rule produces, oldest first. Validates the rule; raises ``ValidationError``."""
    errors: dict[str, str] = {}
    weekdays = sorted(set(rule.weekdays))
    if not weekdays or any(day < 1 or day > 7 for day in weekdays):
        errors["weekdays"] = "Choose at least one weekday (1 = Monday ... 7 = Sunday)."
    if not 1 <= rule.interval_weeks <= MAX_INTERVAL_WEEKS:
        errors["interval_weeks"] = f"Repeat every 1 to {MAX_INTERVAL_WEEKS} weeks."
    if rule.end_time <= rule.start_time:
        errors["end_time"] = "The end time must be after the start time on the same day."
    if rule.count is None and rule.ends_on is None:
        errors["end_date"] = "Give an end date or a number of occurrences."
    if rule.count is not None and not 1 <= rule.count <= MAX_SERIES_OCCURRENCES:
        errors["count"] = f"A series has 1 to {MAX_SERIES_OCCURRENCES} occurrences."
    if rule.count is None and rule.ends_on is not None and rule.ends_on < rule.starts_on:
        errors["end_date"] = "The end date must be on or after the start date."
    if errors:
        raise ValidationError(errors)

    zone = ZoneInfo(time_zone or settings.TIME_ZONE)
    last_allowed = rule.starts_on + MAX_SERIES_SPAN
    limit = last_allowed if rule.count is not None else min(rule.ends_on or last_allowed, last_allowed)
    if rule.count is None and rule.ends_on is not None and rule.ends_on > last_allowed:
        raise ValidationError({"end_date": f"A series may span at most {MAX_SERIES_SPAN.days} days."})
    first_monday = rule.starts_on - timedelta(days=rule.starts_on.isoweekday() - 1)
    periods: list[BookingPeriod] = []
    day = rule.starts_on
    while day <= limit:
        week_index = (day - first_monday).days // 7
        if week_index % rule.interval_weeks == 0 and day.isoweekday() in weekdays:
            periods.append(
                BookingPeriod(
                    starts_at=datetime.combine(day, rule.start_time, tzinfo=zone),
                    ends_at=datetime.combine(day, rule.end_time, tzinfo=zone),
                )
            )
            if rule.count is not None and len(periods) == rule.count:
                break
            if len(periods) > MAX_SERIES_OCCURRENCES:
                raise ValidationError(
                    {"end_date": f"A series has at most {MAX_SERIES_OCCURRENCES} occurrences; choose an earlier end."}
                )
        day += timedelta(days=1)
    if rule.count is not None and len(periods) < rule.count:
        raise ValidationError({"count": f"A series may span at most {MAX_SERIES_SPAN.days} days."})
    if not periods:
        raise ValidationError({"weekdays": "The rule produces no date between the start and end dates."})
    return periods


def check_bench_booking_series(*, actor: Any, rule: BenchBookingSeriesRule) -> BenchBookingSeriesCheck:
    """Which occurrences would be accepted now. Writes nothing; create checks again under the bench lock."""
    periods = expand_series(rule)
    check = check_bench_booking(
        actor=actor,
        data=CheckBenchBookingInput(bench_id=rule.bench_id, project_id=rule.project_id, occurrences=tuple(periods)),
    )
    return BenchBookingSeriesCheck(periods=periods, check=check)


def series_request_hash(rule: BenchBookingSeriesRule, *, skip_unavailable: bool) -> str:
    values = {
        "rule": {name: getattr(rule, name) for name in BenchBookingSeriesRule.__dataclass_fields__},
        "skip_unavailable": skip_unavailable,
    }
    encoded = json.dumps(values, sort_keys=True, separators=(",", ":"), cls=DjangoJSONEncoder)
    return hashlib.sha256(encoded.encode()).hexdigest()


def create_bench_booking_series(
    *,
    actor: Any,
    rule: BenchBookingSeriesRule,
    skip_unavailable: bool = False,
    idempotency_key: UUID | None = None,
) -> BenchBookingSeriesResult:
    """Create the series and one booking per occurrence, in one transaction.

    With ``skip_unavailable`` the occurrences that are not bookable are left out and reported; without it any
    such occurrence refuses the whole series (``series_not_bookable``) and nothing is stored. A series where no
    occurrence is bookable is always refused.
    """
    periods = expand_series(rule)
    time_zone = settings.TIME_ZONE
    request_hash = series_request_hash(rule, skip_unavailable=skip_unavailable)
    with transaction.atomic():
        if idempotency_key is not None:
            replay = _replay(actor=actor, key=idempotency_key, request_hash=request_hash)
            if replay is not None:
                return replay
        lock_benches((rule.bench_id,))
        series = BenchBookingSeries(
            bench_id=rule.bench_id,
            project_id=rule.project_id,
            reason=rule.reason,
            weekdays=sorted(set(rule.weekdays)),
            interval_weeks=rule.interval_weeks,
            starts_on=periods[0].starts_at.date(),
            ends_on=periods[-1].starts_at.date(),
            start_time=rule.start_time,
            end_time=rule.end_time,
            time_zone=time_zone,
            idempotency_key=idempotency_key,
            request_hash=request_hash if idempotency_key is not None else "",
        )
        try:
            with transaction.atomic():
                series.save(actor=actor)
        except IntegrityError as error:
            if idempotency_key is None or _constraint(error) != "bench_series_creator_key_uniq":
                raise
            # Another request with this key committed while we waited on the unique index.
            replay = _replay(actor=actor, key=idempotency_key, request_hash=request_hash)
            if replay is None:
                raise
            return replay

        bookings: list[BenchBooking] = []
        skipped: list[SeriesSkip] = []
        for period in periods:
            try:
                with transaction.atomic():
                    bookings.append(
                        create_bench_booking(
                            actor=actor,
                            data=CreateBenchBookingInput(
                                bench_id=rule.bench_id,
                                starts_at=period.starts_at,
                                ends_at=period.ends_at,
                                reason=rule.reason,
                                project_id=rule.project_id,
                                series_id=series.pk,
                            ),
                        )
                    )
            except (ValidationError, DomainError) as error:
                skipped.append(
                    SeriesSkip(starts_at=period.starts_at, ends_at=period.ends_at, problems=_problems(error))
                )
        if skipped and (not skip_unavailable or not bookings):
            raise BenchBookingSeriesNotBookable(
                "No occurrence of this series is free." if not bookings else _not_bookable_message(skipped),
                details={
                    "occurrences": {
                        skip.starts_at.astimezone(ZoneInfo(time_zone)).date().isoformat(): DetailMessage(
                            skip.problems[0].message, skip.problems[0].code
                        )
                        for skip in skipped
                    }
                },
            )
    return BenchBookingSeriesResult(series=series, bookings=bookings, skipped=skipped)


def ensure_can_manage_series(actor: Any, series: BenchBookingSeries) -> None:
    if getattr(actor, "pk", None) is not None and series.creator_id == actor.pk:
        return
    if has_permission(actor, LabsPermission.BENCH_BOOKING_MANAGE_ANY):
        return
    raise BenchBookingPermissionDenied("Only the series owner, a lab coordinator, or a lab administrator can do this.")


def cancel_bench_booking_series(*, actor: Any, data: CancelBenchBookingSeriesInput) -> list[BenchBooking]:
    """Cancel the reserved occurrences of a series, all of them or from ``from_booking_id`` on.

    In-progress and finished occurrences are kept. Returns the occurrences this call cancelled; a repeat
    cancels nothing more.
    """
    series = BenchBookingSeries.objects.get(pk=data.series_id)
    ensure_can_manage_series(actor, series)
    occurrences = BenchBooking.objects.filter(series=series, status=BookingStatus.RESERVED)
    if data.from_booking_id is not None:
        start = (
            BenchBooking.objects.filter(series=series, pk=data.from_booking_id)
            .values_list("starts_at", flat=True)
            .first()
        )
        if start is None:
            raise ValidationError({"from_booking_id": "Select an occurrence of this series."})
        occurrences = occurrences.filter(starts_at__gte=start)
    cancelled: list[BenchBooking] = []
    for booking_id in occurrences.order_by("starts_at", "pk").values_list("pk", flat=True):
        try:
            booking = update_bench_booking(
                actor=actor,
                data=UpdateBenchBookingInput(
                    booking_id=booking_id,
                    fields={"status": BookingStatus.CANCELLED, "cancellation_reason": data.reason},
                ),
            )
        except DomainError:
            # Started or expired since we listed it: keep it, as cancel would for a single booking.
            continue
        cancelled.append(booking)
    return cancelled


def _replay(*, actor: Any, key: UUID, request_hash: str) -> BenchBookingSeriesResult | None:
    existing = BenchBookingSeries.objects.filter(creator=actor, idempotency_key=key).first()
    if existing is None:
        return None
    if existing.request_hash != request_hash:
        raise BenchBookingIdempotencyKeyReuse("Idempotency-Key was already used with a different request.")
    bookings = list(BenchBooking.objects.filter(series=existing).order_by("starts_at", "pk"))
    return BenchBookingSeriesResult(series=existing, bookings=bookings, replayed=True)


def _problems(error: Exception) -> list[BookingProblem]:
    if isinstance(error, DomainError):
        return [BookingProblem(code=error.code, message=error.message)]
    assert isinstance(error, ValidationError)
    if hasattr(error, "message_dict"):
        return [
            BookingProblem(code="invalid", field=name, message=message)
            for name, messages in error.message_dict.items()
            for message in messages
        ]
    return [BookingProblem(code="invalid", message=message) for message in error.messages]


def _not_bookable_message(skipped: Sequence[SeriesSkip]) -> str:
    count = len(skipped)
    return (
        f"{count} occurrence{'' if count == 1 else 's'} of this series cannot be booked. "
        "Check the series first, then book the free dates only or change the rule."
    )


def _constraint(error: IntegrityError) -> str | None:
    diag = getattr(getattr(error, "__cause__", None), "diag", None)
    return getattr(diag, "constraint_name", None)
