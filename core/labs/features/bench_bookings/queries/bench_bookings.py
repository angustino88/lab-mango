"""Read-only bench booking selectors and overlap projections."""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.db.models import Q, QuerySet

from core.common.queries.text_search import text_search_q
from core.labs.features.bench_bookings.contracts import InProgressBookingOnComputer, SessionBookingFacts
from core.labs.models import (
    BenchBooking,
    BenchBookingSeries,
    Booking,
    BookingApprovalStatus,
    BookingCalendarFeed,
    BookingStatus,
    DowntimeBookingAccess,
    EquipmentAssignment,
    LabProject,
    ResourceDowntime,
    ResourceLifecycleStatus,
    Room,
    Station,
)
from core.users.public import LabsPermission, has_permission


def list_bench_bookings(
    *,
    actor: Any,
    view_side: str | None = None,
    creator_id: int | None = None,
    bench_id: int | None = None,
    project_id: int | None = None,
    status: str | None = None,
    approval_status: str | None = None,
    booking_code: str | None = None,
    ends_at_gte: datetime | None = None,
    starts_at_lt: datetime | None = None,
    ordering: list[str] | None = None,
    q: str | None = None,
    search: str | None = None,
) -> QuerySet[BenchBooking]:
    """Coordinators see the schedule; everyone else sees only bookings they created.

    ``view_side=booking_calendar`` is the shared schedule: every signed-in user sees which slots are taken, so it
    lists everyone's *reserving* bookings (cancelled, expired and rejected ones free the slot and stay private).
    Coordinators also see completed bookings there (history), but never released ones: those are not on the schedule.
    The serializer withholds ``booking_code`` from rows the caller did not create.
    The explicit my_booking filter narrows elevated users to their own records.
    API keys and actors without a real authenticated user have no personal scope.
    """
    bookings = BenchBooking.objects.select_related("bench", "project", "creator")
    if ordering is None:
        bookings = bookings.order_by("-starts_at", "-pk")
    else:
        ordering_fields = {
            "starts_at": "starts_at",
            "ends_at": "ends_at",
            "created_at": "created",
            "id": "pk",
        }
        ordering_paths = []
        seen_fields = set()
        for field in ordering:
            descending = field.startswith("-")
            public_field = field[1:] if descending else field
            if public_field not in ordering_fields or public_field in seen_fields:
                raise ValueError("Unsupported bench booking ordering.")
            seen_fields.add(public_field)
            ordering_paths.append(f"{'-' if descending else ''}{ordering_fields[public_field]}")
        if not any(path.lstrip("-") == "pk" for path in ordering_paths):
            ordering_paths.append("pk")
        bookings = bookings.order_by(*ordering_paths)
    shared_calendar = False
    if view_side == "booking_calendar" and getattr(actor, "is_authenticated", False):
        if not has_permission(actor, LabsPermission.BENCH_BOOKING_MANAGE_ANY):
            shared_calendar = True
            bookings = bookings.filter(
                status__in=Booking.ACTIVE_STATUSES,
                approval_status__in=Booking.RESERVING_APPROVAL_STATUSES,
            )
        else:
            bookings = bookings.filter(
                status__in=Booking.ACTIVE_STATUSES | {BookingStatus.COMPLETED},
                approval_status__in=Booking.RESERVING_APPROVAL_STATUSES,
            )
    else:
        bookings = visible_to(bookings, actor=actor)
    if view_side == "my_booking" and getattr(actor, "is_authenticated", False):
        bookings = bookings.filter(creator_id=actor.pk)

    if creator_id is not None:
        bookings = bookings.filter(creator_id=creator_id)

    if bench_id is not None:
        bookings = bookings.filter(bench_id=bench_id)
    if project_id is not None:
        bookings = bookings.filter(project_id=project_id)
    if status:
        bookings = bookings.filter(status__iexact=status)
    if approval_status:
        bookings = bookings.filter(approval_status__iexact=approval_status)
    if booking_code:
        # On the shared calendar a code may only match the caller's own rows: matching others' would be a guessing oracle.
        if shared_calendar:
            bookings = bookings.filter(creator_id=actor.pk)
        bookings = bookings.filter(booking_code__iexact=booking_code)
    if ends_at_gte is not None:
        bookings = bookings.filter(ends_at__gte=ends_at_gte)
    if starts_at_lt is not None:
        bookings = bookings.filter(starts_at__lt=starts_at_lt)

    search_term = q or search
    if search_term:

        def code_match(token: str) -> Q:
            match = text_search_q(token, ("booking_code",))
            return match & Q(creator_id=actor.pk) if shared_calendar else match

        bookings = bookings.filter(text_search_q(search_term, ("bench__name", "bench__sku"), also=code_match))

    return bookings


