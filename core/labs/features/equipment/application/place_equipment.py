"""Place equipment on a bench, at a station, in a room, or at an untracked place; or remove it."""

from dataclasses import dataclass
from typing import NamedTuple

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F

from core.labs.models import Bench, Equipment, EquipmentAssignment, EquipmentConnectionEndReason
from core.labs.models.resource.equipment.assignment import RackMountType, RackSide

from ..queries.station_storage_layout import resolve_station_storage_spec
from ._placement import (
    RackMount,
    clean_location_note,
    close_placement,
    lock_active_placement,
    lock_room,
    lock_station,
    rest_equipment,
)
from .assign_equipment import AssignEquipmentInput, assign_equipment
from .connections import end_active_connections
from .unassign_equipment import UnassignEquipmentInput, unassign_equipment


@dataclass(frozen=True, slots=True)
class PlaceEquipmentInput:
    equipment_id: int
    bench_id: int | None = None
    station_id: int | None = None
    room_id: int | None = None
    location_note: str = ""
    role: str = "default"
    position: int = 0
    # Rack mounting at a station: lowest unit (1 = bottom), height in units and face; all or none.
    rack_unit: int | None = None
    rack_unit_height: int | None = None
    rack_face: str = ""
    # Mount details for rack placements. ``mount_type`` defaults to rails; ``zero_u_side`` only for 0U,
    # ``shelf_offset_mm`` only on a shelf, ``depth_mm`` (from the mounting face) for depth clearance.
    mount_type: str = ""
    zero_u_side: str = ""
    depth_mm: int | None = None
    shelf_offset_mm: int | None = None
    # Compartment ID (drawer, shelf, locker, tray) for non-rack storage station placements.
    storage_compartment: str = ""


@dataclass(frozen=True, slots=True)
class RemovePlacementInput:
    equipment_id: int


@transaction.atomic
def place_equipment(command: PlaceEquipmentInput, *, actor):
    """Set where a unit is.

    Race guard: the ``Equipment`` row lock, then the target row lock, backed by
    ``one_active_bench_per_equipment`` (one active placement per unit). The current placement,
    a bench included, is closed in the same transaction, so any move is one call. Idempotent: the
    same target returns the active placement.
    """
    targets = [name for name in ("bench_id", "station_id", "room_id") if getattr(command, name) is not None]
    if len(targets) > 1:
        raise ValidationError({"non_field_errors": "Choose one target: bench, station, room, or a location note."})
    note = clean_location_note(command.location_note)
    compartment = (command.storage_compartment or "").strip()
    if command.bench_id is None and (command.role != "default" or command.position != 0):
        raise ValidationError({"role": "Role and position apply to bench placements only."})
    rack = (command.rack_unit, command.rack_unit_height, command.rack_face or None)
    if any(value is not None for value in rack) and (command.station_id is None or None in rack):
        raise ValidationError(
            {"rack_unit": "Rack unit, height and face apply together, and only to a station placement."}
        )
    racked = command.rack_unit is not None
    mount_details = (command.mount_type, command.zero_u_side, command.depth_mm, command.shelf_offset_mm)
    if not racked and any(value not in ("", None) for value in mount_details):
        raise ValidationError(
            {"mount_type": "Mount type, 0U side, depth and shelf offset apply to rack placements only."}
        )
    if compartment and (command.station_id is None or any(value is not None for value in rack)):
        raise ValidationError(
            {"storage_compartment": "Storage compartment applies only to non-rack station placements."}
        )
    if command.bench_id is not None:
        equipment = Equipment.objects.select_for_update().get(pk=command.equipment_id, deleted_at__isnull=True)
        Bench.objects.select_for_update().get(pk=command.bench_id, deleted_at__isnull=True)
        current = lock_active_placement(equipment)
        if current is not None and current.bench_id is not None and current.bench_id != command.bench_id:
            close_placement(current, actor=actor)  # bench to bench in one call
        placement = assign_equipment(
            AssignEquipmentInput(
                equipment_id=command.equipment_id,
                bench_id=command.bench_id,
                role=command.role,
                position=command.position,
            ),
            actor=actor,
        )
        if placement.location_note != note:
            placement.location_note = note
            placement.last_modified_by = actor
            placement.save(update_fields=("location_note", "last_modified_by", "modified"))
        return placement
    equipment = Equipment.objects.select_for_update().get(pk=command.equipment_id, deleted_at__isnull=True)
    station = lock_station(command.station_id) if command.station_id is not None else None
    room = lock_room(command.room_id) if command.room_id is not None else None
    rack_position = None
    if command.rack_unit is not None and station is not None:
        top = command.rack_unit + (command.rack_unit_height or 1) - 1
        if not station.rack_units:
            raise ValidationError(
                {"rack_unit": "Set the station's rack height (rack units) before mounting equipment."}
            )
        if top > station.rack_units:
            raise ValidationError({"rack_unit": f"The unit does not fit: this rack has {station.rack_units} U."})
        rack_position = _rack_mount(command)
        # Rack shelves (benches with a unit position) hold their units too; a 0U unit sits beside them in a side
        # channel. Race guard: the station row lock, which the bench commands also take before they set a shelf.
        if (
            rack_position.mount_type != RackMountType.ZERO_U
            and Bench.objects.filter(
                setup_location_id=station.pk,
                rack_unit__isnull=False,
                rack_unit__lte=top,
                rack_unit__gt=command.rack_unit - F("rack_unit_height"),
            ).exists()
        ):
            raise ValidationError({"rack_unit": "These rack units are already used by a rack shelf."})
        if rack_position.mount_type != RackMountType.ZERO_U:
            check_rack_depth(station, rack_position, equipment_id=equipment.pk)
    if compartment and station is not None:
        _, _, spec = resolve_station_storage_spec(station)
        valid_ids = {comp["id"] for comp in spec.get("compartments", [])}
        if compartment not in valid_ids:
            raise ValidationError({"storage_compartment": f"Unknown compartment '{compartment}' for this station."})
    result = rest_equipment(
        equipment,
        station=station,
        room=room,
        location_note=note,
        rack_position=rack_position,
        storage_compartment=compartment,
        actor=actor,
    )
    if station is not None or rack_position is not None:
        from functools import partial

        from core.websocket.publish_service import publish_dashboard_status_update

        event_name = "rack_layout_updated" if rack_position is not None else "station_storage_layout_updated"
        transaction.on_commit(
            partial(
                publish_dashboard_status_update,
                event_name,
                {"station_id": station.pk if station is not None else None, "equipment_id": equipment.pk},
            ),
            robust=True,
        )
    return result


