"""Change an equipment unit's lifecycle state or condition (redesign step 2, RS2).

Condition is not stored: it is the ``ResourceDowntime`` window covering now. ``change_condition`` opens an
unplanned window starting now (with its downtime reason, notes and expected end), or ends the current one
with a note of what was done. Every change records why: a status change without it cannot be tracked.
Reserving bookings that overlap a new window are refused with ``EquipmentDowntimeBookingConflict`` until
the caller confirms their cancellation (the rule of the downtime API, RS4).

Race guard: the ``Equipment`` row lock, then placement rows, then equipment booking rows (the
feature lock order); downtime overlap is guarded by ``downtime_no_overlap``. Idempotency: the target
state already current returns the unit unchanged and writes nothing.
"""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from core.labs.features.equipment.exceptions import (
    EquipmentAlreadyPlaced,
    EquipmentDowntimeBookingConflict,
    EquipmentOnLoan,
    InvalidEquipmentStatus,
)
from core.labs.models import (
    Booking,
    BookingStatus,
    DowntimeReason,
    Equipment,
    EquipmentBooking,
    EquipmentCondition,
    EquipmentConnectionEndReason,
    EquipmentEvent,
    EquipmentEventAxis,
    EquipmentLifecycleState,
    EquipmentLoan,
    ResourceDowntime,
    ensure_booking_status_transition,
)
from core.labs.models.resource.base.availability import booking_conflict_details
from core.labs.models.resource.equipment.equipment import GONE_LIFECYCLE_STATES, LIFECYCLE_TRANSITIONS

from ._placement import close_loan_as_lost, close_placement, lock_active_loan, lock_active_placement

REASON_MAX_LENGTH = 500
ORGANISATION_MAX_LENGTH = 255


@dataclass(frozen=True, slots=True)
class ChangeConditionInput:
    """``reason`` is the record: what is wrong or being serviced, or, back to operational, what was done.

    ``downtime_reason`` (maintenance, fault, calibration, ...) is required for in_maintenance and
    out_of_service; ``ends_at`` is when the unit is expected back (empty while not known).
    """

    equipment_id: int
    condition: str
    reason: str = ""
    downtime_reason: str | None = None
    ends_at: datetime | None = None
    cancel_conflicting_bookings: bool = False


@dataclass(frozen=True, slots=True)
class ChangeLifecycleInput:
    equipment_id: int
    lifecycle_state: str
    reason: str = ""
    receiving_organisation: str = ""
    transfer_date: date | None = None


def _validate_condition(command: ChangeConditionInput) -> str:
    errors = {}
    if command.condition not in EquipmentCondition.values:
        errors["condition"] = "Select a valid condition."
    reason = (command.reason or "").strip()
    if not reason:
        errors["reason"] = (
            "Say what was done to bring it back into use."
            if command.condition == EquipmentCondition.OPERATIONAL
            else "Say what is wrong or what is being serviced."
        )
    elif len(reason) > REASON_MAX_LENGTH:
        errors["reason"] = f"Use at most {REASON_MAX_LENGTH} characters."
    if command.condition in (EquipmentCondition.IN_MAINTENANCE, EquipmentCondition.OUT_OF_SERVICE):
        if command.downtime_reason not in DowntimeReason.values:
            errors["downtime_reason"] = (
                "Select the reason: maintenance, fault, calibration, safety_hold, renovation or other."
            )
        if command.ends_at is not None and command.ends_at <= timezone.now():
            errors["ends_at"] = "The expected end must be in the future."
    if errors:
        raise ValidationError(errors)
    return reason


@transaction.atomic
def change_condition(command: ChangeConditionInput, *, actor) -> Equipment:
    """Set whether an in-service unit works. Never opens or closes a placement (AC4).

    Same condition again: unchanged, nothing written. Otherwise a new window replaces the current one, or,
    for ``operational``, the current window ends and ``reason`` is added to its notes.
    """
    reason = _validate_condition(command)
    equipment = _lock(command.equipment_id)
    if ResourceDowntime.objects.condition_of(equipment) == command.condition:
        return equipment
    if equipment.lifecycle_state != EquipmentLifecycleState.IN_SERVICE:
        raise InvalidEquipmentStatus("The condition can change only while the equipment is in service.")
    if command.condition == EquipmentCondition.OPERATIONAL:
        set_condition_now(equipment, command.condition, notes=reason, actor=actor)
        return equipment
    downtime_reason = command.downtime_reason or DowntimeReason.OTHER
    conflicts = _reserving_bookings(equipment, ends_at=command.ends_at)
    if conflicts and not command.cancel_conflicting_bookings:
        raise EquipmentDowntimeBookingConflict(details=booking_conflict_details(equipment_booking_ids=conflicts))
    if conflicts:
        label = EquipmentCondition(command.condition).label.lower()
        _cancel_bookings(
            EquipmentBooking.objects.filter(pk__in=conflicts),
            reason=f"Cancelled: equipment {label} ({downtime_reason}).",
            actor=_user(actor),
        )
    set_condition_now(
        equipment,
        command.condition,
        notes=reason,
        downtime_reason=downtime_reason,
        ends_at=command.ends_at,
        actor=actor,
    )
    return equipment