def visible_to(bookings: QuerySet[BenchBooking], *, actor: Any) -> QuerySet[BenchBooking]:
    """Object scope for booking reads: holders of ``bench_booking.manage_any`` see all, others only their own.

    Callers without a user (anonymous or API-key-only) see nothing.
    """
    if not getattr(actor, "is_authenticated", False):
        return bookings.none()
    if has_permission(actor, LabsPermission.BENCH_BOOKING_MANAGE_ANY):
        return bookings
    return bookings.filter(creator_id=actor.pk)


def get_visible_bench_booking(*, actor: Any, booking_id: int) -> BenchBooking:
    """Booking detail for ``actor``; raises DoesNotExist (404) outside the actor's scope."""
    return visible_to(_booking_detail_queryset(), actor=actor).get(pk=booking_id)


def get_visible_bench_booking_by_code(*, actor: Any, booking_code: str) -> BenchBooking:
    """Booking detail by code for ``actor``; raises DoesNotExist (404) outside the actor's scope."""
    return visible_to(_booking_detail_queryset(), actor=actor).get(booking_code=booking_code)


def _booking_detail_queryset() -> QuerySet[BenchBooking]:
    return BenchBooking.objects.select_related("bench", "project", "creator", "approved_by")


def get_bench_booking(*, booking_id):
    return BenchBooking.objects.select_related("bench", "project", "creator", "approved_by").get(pk=booking_id)


def get_bench_booking_by_code(*, booking_code: str):
    return BenchBooking.objects.select_related("bench", "project", "creator", "approved_by").get(
        booking_code=booking_code
    )


def find_bench_booking_for_agent_login(*, booking_code: str) -> BenchBooking | None:
    """The booking with this code and the users it names, or None. One query."""
    return BenchBooking.objects.select_related("requester", "creator").filter(booking_code=booking_code).first()


def in_progress_booking_on_computer(*, computing_id: int) -> InProgressBookingOnComputer | None:
    """The in-progress booking of the bench this computer is assigned to, or None. One query.

    A computer with no current bench assignment has no booking. Several in-progress bookings on one bench are not
    expected; the one that ends last is returned.
    """
    bench_ids = EquipmentAssignment.objects.filter(
        equipment_id=computing_id, unassigned_at__isnull=True, bench_id__isnull=False
    ).values("bench_id")
    booking = (
        BenchBooking.objects.filter(bench_id__in=bench_ids, status=BookingStatus.IN_PROGRESS)
        .select_related("requester")
        .order_by("-ends_at", "-pk")
        .first()
    )
    if booking is None:
        return None
    requester = booking.requester
    holder = (getattr(requester, "display_name", "") or getattr(requester, "username", "")) if requester else ""
    return InProgressBookingOnComputer(
        booking_id=booking.pk,
        booking_code=booking.booking_code,
        holder_display_name=holder,
        ends_at=booking.ends_at,
    )


@dataclass(frozen=True, slots=True)
class BookingInProgressFacts:
    booking_id: int
    ends_at: datetime


def bookings_in_progress(*, computing_ids: Collection[int]) -> dict[int, BookingInProgressFacts]:
    """The in-progress booking of the bench each of these computers is assigned to, for those that have one, chosen
    as ``in_progress_booking_on_computer`` does. Two queries."""
    benches = dict(
        EquipmentAssignment.objects.filter(
            equipment_id__in=computing_ids, unassigned_at__isnull=True, bench_id__isnull=False
        ).values_list("equipment_id", "bench_id")
    )
    if not benches:
        return {}
    bookings = BenchBooking.objects.filter(bench_id__in=set(benches.values()), status=BookingStatus.IN_PROGRESS)
    found = {
        bench_id: BookingInProgressFacts(booking_id, ends_at)
        for bench_id, booking_id, ends_at in bookings.order_by("ends_at", "pk").values_list(
            "bench_id", "pk", "ends_at"
        )
    }
    return {computer: found[bench_id] for computer, bench_id in benches.items() if bench_id in found}


