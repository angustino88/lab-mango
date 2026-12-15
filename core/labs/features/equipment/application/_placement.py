"""Private placement primitives shared by equipment commands (redesign step 1).

Callers hold the ``Equipment`` row lock. Lock order: ``Equipment``, then the target
(``Bench``, ``Station`` or ``Room``), then placement rows.

A unit's room is the room of its active room placement; ``Equipment.storage_room`` was removed
(labs 0018).
"""

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.labs.features.equipment.exceptions import EquipmentOnLoan, InvalidEquipmentStatus
from core.labs.models import Equipment, EquipmentLoan, LoanCloseReason, Room, Station
from core.labs.models.resource.equipment.assignment import LOCATION_NOTE_MAX_LENGTH, EquipmentAssignment
from core.labs.models.resource.equipment.equipment import GONE_LIFECYCLE_STATES


def lock_active_placement(equipment: Equipment) -> EquipmentAssignment | None:
    """The unit's active placement of any kind, row-locked."""
    return (
        EquipmentAssignment.all_placements.select_for_update()
        .filter(equipment=equipment, unassigned_at__isnull=True)
        .first()
    )


def lock_active_loan(equipment: Equipment) -> EquipmentLoan | None:
    """The unit's open loan, row-locked (after the ``Equipment`` lock)."""
    return EquipmentLoan.objects.select_for_update().filter(equipment=equipment, returned_at__isnull=True).first()


def close_loan_as_lost(equipment: Equipment, *, actor) -> EquipmentLoan | None:
    """Called by ``change_lifecycle`` under the ``Equipment`` lock when a unit is marked lost."""
    loan = lock_active_loan(equipment)
    if loan is None:
        return None
    loan.returned_at = timezone.now()
    loan.received_by = None
    loan.close_reason = LoanCloseReason.LOST
    loan.save(update_fields=("returned_at", "received_by", "close_reason", "modified"))
    return loan


def ensure_not_on_loan(equipment: Equipment) -> None:
    """A unit with a person has no placement: refuse placing it until it is returned."""
    if EquipmentLoan.objects.filter(equipment=equipment, returned_at__isnull=True).exists():
        raise EquipmentOnLoan("Return the equipment before placing it.")


def clean_location_note(value: str | None) -> str:
    note = (value or "").strip()
    if len(note) > LOCATION_NOTE_MAX_LENGTH:
        raise ValidationError({"location_note": f"Use at most {LOCATION_NOTE_MAX_LENGTH} characters."})
    return note


def lock_station(station_id: int) -> Station:
    station = (
        Station.objects.select_related("type", "visual_model", "type__visual_model")
        .select_for_update(of=("self",))
        .filter(pk=station_id, deleted_at__isnull=True)
        .first()
    )
    if station is None:
        raise ValidationError({"station_id": "Select a valid station."})
    return station


def lock_room(room_id: int) -> Room:
    room = Room.objects.select_for_update(of=("self",)).filter(pk=room_id).first()
    if room is None:
        raise ValidationError({"room_id": "Select a valid room."})
    return room


def close_placement(placement: EquipmentAssignment, *, actor) -> None:
    placement.unassigned_at = timezone.now()
    placement.last_modified_by = actor
    placement.layout_x_mm = None
    placement.layout_y_mm = None
    placement.layout_level = None
    placement.layout_rotation_deg = 0
    placement.save(
        update_fields=(
            "unassigned_at",
            "last_modified_by",
            "modified",
            "layout_x_mm",
            "layout_y_mm",
            "layout_level",
            "layout_rotation_deg",
        )
    )


def close_resting_placement(equipment: Equipment, *, actor) -> None:
    """Close an active station, room or untracked placement so the unit can move to a bench."""
    current = lock_active_placement(equipment)
    if current is not None and current.bench_id is None:
        close_placement(current, actor=actor)


def rest_equipment(
    equipment: Equipment,
    *,
    station: Station | None = None,
    room: Room | None = None,
    location_note: str = "",
    rack_position: tuple[int, int, str] | None = None,
    storage_compartment: str = "",
    actor,
) -> EquipmentAssignment:
    """Place a unit somewhere other than a bench. Idempotent for the same target, rack position, compartment and note.

    Rack race guard: callers hold the station row lock; ``equipment_placement_rack_no_overlap`` is the
    database guard against two units sharing a rack unit.

    Its current placement, including a bench, is closed in the same transaction (a one-call move).
    """
    if station is not None and room is not None:
        raise ValidationError({"non_field_errors": "Choose one target: bench, station, room, or a location note."})
    if station is None and room is None and not location_note:
        raise ValidationError({"location_note": "Describe where the equipment is when no target is chosen."})
    if storage_compartment and (station is None or rack_position is not None):
        raise ValidationError(
            {"storage_compartment": "Storage compartment applies only to non-rack station placements."}
        )
    if equipment.lifecycle_state in GONE_LIFECYCLE_STATES:
        raise InvalidEquipmentStatus("Equipment that is transferred out, retired or lost cannot be placed.")
    ensure_not_on_loan(equipment)
    current = lock_active_placement(equipment)
    if current is not None:
        same_target = (
            current.bench_id is None
            and current.station_id == getattr(station, "pk", None)
            and current.room_id == getattr(room, "pk", None)
            and (current.rack_unit, current.rack_unit_height, current.rack_face or None)
            == (rack_position or (None, None, None))
        )
        if same_target:
            update_fields: list[str] = []
            if current.location_note != location_note:
                current.location_note = location_note
                update_fields.append("location_note")
            if current.storage_compartment != storage_compartment:
                current.storage_compartment = storage_compartment
                current.layout_x_mm = None
                current.layout_y_mm = None
                current.layout_level = None
                current.layout_rotation_deg = 0
                update_fields.extend(
                    ("storage_compartment", "layout_x_mm", "layout_y_mm", "layout_level", "layout_rotation_deg")
                )
            if update_fields:
                current.last_modified_by = actor
                update_fields.extend(("last_modified_by", "modified"))
                current.save(update_fields=tuple(update_fields))
            return current
        close_placement(current, actor=actor)
    rack_unit, rack_unit_height, rack_face = rack_position or (None, None, "")
    values = {
        "equipment": equipment,
        "station": station,
        "room": room,
        "location_note": location_note,
        "storage_compartment": storage_compartment,
        "rack_unit": rack_unit,
        "rack_unit_height": rack_unit_height,
        "rack_face": rack_face,
        "assigned_at": timezone.now(),
        "creator": actor,
        "last_modified_by": actor,
    }
    if rack_position is None:
        return EquipmentAssignment.all_placements.create(**values)
    try:
        # Savepoint only for rack placements: they alone can hit the overlap constraint.
        with transaction.atomic():
            return EquipmentAssignment.all_placements.create(**values)
    except IntegrityError as error:
        if "equipment_placement_rack_no_overlap" in str(error):
            raise ValidationError({"rack_unit": "These rack units are already used by other equipment."}) from error
        raise