def _reserving_bookings(equipment: Equipment, *, ends_at: datetime | None) -> list[int]:
    """Reserving bookings of the unit that a window from now to ``ends_at`` would block.

    Same rule as the downtime API (``_reserving``): active, reserving approval, overlapping the window. The
    booking of the current loan is left out: the unit is already with the borrower, and the loan is
    taken back through the loan commands.
    """
    now = timezone.now()
    queryset = EquipmentBooking.objects.filter(
        equipment_id=equipment.pk,
        status__in=Booking.ACTIVE_STATUSES,
        approval_status__in=Booking.RESERVING_APPROVAL_STATUSES,
        ends_at__gt=now,
    ).exclude(
        pk__in=EquipmentLoan.objects.filter(
            equipment_id=equipment.pk, returned_at__isnull=True, booking__isnull=False
        ).values("booking_id")
    )
    if ends_at is not None:
        queryset = queryset.filter(starts_at__lt=ends_at)
    return list(queryset.order_by("pk").values_list("pk", flat=True))


def set_condition_now(
    equipment: Equipment,
    condition: str,
    *,
    notes: str,
    actor,
    downtime_reason: str | None = None,
    ends_at: datetime | None = None,
) -> None:
    """Open a window with ``condition`` starting now, or end the current one for ``operational``.

    Ending adds ``notes`` (what was done) to the window, so its history says how it was resolved. The
    caller holds the ``Equipment`` row lock and has resolved overlapping bookings.
    """
    if condition == EquipmentCondition.OPERATIONAL:
        ResourceDowntime.objects.end_current(equipment, actor=_user(actor), resolution=notes)
        return
    reason = downtime_reason or (
        DowntimeReason.MAINTENANCE if condition == EquipmentCondition.IN_MAINTENANCE else DowntimeReason.FAULT
    )
    ResourceDowntime.objects.start_now(
        equipment, condition=condition, reason=reason, notes=notes, ends_at=ends_at, actor=_user(actor)
    )


@transaction.atomic
def change_lifecycle(command: ChangeLifecycleInput, *, actor) -> Equipment:
    """Move a unit along ``LIFECYCLE_TRANSITIONS``.

    Entering ``transferred_out``, ``retired`` or ``lost`` refuses a unit on a bench, closes any
    other placement, and cancels its reserved equipment bookings. Marking a unit lost is always this manual command.
    A found unit (``lost`` to ``in_service``) returns ``in_maintenance`` (a downtime window) so it is
    inspected before it is used or lent. Leaving service ends the current downtime window and cancels
    windows planned for later.
    """
    target = command.lifecycle_state
    if target not in EquipmentLifecycleState.values:
        raise ValidationError({"lifecycle_state": "Select a valid lifecycle state."})
    reason = _clean(command.reason, field="reason", limit=REASON_MAX_LENGTH)
    if not reason:
        raise ValidationError({"reason": "Say why the lifecycle state changes; it is kept in the unit's history."})
    equipment = _lock(command.equipment_id)
    current = equipment.lifecycle_state
    if current == target:
        return equipment
    if target not in LIFECYCLE_TRANSITIONS[current]:
        raise InvalidEquipmentStatus(f"The lifecycle state cannot change from {current} to {target}.")
    details: dict[str, Any] = {}
    if target == EquipmentLifecycleState.TRANSFERRED_OUT:
        organisation = _clean(
            command.receiving_organisation, field="receiving_organisation", limit=ORGANISATION_MAX_LENGTH
        )
        if not organisation:
            raise ValidationError({"receiving_organisation": "Name the organization that receives the equipment."})
        details = {
            "receiving_organisation": organisation,
            "transfer_date": (command.transfer_date or timezone.localdate()).isoformat(),
        }
    if target in GONE_LIFECYCLE_STATES:
        if target == EquipmentLifecycleState.LOST:
            lost_loan = close_loan_as_lost(equipment, actor=actor)
            if lost_loan is not None:
                details["closed_loan_id"] = lost_loan.pk
        elif lock_active_loan(equipment) is not None:
            raise EquipmentOnLoan("Take the equipment back before changing its lifecycle state.")
        placement = lock_active_placement(equipment)
        if placement is not None and placement.bench_id is not None:
            raise EquipmentAlreadyPlaced("Remove the equipment from its bench before changing its lifecycle state.")
        if placement is not None:
            close_placement(placement, actor=actor, connections_end=EquipmentConnectionEndReason.UNIT_GONE)
        cancelled = _cancel_reserved_bookings(equipment, reason=reason or f"Equipment is {target}.")
        if cancelled:
            details["cancelled_booking_ids"] = cancelled
    if target != EquipmentLifecycleState.IN_SERVICE:
        ResourceDowntime.objects.close_all(equipment, actor=_user(actor))
    _record(equipment, EquipmentEventAxis.LIFECYCLE, target, reason=reason, details=details, actor=actor)
    if current == EquipmentLifecycleState.LOST and target == EquipmentLifecycleState.IN_SERVICE:
        set_condition_now(
            equipment, EquipmentCondition.IN_MAINTENANCE, notes="Inspect after being found.", actor=actor
        )
    return equipment


