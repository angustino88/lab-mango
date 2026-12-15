"""Locker reads. Every Labs role sees inventory and when keys are taken; only operators and the person
concerned see who holds or reserved a key."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from django.db.models import Count, QuerySet
from django.utils import timezone

from core.labs.models.keys import KeyBooking, KeyLoan, KeyLocker, KeySlot

MAX_BOARD_DAYS = 31
"""Hard cap on the reservation window a locker board returns (query-performance §3)."""


def list_key_lockers() -> QuerySet[KeyLocker]:
    return (
        KeyLocker.objects.select_related("room")
        .annotate(slot_count=Count("slots", distinct=True), key_count=Count("slots__key", distinct=True))
        .order_by("name", "id")
    )


@dataclass
class LockerBoard:
    """One locker with its slots, keys, open loans and the reservations in ``[now, until)``."""

    locker: KeyLocker
    slots: list[KeySlot]
    generated_at: datetime
    window_ends_at: datetime
    viewer_id: int | None
    can_manage: bool
    loans: dict[int, KeyLoan] = field(default_factory=dict)
    bookings: dict[int, list[KeyBooking]] = field(default_factory=dict)


def get_key_locker_board(*, actor: Any, locker_id: int, can_manage: bool, days: int = 14) -> LockerBoard:
    """Constant query count: locker, slots with keys, open loans, reservations. Raises ``KeyLocker.DoesNotExist``."""
    now = timezone.now()
    until = now + timedelta(days=min(max(days, 1), MAX_BOARD_DAYS))
    locker = KeyLocker.objects.select_related("room").get(pk=locker_id)
    slots = list(KeySlot.objects.filter(locker=locker).select_related("key").order_by("number"))
    loans = {
        loan.key_id: loan
        for loan in KeyLoan.objects.filter(key__slot__locker=locker, closed_at__isnull=True).select_related("holder")
    }
    bookings: dict[int, list[KeyBooking]] = {}
    reservations = (
        KeyBooking.objects.filter(
            key__slot__locker=locker, cancelled_at__isnull=True, ends_at__gt=now, starts_at__lt=until
        )
        .select_related("owner", "loan")
        .order_by("starts_at", "id")
    )
    for booking in reservations:
        bookings.setdefault(booking.key_id, []).append(booking)
    return LockerBoard(
        locker=locker,
        slots=slots,
        generated_at=now,
        window_ends_at=until,
        viewer_id=getattr(actor, "pk", None),
        can_manage=can_manage,
        loans=loans,
        bookings=bookings,
    )
