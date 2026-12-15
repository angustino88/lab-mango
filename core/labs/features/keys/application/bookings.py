"""Key reservation commands.

Race guards: ``key_booking_no_overlap`` (exclusion constraint) for overlapping reservations; the key row lock
(``select_for_update``) orders booking against checkout and disabling; a per-owner advisory lock keeps the
active-reservation cap exact when one person books two keys at once.
"""

import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.db import connection
from django.utils import timezone

from core.common.db.transactions import atomic_command
from core.common.domain.errors import DetailMessage
from core.labs.features.keys.exceptions import (
    KeyBookingNotCancellable,
    KeyBookingOverlap,
    KeyBookingRejected,
)
from core.labs.models.keys import KeyBooking, KeyEventAction, KeyLoan, LabKey

from .audit import record_event
from .policies import booking_policy, booking_violation, can_manage_keys, loan_blocks_until


@dataclass(frozen=True, slots=True)
class CreateKeyBookingInput:
    key_id: int
    starts_at: datetime
    ends_at: datetime


@dataclass(frozen=True, slots=True)
class CancelKeyBookingInput:
    booking_id: int


@atomic_command(KeyBookingOverlap, constraints=("key_booking_no_overlap",))
def create_key_booking(*, actor: Any, data: CreateKeyBookingInput) -> KeyBooking:
    """Reserve a key for the actor. Confirmed immediately; no approval step."""
    _lock_owner(actor.pk)
    key = LabKey.objects.select_for_update().select_related("slot__locker").get(pk=data.key_id)
    now = timezone.now()
    loan = KeyLoan.objects.filter(key=key, closed_at__isnull=True).first()
    active = KeyBooking.objects.filter(owner=actor, cancelled_at__isnull=True, ends_at__gt=now).count()
    policy = booking_policy(actor)
    violation = booking_violation(
        policy,
        now=now,
        starts_at=data.starts_at,
        ends_at=data.ends_at,
        key_enabled=key.is_enabled,
        active_count=active,
        loan_blocks_until=loan_blocks_until(policy, now=now, due_at=loan.due_at) if loan else None,
    )
    if violation:
        reason, message = violation
        raise KeyBookingRejected(message, details={"reason": DetailMessage(message, reason)})
    booking = KeyBooking.objects.create(key=key, owner=actor, starts_at=data.starts_at, ends_at=data.ends_at)
    record_event(
        actor=actor,
        action=KeyEventAction.BOOKED,
        locker=key.slot.locker,
        slot=key.slot,
        details={"booking_id": booking.pk, "starts_at": data.starts_at, "ends_at": data.ends_at},
    )
    return booking


@atomic_command(KeyBookingNotCancellable, constraints=())
def cancel_key_booking(*, actor: Any, data: CancelKeyBookingInput) -> KeyBooking:
    """Cancel a reservation that is not over and not collected. Repeating it returns the cancelled booking."""
    booking = (
        KeyBooking.objects.select_for_update(of=("self",)).select_related("key__slot__locker").get(pk=data.booking_id)
    )
    if booking.owner_id != actor.pk and not can_manage_keys(actor):
        # Same scope as reads: someone else's reservation does not exist for a member (404, not 403).
        raise KeyBooking.DoesNotExist("No key reservation matches the given query.")
    if booking.cancelled_at is not None:
        return booking
    now = timezone.now()
    if booking.ends_at <= now:
        raise KeyBookingNotCancellable("This reservation has already ended.")
    if KeyLoan.objects.filter(booking=booking).exists():
        raise KeyBookingNotCancellable("The key was already collected for this reservation.")
    booking.cancelled_at = now
    booking.save(update_fields=["cancelled_at", "modified"])
    record_event(
        actor=actor,
        action=KeyEventAction.CANCELLED,
        locker=booking.key.slot.locker,
        slot=booking.key.slot,
        details={"booking_id": booking.pk},
    )
    return booking


def _lock_owner(owner_id: int) -> None:
    number = int.from_bytes(hashlib.sha256(f"key-booking-owner:{owner_id}".encode()).digest()[:8], "big", signed=True)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [number])
