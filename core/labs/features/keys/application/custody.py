"""Key custody commands: handing a key out and taking it back (lab operators).

Race guards: ``key_loan_one_open`` (partial unique index) for a second open loan; the key row lock orders
checkout against booking and disabling; the loan row lock makes a stale or repeated return a conflict
instead of closing a later loan.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.utils import timezone

from core.common.db.transactions import atomic_command
from core.common.domain.errors import DetailMessage
from core.labs.features.keys.exceptions import KeyCheckoutRejected, KeyCustodyConflict
from core.labs.models.keys import KeyBooking, KeyEventAction, KeyLoan, KeyLoanCloseReason, LabKey

from .audit import actor_name, record_event
from .inventory import cancel_upcoming_bookings, ensure_operator
from .policies import booking_policy, walk_in_violation


@dataclass(frozen=True, slots=True)
class CheckOutKeyInput:
    """Collection against a reservation (``booking_id``) or a walk-in (``due_at`` and a holder)."""

    key_id: int
    booking_id: int | None = None
    due_at: datetime | None = None
    holder_id: int | None = None
    holder_name: str = ""


@dataclass(frozen=True, slots=True)
class CloseKeyLoanInput:
    loan_id: int
    reason: str = KeyLoanCloseReason.RETURNED


@atomic_command(KeyCustodyConflict, constraints=("key_loan_one_open", "labs_keyloan_booking_id_key"))
def check_out_key(*, actor: Any, data: CheckOutKeyInput) -> KeyLoan:
    ensure_operator(actor)
    key = LabKey.objects.select_for_update().select_related("slot__locker").get(pk=data.key_id)
    if KeyLoan.objects.filter(key=key, closed_at__isnull=True).exists():
        raise KeyCustodyConflict("The key is already checked out. Record its return first.")
    now = timezone.now()
    policy = booking_policy(actor)
    holder: Any
    bookings = KeyBooking.objects.filter(key=key, cancelled_at__isnull=True)
    if data.booking_id is not None:
        booking = bookings.select_for_update(of=("self",)).select_related("owner").filter(pk=data.booking_id).first()
        early = now + timedelta(minutes=policy.early_pickup_minutes)
        if booking is None or booking.ends_at <= now or booking.starts_at > early:
            raise KeyCustodyConflict("This reservation is not active for this key.")
        if KeyLoan.objects.filter(booking=booking).exists():
            raise KeyCustodyConflict("The key was already collected for this reservation.")
        if not key.is_enabled:
            raise _rejected("This key is disabled.", "key_disabled")
        if booking.owner is None:
            raise _rejected("The reservation's owner no longer exists.", "holder_missing")
        holder, holder_name, due_at = booking.owner, actor_name(booking.owner), booking.ends_at
    else:
        assert data.due_at is not None
        due_at = data.due_at
        holder = get_user_model().objects.get(pk=data.holder_id) if data.holder_id is not None else None
        holder_name = actor_name(holder) if holder else data.holder_name.strip()[:150]
        if not holder_name:
            raise _rejected("Name the person taking the key.", "holder_missing")
        violation = walk_in_violation(
            policy,
            now=now,
            due_at=due_at,
            key_enabled=key.is_enabled,
            overlaps_booking=bookings.filter(starts_at__lt=due_at, ends_at__gt=now).exists(),
        )
        if violation:
            reason, message = violation
            raise _rejected(message, reason)
        booking = None
    loan = KeyLoan.objects.create(
        key=key, booking=booking, holder=holder, holder_name=holder_name, checked_out_at=now, due_at=due_at
    )
    record_event(
        actor=actor,
        action=KeyEventAction.CHECKED_OUT,
        locker=key.slot.locker,
        slot=key.slot,
        holder_name=holder_name,
        details={"loan_id": loan.pk, "booking_id": booking.pk if booking else None, "due_at": due_at},
    )
    return loan


@atomic_command(KeyCustodyConflict, constraints=())
def close_key_loan(*, actor: Any, data: CloseKeyLoanInput) -> KeyLoan:
    """Record the key back in its slot, or lost. A lost key is disabled and its upcoming reservations cancelled."""
    ensure_operator(actor)
    # Lock order matches every other key command: key row, then loan and booking rows.
    key_id = KeyLoan.objects.values_list("key_id", flat=True).get(pk=data.loan_id)
    key = LabKey.objects.select_for_update().select_related("slot__locker").get(pk=key_id)
    loan = KeyLoan.objects.select_for_update().get(pk=data.loan_id)
    if loan.closed_at is not None:
        raise KeyCustodyConflict("This checkout is already closed.")
    now = timezone.now()
    loan.closed_at = now
    loan.close_reason = data.reason
    loan.save(update_fields=["closed_at", "close_reason"])
    details: dict[str, Any] = {"loan_id": loan.pk, "overdue": loan.due_at < now}
    if data.reason == KeyLoanCloseReason.LOST:
        details["cancelled_bookings"] = cancel_upcoming_bookings(actor=actor, key=key, allowed=True)
        if key.is_enabled:
            key.is_enabled = False
            key.save(update_fields=["is_enabled", "modified"])
    record_event(
        actor=actor,
        action=KeyEventAction.LOST if data.reason == KeyLoanCloseReason.LOST else KeyEventAction.RETURNED,
        locker=key.slot.locker,
        slot=key.slot,
        holder_name=loan.holder_name,
        details=details,
    )
    return loan


def _rejected(message: str, reason: str) -> KeyCheckoutRejected:
    return KeyCheckoutRejected(message, details={"reason": DetailMessage(message, reason)})