@transaction.atomic
def remove_placement(command: RemovePlacementInput, *, actor):
    """Close the unit's active placement; afterwards its location is unknown.

    A bench placement is removed through ``unassign_equipment`` (it records the status change).
    Idempotent: no active placement returns ``None``.
    """
    equipment = Equipment.objects.select_for_update().get(pk=command.equipment_id, deleted_at__isnull=True)
    current = lock_active_placement(equipment)
    if current is None:
        return None
    if current.bench_id is not None:
        return unassign_equipment(UnassignEquipmentInput(command.equipment_id), actor=actor)
    station_id = current.station_id
    was_rack = current.rack_unit is not None
    close_placement(current, actor=actor)
    if station_id is not None:
        from functools import partial

        from core.websocket.publish_service import publish_dashboard_status_update

        event_name = "rack_layout_updated" if was_rack else "station_storage_layout_updated"
        transaction.on_commit(
            partial(
                publish_dashboard_status_update,
                event_name,
                {"station_id": station_id, "equipment_id": equipment.pk},
            ),
            robust=True,
        )
    return current


class ClosedPlacements(NamedTuple):
    equipment: int
    connections: int


def close_placements_for_location(
    *,
    room_id: int | None = None,
    station_id: int | None = None,
    bench_id: int | None = None,
    actor,
) -> ClosedPlacements:
    """Close every active equipment placement pointing at a single room, station, or bench.

    Race guard: callers hold the parent ``Room``, ``Station``, or ``Bench`` row lock inside
    their transaction. This helper locks only ``EquipmentAssignment`` rows in ascending ``pk``
    order, then the units' active connections (never locking ``Equipment``) to avoid lock-order inversion with ``place_equipment`` /
    ``assign_equipment`` (which lock ``Equipment`` then the target location). Counts
    the placements closed for non-deleted equipment, and the connections ended.
    """
    targets = [
        (field, value)
        for field, value in (("room_id", room_id), ("station_id", station_id), ("bench_id", bench_id))
        if value is not None
    ]
    if len(targets) != 1:
        raise ValueError("Pass exactly one of room_id, station_id, or bench_id.")
    field, target_id = targets[0]
    from core.labs.models.resource.equipment.assignment import EquipmentAssignment

    placements = list(
        EquipmentAssignment.all_placements.select_for_update()
        .filter(unassigned_at__isnull=True, **{field: target_id})
        .order_by("pk")
    )
    if not placements:
        return ClosedPlacements(equipment=0, connections=0)
    acting_user = actor if getattr(actor, "is_authenticated", False) else None
    live_equipment_ids = set(
        Equipment.objects.filter(
            pk__in=[item.equipment_id for item in placements],
            deleted_at__isnull=True,
        ).values_list("pk", flat=True)
    )
    closed_live = 0
    for placement in placements:
        close_placement(placement, actor=acting_user, connections_end=None)
        if placement.equipment_id in live_equipment_ids:
            closed_live += 1
    # After every placement, so the order stays placements, then connections (application/connections.py).
    ended = end_active_connections(
        [item.equipment_id for item in placements],
        reason=EquipmentConnectionEndReason.UNIT_MOVED,
        actor=acting_user,
    )
    return ClosedPlacements(equipment=closed_live, connections=ended)


