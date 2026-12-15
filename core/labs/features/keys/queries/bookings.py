"""Reservation reads with object scope: operators see everyone's, others only their own."""

from typing import Any

from django.db.models import QuerySet
from django.utils import timezone

from core.labs.models.keys import KeyBooking, KeyEvent, KeyLoan, LabKey


def _reservations() -> QuerySet[KeyBooking]:
    return KeyBooking.objects.select_related("key__slot__locker", "owner", "loan")


def list_key_bookings(*, actor: Any, can_manage: bool, everyone: bool = False, include_past: bool = False):
    """The actor's reservations (``everyone`` for operators), soonest first; ended and cancelled ones on request."""
    bookings = _reservations()
    if not (everyone and can_manage):
        bookings = bookings.filter(owner=actor)
    if not include_past:
        bookings = bookings.filter(cancelled_at__isnull=True, ends_at__gt=timezone.now())
    return bookings.order_by("starts_at", "id")


def get_key_booking(*, actor: Any, booking_id: int, can_manage: bool) -> KeyBooking:
    """Raises ``KeyBooking.DoesNotExist`` (404) outside the actor's scope."""
    bookings = _reservations()
    if not can_manage:
        bookings = bookings.filter(owner=actor)
    return bookings.get(pk=booking_id)


def get_written_key_booking(*, booking_id: int) -> KeyBooking:
    """A booking a command just wrote for the actor, with the relations its payload shows."""
    return _reservations().get(pk=booking_id)


def get_lab_key(*, key_id: int) -> LabKey:
    return LabKey.objects.select_related("slot").get(pk=key_id)


def get_key_loan(*, loan_id: int) -> KeyLoan:
    return KeyLoan.objects.select_related("key__slot__locker", "holder").get(pk=loan_id)


def list_key_loans(*, open_only: bool = True) -> QuerySet[KeyLoan]:
    loans = KeyLoan.objects.select_related("key__slot__locker", "holder")
    if open_only:
        loans = loans.filter(closed_at__isnull=True)
    return loans.order_by("due_at", "id")


def list_key_events(*, locker_id: int | None = None) -> QuerySet[KeyEvent]:
    events = KeyEvent.objects.select_related("locker", "slot")
    if locker_id is not None:
        events = events.filter(locker_id=locker_id)
    return events.order_by("-created_at", "-id")
