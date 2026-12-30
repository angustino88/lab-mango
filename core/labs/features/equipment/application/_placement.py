"""Private placement primitives shared by equipment commands (redesign step 1).

Callers hold the ``Equipment`` row lock. Lock order: ``Equipment``, then the target
(``Bench``, ``Station`` or ``Room``), then placement rows, then the connections of those units.

A unit's room is the room of its active room placement; ``Equipment.storage_room`` was removed
(labs 0018).
"""

from collections.abc import Collection
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.labs.features.equipment.exceptions import EquipmentOnLoan, InvalidEquipmentStatus
from core.labs.models import Equipment, EquipmentLoan, LoanCloseReason, Room, Station
from core.labs.models.resource.equipment.assignment import LOCATION_NOTE_MAX_LENGTH, EquipmentAssignment, RackMountType
from core.labs.models.resource.equipment.connection import EquipmentConnectionEndReason
from core.labs.models.resource.equipment.equipment import GONE_LIFECYCLE_STATES

from .connections import end_active_connections


@dataclass(frozen=True, slots=True)
class RackMount:
    """Where and how a unit sits in a rack: lowest unit (1 = bottom), height in units, face and mount details."""

    unit: int
    height: int
    face: str
    mount_type: str = RackMountType.RAILS
    zero_u_side: str = ""
    depth_mm: int | None = None
    shelf_offset_mm: int | None = None

    def fields(self) -> dict[str, object]:
        return {
            "rack_unit": self.unit,
            "rack_unit_height": self.height,
            "rack_face": self.face,
            "rack_mount_type": self.mount_type,
            "rack_zero_u_side": self.zero_u_side,
            "rack_depth_mm": self.depth_mm,
            "rack_shelf_offset_mm": self.shelf_offset_mm,
        }


NOT_RACKED: dict[str, object] = {
    "rack_unit": None,
    "rack_unit_height": None,
    "rack_face": "",
    "rack_mount_type": "",
    "rack_zero_u_side": "",
    "rack_depth_mm": None,
    "rack_shelf_offset_mm": None,
}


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


def close_placement(
    placement: EquipmentAssignment,
    *,
    actor,
    connections_end: EquipmentConnectionEndReason | None = EquipmentConnectionEndReason.UNIT_MOVED,
) -> None:
    """Close a placement the caller has locked, and end the unit's connections with this reason.

    ``connections_end=None`` keeps them: the unit stays at the same place, or the caller ends them itself.
    """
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
    if connections_end is not None:
        end_active_connections((placement.equipment_id,), reason=connections_end, actor=actor)


def close_resting_placement(equipment: Equipment, *, actor) -> None:
    """Close an active station, room or untracked placement so the unit can move to a bench."""
    current = lock_active_placement(equipment)
    if current is not None and current.bench_id is None:
        close_placement(current, actor=actor)


def lock_open_placements(equipment_ids: Collection[int]) -> list[tuple[int, int | None]]:
    """Lock the open placements of several units in ``pk`` order; return ``(equipment_id, bench_id)`` of each.

    A batch calls this before it looks at the units one by one, because that locks placements in the order of the
    request and could deadlock with deleting a place. The caller holds the ``Equipment`` rows.
    """
    return list(
        EquipmentAssignment.all_placements.select_for_update()
        .filter(equipment_id__in=equipment_ids, unassigned_at__isnull=True)
        .order_by("pk")
        .values_list("equipment_id", "bench_id")
    )


def end_connections_of_resting_units(equipment_ids: Collection[int], *, actor) -> None:
    """Before a batch closes the resting placements of several units one by one: lock them all, then end the connections.

    Closing them one at a time would lock placements and connections by turns, and could deadlock with a move or with
    deleting a place. The caller holds the ``Equipment`` rows.
    """
    end_active_connections(
        [equipment_id for equipment_id, bench_id in lock_open_placements(equipment_ids) if bench_id is None],
        reason=EquipmentConnectionEndReason.UNIT_MOVED,
        actor=actor,
    )


def rest_equipment(
    equipment: Equipment,
    *,
    station: Station | None = None,
    room: Room | None = None,
    location_note: str = "",
    rack_position: RackMount | None = None,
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
            and {name: getattr(current, name) for name in NOT_RACKED}
            == (rack_position.fields() if rack_position is not None else NOT_RACKED)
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
        # Another rack unit, compartment or note in the same station or room is not a move: the leads stay plugged in.
        same_place = (station is not None and current.station_id == station.pk) or (
            room is not None and current.room_id == room.pk
        )
        close_placement(
            current,
            actor=actor,
            connections_end=None if same_place else EquipmentConnectionEndReason.UNIT_MOVED,
        )
    values = {
        "equipment": equipment,
        "station": station,
        "room": room,
        "location_note": location_note,
        "storage_compartment": storage_compartment,
        **(rack_position.fields() if rack_position is not None else NOT_RACKED),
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
            raise ValidationError(
                {"rack_unit": "These rack units are already used by other equipment on this face."}
            ) from error
        if "equipment_placement_zero_u_no_overlap" in str(error):
            raise ValidationError({"rack_unit": "This part of the 0U side channel is already used."}) from error
        raise