def record_initial_lifecycle(equipment: Equipment, *, actor) -> None:
    """History starts with the state a unit was created in (``from_value`` empty)."""
    EquipmentEvent.objects.create(
        equipment=equipment,
        axis=EquipmentEventAxis.LIFECYCLE,
        from_value="",
        to_value=equipment.lifecycle_state,
        reason="Created.",
        actor=_user(actor),
    )


def _lock(equipment_id: int) -> Equipment:
    return Equipment.objects.select_for_update().get(pk=equipment_id, deleted_at__isnull=True)


def _clean(value: str, *, field: str, limit: int) -> str:
    text = (value or "").strip()
    if len(text) > limit:
        raise ValidationError({field: f"Use at most {limit} characters."})
    return text


def _record(equipment: Equipment, axis: str, value: str, *, reason: str, details: dict, actor) -> None:
    field = "lifecycle_state"
    previous = getattr(equipment, field)
    now = timezone.now()
    Equipment.objects.filter(pk=equipment.pk).update(
        **{field: value}, modified=now, last_modified_by=_user(actor) or equipment.last_modified_by
    )
    from core.common.cache import bump_namespace_version_on_commit
    from core.labs.cache_invalidation import EQUIPMENT_INVENTORY_CACHE_NS

    bump_namespace_version_on_commit(EQUIPMENT_INVENTORY_CACHE_NS)
    setattr(equipment, field, value)
    EquipmentEvent.objects.create(
        equipment=equipment,
        axis=axis,
        from_value=previous,
        to_value=value,
        reason=reason,
        details=details,
        actor=_user(actor),
        occurred_at=now,
    )


@dataclass(frozen=True, slots=True)
class CancelEquipmentBookingsForDowntimeInput:
    booking_ids: tuple[int, ...]
    reason: str


@transaction.atomic
def cancel_equipment_bookings_for_downtime(command: CancelEquipmentBookingsForDowntimeInput, *, actor) -> list[int]:
    """Cancel reserved or in-progress equipment bookings that overlap a downtime window (RS4).

    Race guard: the ``Equipment`` rows in PK order, then the booking rows. Idempotent: bookings that
    are no longer reserved or in progress are skipped. A handed-over item keeps its loan; the loan is
    returned through the loan commands.
    """
    equipment_ids = sorted(
        set(EquipmentBooking.objects.filter(pk__in=command.booking_ids).values_list("equipment_id", flat=True))
    )
    list(
        Equipment.objects.select_for_update().filter(pk__in=equipment_ids).order_by("pk").values_list("pk", flat=True)
    )
    return _cancel_bookings(
        EquipmentBooking.objects.filter(pk__in=command.booking_ids), reason=command.reason, actor=actor
    )


def _cancel_reserved_bookings(equipment: Equipment, *, reason: str) -> list[int]:
    return _cancel_bookings(EquipmentBooking.objects.filter(equipment=equipment), reason=reason)


def _cancel_bookings(queryset, *, reason: str, actor=None) -> list[int]:
    bookings = list(
        queryset.select_for_update()
        .filter(status__in=(BookingStatus.RESERVED, BookingStatus.IN_PROGRESS))
        .order_by("pk")
    )
    for booking in bookings:
        ensure_booking_status_transition(current_status=booking.status, target_status=BookingStatus.CANCELLED)
        booking.status = BookingStatus.CANCELLED
        booking.cancellation_reason = reason
        booking.save(update_fields=("status", "cancellation_reason", "modified"), actor=actor)
    return [booking.pk for booking in bookings]


def _user(actor):
    return actor if getattr(actor, "is_authenticated", False) else None


__all__ = (
    "CancelEquipmentBookingsForDowntimeInput",
    "ChangeConditionInput",
    "ChangeLifecycleInput",
    "change_condition",
    "cancel_equipment_bookings_for_downtime",
    "change_lifecycle",
    "record_initial_lifecycle",
    "set_condition_now",
)
