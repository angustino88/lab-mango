"""Locker and key inventory commands (lab operators).

Race guards: unique constraints on locker name, key code and slot (``key_slot_locker_number_uniq``,
``LabKey.slot`` one-to-one); the slot row lock serializes assignment; the key row lock serializes updates
against booking and checkout commands, which lock the same row.
"""

from dataclasses import dataclass
from typing import Any

from django.utils import timezone

from core.common.db.transactions import atomic_command
from core.labs.features.keys.exceptions import KeyDisableBlocked, KeyInventoryConflict, KeyPermissionDenied
from core.labs.models import Room
from core.labs.models.keys import KeyBooking, KeyEventAction, KeyLocker, KeySlot, LabKey

from .audit import record_event
from .policies import can_manage_keys

_INVENTORY_CONSTRAINTS = (
    "labs_keylocker_name_key",
    "labs_labkey_code_key",
    "labs_labkey_slot_id_key",
    "key_slot_locker_number_uniq",
)


@dataclass(frozen=True, slots=True)
class CreateKeyLockerInput:
    name: str
    slot_count: int
    location: str = ""
    room_id: int | None = None


@dataclass(frozen=True, slots=True)
class AssignKeyInput:
    slot_id: int
    code: str
    name: str
    category: str = ""


@dataclass(frozen=True, slots=True)
class UpdateKeyInput:
    key_id: int
    name: str | None = None
    category: str | None = None
    is_enabled: bool | None = None
    cancel_bookings: bool = False


def ensure_operator(actor: Any) -> None:
    if not can_manage_keys(actor):
        raise KeyPermissionDenied("Only lab operators manage key lockers and custody.")


@atomic_command(KeyInventoryConflict, constraints=_INVENTORY_CONSTRAINTS, message="A locker with this name exists.")
def create_key_locker(*, actor: Any, data: CreateKeyLockerInput) -> KeyLocker:
    ensure_operator(actor)
    room = Room.objects.get(pk=data.room_id) if data.room_id is not None else None
    locker = KeyLocker.objects.create(name=data.name.strip(), location=data.location.strip(), room=room)
    KeySlot.objects.bulk_create(KeySlot(locker=locker, number=n) for n in range(1, data.slot_count + 1))
    record_event(
        actor=actor, action=KeyEventAction.LOCKER_CREATED, locker=locker, details={"slot_count": data.slot_count}
    )
    return locker


@atomic_command(
    KeyInventoryConflict, constraints=_INVENTORY_CONSTRAINTS, message="The slot is occupied or the code is in use."
)
def assign_key(*, actor: Any, data: AssignKeyInput) -> LabKey:
    ensure_operator(actor)
    slot = KeySlot.objects.select_for_update().select_related("locker").get(pk=data.slot_id)
    key = LabKey.objects.create(
        slot=slot, code=data.code.strip().upper(), name=data.name.strip(), category=data.category.strip()
    )
    record_event(
        actor=actor, action=KeyEventAction.KEY_ASSIGNED, locker=slot.locker, slot=slot, details={"code": key.code}
    )
    return key


@atomic_command(KeyInventoryConflict, constraints=_INVENTORY_CONSTRAINTS)
def update_key(*, actor: Any, data: UpdateKeyInput) -> LabKey:
    """Rename, recategorize, enable or disable a key. Disabling is allowed while the key is out (lost keys);
    upcoming reservations block it unless ``cancel_bookings`` cancels them in the same transaction."""
    ensure_operator(actor)
    key = LabKey.objects.select_for_update().select_related("slot__locker").get(pk=data.key_id)
    changes: dict[str, Any] = {}
    for field in ("name", "category"):
        value = getattr(data, field)
        if value is not None and value.strip() != getattr(key, field):
            changes[field] = value.strip()
    cancelled = 0
    if data.is_enabled is not None and data.is_enabled != key.is_enabled:
        changes["is_enabled"] = data.is_enabled
        if not data.is_enabled:
            cancelled = cancel_upcoming_bookings(actor=actor, key=key, allowed=data.cancel_bookings)
    if not changes:
        return key
    for field, value in changes.items():
        setattr(key, field, value)
    key.save(update_fields=[*changes, "modified"])
    record_event(
        actor=actor,
        action=KeyEventAction.KEY_UPDATED,
        locker=key.slot.locker,
        slot=key.slot,
        details={**changes, "cancelled_bookings": cancelled} if cancelled else changes,
    )
    return key


def cancel_upcoming_bookings(*, actor: Any, key: LabKey, allowed: bool) -> int:
    """Cancel the key's reservations that are not over and not collected. Caller holds the key row lock."""
    now = timezone.now()
    upcoming = KeyBooking.objects.filter(key=key, cancelled_at__isnull=True, ends_at__gt=now, loan__isnull=True)
    ids = list(upcoming.values_list("pk", flat=True))
    if ids and not allowed:
        raise KeyDisableBlocked(
            f"The key has {len(ids)} upcoming reservation(s). Cancel them to disable the key.",
            details={"upcoming_bookings": len(ids)},
        )
    if ids:
        KeyBooking.objects.filter(pk__in=ids).update(cancelled_at=now, modified=now)
        for booking_id in ids:
            record_event(
                actor=actor,
                action=KeyEventAction.CANCELLED,
                locker=key.slot.locker,
                slot=key.slot,
                details={"booking_id": booking_id, "reason": "key_disabled"},
            )
    return len(ids)