__all__ = (
    "ClosedPlacements",
    "PlaceEquipmentInput",
    "RemovePlacementInput",
    "close_placements_for_location",
    "place_equipment",
    "remove_placement",
)


# Front and rear posts, doors and cable space take this much of a rack's depth.
RACK_DEPTH_CLEARANCE_MM = 120


def _rack_mount(command: PlaceEquipmentInput) -> RackMount:
    mount_type = command.mount_type or RackMountType.RAILS
    if mount_type not in RackMountType.values:
        raise ValidationError({"mount_type": f"Choose one of: {', '.join(RackMountType.values)}."})
    if mount_type == RackMountType.ZERO_U and command.zero_u_side not in RackSide.values:
        raise ValidationError({"zero_u_side": "A 0U unit needs a side channel: left or right."})
    if mount_type != RackMountType.ZERO_U and command.zero_u_side:
        raise ValidationError({"zero_u_side": "Only a 0U unit has a side channel."})
    if command.shelf_offset_mm is not None and mount_type != RackMountType.SHELF:
        raise ValidationError({"shelf_offset_mm": "Only a unit standing on a shelf has a shelf offset."})
    return RackMount(
        unit=command.rack_unit or 1,
        height=command.rack_unit_height or 1,
        face=command.rack_face,
        mount_type=mount_type,
        zero_u_side=command.zero_u_side,
        depth_mm=command.depth_mm,
        shelf_offset_mm=command.shelf_offset_mm,
    )


def usable_rack_depth_mm(station) -> int | None:
    return station.depth_mm - RACK_DEPTH_CLEARANCE_MM if station.depth_mm else None


def check_rack_depth(station, mount: RackMount, *, equipment_id: int) -> None:
    """Depth clearance, and the rule for units on opposite faces that share a unit.

    Units on the same face never share a unit (``equipment_placement_rack_no_overlap``). Units on opposite faces may,
    when both depths are known and fit in the rack's usable depth together. The caller holds the station row lock.
    """
    usable = usable_rack_depth_mm(station)
    offset = mount.shelf_offset_mm or 0
    if mount.depth_mm is not None and usable is not None and mount.depth_mm + offset > usable:
        raise ValidationError({"depth_mm": f"The unit is too deep: this rack has {usable} mm of usable depth."})
    top = mount.unit + mount.height - 1
    facing = (
        EquipmentAssignment.all_placements.filter(
            station_id=station.pk,
            unassigned_at__isnull=True,
            rack_unit__isnull=False,
            rack_unit__lte=top,
            rack_unit__gt=mount.unit - F("rack_unit_height"),
        )
        .exclude(rack_face=mount.face)
        .exclude(rack_mount_type=RackMountType.ZERO_U)
        .exclude(equipment_id=equipment_id)
        .values_list("rack_depth_mm", "rack_shelf_offset_mm")
    )
    for depth, other_offset in facing:
        if mount.depth_mm is None or depth is None or usable is None:
            raise ValidationError(
                {
                    "rack_unit": "These rack units are used on the other face. Units can share them only when the "
                    "rack depth and both unit depths are known."
                }
            )
        if mount.depth_mm + offset + depth + (other_offset or 0) > usable:
            raise ValidationError(
                {
                    "rack_unit": f"These units are used on the other face and the two units do not fit in "
                    f"{usable} mm of usable depth."
                }
            )
