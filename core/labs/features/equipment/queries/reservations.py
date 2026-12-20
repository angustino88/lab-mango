"""Read-only reservation queries."""

from datetime import datetime

from django.db.models import Exists, Min, OuterRef, Q, QuerySet

from core.labs.models import BookingStatus, EquipmentBooking, EquipmentLoanBatch


def list_reservations(
    *,
    status: str | None = BookingStatus.RESERVED,
    equipment_id: int | None = None,
    batch_id: int | None = None,
    ends_at_gte: datetime | None = None,
    starts_at_lt: datetime | None = None,
    borrower_name: str | None = None,
) -> QuerySet[EquipmentBooking]:
    """Reservation lines made through the reservation commands, by start time. Page + count = 2 queries."""
    queryset = (
        EquipmentBooking.objects.filter(batch__isnull=False)
        .select_related("batch", "batch__borrower", "equipment")
        .order_by("starts_at", "pk")
    )
    if status:
        queryset = queryset.filter(status=status)
    if equipment_id is not None:
        queryset = queryset.filter(equipment_id=equipment_id)
    if batch_id is not None:
        queryset = queryset.filter(batch_id=batch_id)
    if ends_at_gte is not None:
        queryset = queryset.filter(ends_at__gte=ends_at_gte)
    if starts_at_lt is not None:
        queryset = queryset.filter(starts_at__lt=starts_at_lt)
    if borrower_name:
        queryset = queryset.filter(
            Q(batch__borrower_name__icontains=borrower_name)
            | Q(batch__borrower__display_name__icontains=borrower_name)
            | Q(batch__borrower__username__icontains=borrower_name)
        )
    return queryset


def list_reservation_slips(**filters) -> QuerySet[EquipmentLoanBatch]:
    """Reservation slips with at least one line that matches ``list_reservations`` filters.

    Each slip carries all of its lines, so a list item has the same shape and ``id`` as
    ``/equipment-reservations/{batch_id}``. Ordered by the slip's earliest line start. Page + count + 3 prefetches.
    """
    lines = list_reservations(**filters).filter(batch_id=OuterRef("pk"))
    return (
        EquipmentLoanBatch.objects.filter(Exists(lines))
        .annotate(first_starts_at=Min("reservations__starts_at"))
        .select_related("borrower", "created_by")
        .prefetch_related("loans__equipment", "reservations__equipment", "reminders")
        .order_by("first_starts_at", "pk")
    )


__all__ = ("list_reservation_slips", "list_reservations")