def find_session_booking_facts(*, booking_code: str) -> SessionBookingFacts | None:
    """Facts of the booking with this code, or None. One query."""
    row = (
        BenchBooking.objects.filter(booking_code=booking_code)
        .values("pk", "bench_id", "starts_at", "ends_at", "status", "approval_status")
        .first()
    )
    if row is None:
        return None
    return SessionBookingFacts(
        booking_id=row["pk"],
        bench_id=row["bench_id"],
        starts_at=row["starts_at"],
        ends_at=row["ends_at"],
        status=row["status"],
        approval_status=row["approval_status"],
    )


def conflicting_bench_bookings(*, bench_id, starts_at, ends_at, exclude_id=None):
    """Return reserving bookings that overlap the requested half-open period."""
    queryset = BenchBooking.objects.filter(
        bench_id=bench_id,
        status__in=Booking.ACTIVE_STATUSES,
        approval_status__in=Booking.RESERVING_APPROVAL_STATUSES,
        starts_at__lt=ends_at,
        ends_at__gt=starts_at,
    )
    if exclude_id is not None:
        queryset = queryset.exclude(pk=exclude_id)
    return queryset


def bench_parent_blocker(*, bench) -> str | None:
    """Why the bench's station or room does not accept bookings (not in service), or ``None``.

    Design rule 3. One query; the caller holds the bench lock.
    """
    if bench.setup_location_id is None:
        return None
    row = (
        Station.objects.filter(pk=bench.setup_location_id)
        .values("lifecycle_status", "name", "sku", "room__lifecycle_status", "room__name", "room__sku")
        .first()
    )
    if row is None:
        return None
    if row["lifecycle_status"] != ResourceLifecycleStatus.IN_SERVICE:
        return f"Station {row['name'] or row['sku']} is {row['lifecycle_status']}."
    if row["room__lifecycle_status"] not in (None, ResourceLifecycleStatus.IN_SERVICE):
        return f"Room {row['room__name'] or row['room__sku']} is {row['room__lifecycle_status']}."
    return None


def bench_has_computing(*, bench_id: int) -> bool:
    """Whether a computer (unit of a monitored category) is placed on the bench now. One query."""
    return EquipmentAssignment.objects.filter(
        bench_id=bench_id,
        unassigned_at__isnull=True,
        equipment__deleted_at__isnull=True,
        equipment__kind__category__monitored=True,
    ).exists()


def may_book_during_downtime(user: Any) -> bool:
    """Whether ``user`` holds ``bench_booking.book_during_downtime`` (lab operators).

    They may book benches during a downtime window whose ``booking_access`` is ``lab_operators``.
    API keys and anonymous actors never may.
    """
    return has_permission(user, LabsPermission.BENCH_BOOKING_BOOK_DURING_DOWNTIME)


def bench_downtime_blocker(*, bench, starts_at, ends_at, lab_operator: bool = False) -> str | None:
    """The first downtime window of the bench, its station or its room that blocks the period.

    Design rule 3. ``lab_operator`` says whether the booking holder may book during downtime
    (``may_book_during_downtime``): a window whose ``booking_access`` is ``lab_operators`` then does not
    block. Downtime writers lock the bench row this
    caller already holds (``lock_benches``), so a window created or narrowed concurrently is either
    committed and seen here, or waits for this transaction.
    """
    scopes = [(type(bench), bench.pk, "Bench")]
    if bench.setup_location_id is not None:
        scopes.append((Station, bench.setup_location_id, "Station"))
        room_id = Station.objects.filter(pk=bench.setup_location_id).values_list("room_id", flat=True).first()
        if room_id is not None:
            scopes.append((Room, room_id, "Room"))
    for model, pk, label in scopes:
        window = (
            ResourceDowntime.objects.for_resources(model, (pk,))
            .overlapping(starts_at, ends_at)
            .blocking(lab_operator=lab_operator)
            .order_by("starts_at", "pk")
            .first()
        )
        if window is not None:
            until = "until further notice" if window.ends_at is None else f"until {window.ends_at:%Y-%m-%d %H:%M}"
            message = f"{label} is {window.get_condition_display().lower()} ({window.reason}) {until}."
            if window.booking_access == DowntimeBookingAccess.LAB_OPERATORS:
                message += " Only lab coordinators and administrators can book it."
            return message
    return None


def project_exists(*, project_id) -> bool:
    return LabProject.objects.filter(pk=project_id).exists()


def bench_booking_summary(*, bench_id: int, evaluated_at: datetime) -> dict[str, Any]:
    """Bounded reserving schedule read under the existing authenticated-read policy.

    Read only schedule and project reference columns, never reasons or approvers.
    No reconciliation or lifecycle transitions occur on this read boundary.
    """
    reserving = BenchBooking.objects.filter(
        bench_id=bench_id,
        status__in=Booking.ACTIVE_STATUSES,
        approval_status__in=Booking.RESERVING_APPROVAL_STATUSES,
    ).order_by("starts_at", "pk")
    current = reserving.filter(starts_at__lte=evaluated_at, ends_at__gt=evaluated_at)
    count = current.count()
    columns = (
        "id",
        "booking_code",
        "starts_at",
        "ends_at",
        "status",
        "approval_status",
        "project_id",
        "project__project_name",
    )

    def project(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "booking_code": row["booking_code"],
            "starts_at": row["starts_at"],
            "ends_at": row["ends_at"],
            "status": {"value": row["status"], "label": str(BookingStatus(row["status"]).label)},
            "approval_status": {
                "value": row["approval_status"],
                "label": str(BookingApprovalStatus(row["approval_status"]).label),
            },
            "project": {"id": row["project_id"], "name": row["project__project_name"]}
            if row["project_id"] is not None
            else None,
        }

    next_row = reserving.filter(starts_at__gt=evaluated_at).values(*columns).first()
    return {
        "evaluated_at": evaluated_at,
        "current_reservations": [project(row) for row in current.values(*columns)[:5]],
        "current_reservations_count": count,
        "is_current_reservations_complete": count <= 5,
        "next_reservation": project(next_row) if next_row is not None else None,
    }


@dataclass(frozen=True, slots=True)
class BenchBookingSeriesView:
    """A series with its occurrences, oldest first. ``skipped`` is filled only by a create response."""

    series: BenchBookingSeries
    bookings: list[BenchBooking]
    skipped: tuple[Any, ...] = ()


def get_bench_booking_series(*, series_id: int, skipped: tuple[Any, ...] = ()) -> BenchBookingSeriesView:
    """Two queries whatever the number of occurrences."""
    series = BenchBookingSeries.objects.select_related("bench", "project", "creator").get(pk=series_id)
    bookings = list(_booking_detail_queryset().filter(series_id=series.pk).order_by("starts_at", "pk"))
    return BenchBookingSeriesView(series=series, bookings=bookings, skipped=skipped)


def get_visible_bench_booking_series(*, actor: Any, series_id: int) -> BenchBookingSeriesView:
    """Same object scope as a booking: the creator and ``bench_booking.manage_any``; others get DoesNotExist."""
    if not getattr(actor, "is_authenticated", False):
        raise BenchBookingSeries.DoesNotExist
    scope = BenchBookingSeries.objects.filter(pk=series_id)
    if not has_permission(actor, LabsPermission.BENCH_BOOKING_MANAGE_ANY):
        scope = scope.filter(creator_id=actor.pk)
    if not scope.exists():
        raise BenchBookingSeries.DoesNotExist
    return get_bench_booking_series(series_id=series_id)


FEED_PAST = timedelta(days=30)
FEED_FUTURE = timedelta(days=183)
FEED_MAX_EVENTS = 500


def list_calendar_feed_bookings(*, token_hash: str, now: datetime) -> list[BenchBooking] | None:
    """The feed owner's bookings from 30 days back to six months ahead, or None for an unknown token or an
    inactive owner. Cancelled, expired and rejected bookings are left out. Two queries."""
    feed = BookingCalendarFeed.objects.select_related("user").filter(token_hash=token_hash).first()
    if feed is None or not feed.user.is_active:
        return None
    return list(
        BenchBooking.objects.select_related("bench")
        .filter(
            creator_id=feed.user_id,
            status__in=(BookingStatus.RESERVED, BookingStatus.IN_PROGRESS, BookingStatus.COMPLETED),
            approval_status__in=(BookingApprovalStatus.PENDING, BookingApprovalStatus.APPROVED),
            starts_at__gte=now - FEED_PAST,
            starts_at__lt=now + FEED_FUTURE,
        )
        .order_by("starts_at", "pk")[:FEED_MAX_EVENTS]
    )
