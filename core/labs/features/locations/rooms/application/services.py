"""Room writes lock the room row before mutating layout, slots, status, or observations."""

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.utils import timezone

from core.common.db.transactions import apply_fields
from core.labs.features.base.immutable import drop_unchanged_immutable_fields
from core.labs.features.base.references import require_existing_references
from core.labs.features.equipment.public import close_placements_for_location, summarize_active_placements
from core.labs.features.locations.application.conflicts import location_atomic_command
from core.labs.features.locations.application.lifecycle import apply_lifecycle, record_initial
from core.labs.features.locations.rooms.application.policies import RoomConflict, grid_positions
from core.labs.models import ResourceChangeLog, ResourceDowntime
from core.labs.models.resource.base.status import ResourceLifecycleStatus
from core.labs.models.resource.location.room import Room, RoomStatusRecord
from core.labs.models.resource.location.room_observation import RoomObservation
from core.labs.models.resource.location.room_slot import RoomSlot
from core.labs.models.resource.location.station import Station

FORCE_DELETE_REASON_MIN_LENGTH = 3
FORCE_DELETE_REASON_MAX_LENGTH = 500

ROOM_WRITE_FIELDS = (
    "sku",
    "name",
    "label",
    "department_id",
    "group_id",
    "owner_id",
    "remark",
    "map_url",
    "length_m",
    "width_m",
    "country_id",
    "city_id",
    "building_id",
    "floor",
    "layout_rows",
    "layout_columns",
    "usable_height_m",
    "floor_load_kn_m2",
    "geometry",
    "floor_tiles",
    "floor_plan_revision",
    "floor_plan_url",
    "max_occupancy",
    "power_capacity_w",
    "cooling_capacity_w",
    "network_port_capacity",
    "utilities",
)
# Relation inputs checked for REL-10 before the save; the foreign keys stay the integrity guard.
ROOM_REFERENCE_FIELDS = ("department_id", "group_id", "owner_id", "country_id", "city_id", "building_id")
OBSERVATION_WRITE_FIELDS = ("observed_at", "source", "temperature_c", "humidity_percent", "power_usage_w")

_room_atomic_command = location_atomic_command(
    RoomConflict,
    constraint_fields={
        "labs_room_active_sku_uniq": "sku",
        "uniq_room_row_col": "row_index",
        "uniq_room_slot_code": "slot_code",
    },
)
_apply = apply_fields


def _lock_room(room_id):
    return Room.objects.select_for_update().get(pk=room_id)


def _check_layout_fits(room):
    """Reject layout changes that would strand slots already assigned to stations."""
    room.clean()
    slots = RoomSlot.objects.filter(room=room)
    if room.layout_rows is not None and room.layout_columns is not None:
        # Outside the grid means row >= rows OR column >= columns.
        slots = slots.exclude(row_index__lt=room.layout_rows, col_index__lt=room.layout_columns)
    if Station.objects.filter(slot__in=slots).exists():
        raise RoomConflict("Slots outside the room layout are assigned to stations.")


def _sync_grid(room, actor):
    """Make room slots match the explicit layout grid, adding and pruning unreferenced cells."""
    rows, columns = room.layout_rows, room.layout_columns
    if rows is None or columns is None:
        raise ValidationError({"layout_rows": "Room has no layout to generate slots for."})
    existing = {(slot.row_index, slot.col_index): slot for slot in RoomSlot.objects.filter(room=room)}
    grid = list(grid_positions(rows, columns))
    grid_keys = {(row, column) for row, column, _ in grid}
    stale = [slot for key, slot in existing.items() if key not in grid_keys]
    if stale and Station.objects.filter(slot__in=stale).exists():
        raise RoomConflict("Slots outside the room layout are assigned to stations.")
    if stale:
        RoomSlot.objects.filter(pk__in=[slot.pk for slot in stale]).delete()
    actor_user = actor if getattr(actor, "is_authenticated", False) else None
    new_slots = []
    for row, column, code in grid:
        if (row, column) not in existing:
            slot = RoomSlot(
                room=room,
                row_index=row,
                col_index=column,
                slot_code=code.strip().upper(),
                creator=actor_user,
                last_modified_by=actor_user,
            )
            new_slots.append(slot)
    if new_slots:
        RoomSlot.objects.bulk_create(new_slots)
        from core.common.cache import bump_namespace_version_on_commit
        from core.labs.cache_invalidation import LOCATIONS_CACHE_NS

        bump_namespace_version_on_commit(LOCATIONS_CACHE_NS)


@_room_atomic_command
def create_room(*, actor, **data):
    """Create a room; ``lifecycle_status`` defaults to ``in_service`` and gets a first history record.

    Race guard: the active-SKU partial unique constraint rejects a concurrent duplicate, and the
    whole transaction (room and its initial record) rolls back with it.
    """
    room = Room()
    _apply(room, data, ROOM_WRITE_FIELDS)
    require_existing_references(Room, data, ROOM_REFERENCE_FIELDS)
    room.save(actor=actor)
    record_initial(room, record_model=RoomStatusRecord, record_field="room", actor=actor)
    return room


@_room_atomic_command
def update_room(*, room_id, actor, **data):
    room = _lock_room(room_id)
    data = drop_unchanged_immutable_fields(room, data)
    _apply(room, data, ROOM_WRITE_FIELDS)
    require_existing_references(Room, data, ROOM_REFERENCE_FIELDS)
    _check_layout_fits(room)
    room.save(actor=actor)
    return room


def _resource_label(sku: str | None, name: str | None, pk: int) -> str:
    sku_text = (sku or "").strip()
    name_text = (name or "").strip()
    if sku_text and name_text:
        return f"{sku_text} — {name_text}"
    return sku_text or name_text or f"#{pk}"


@_room_atomic_command
def delete_room(*, room_id, actor):
    room = _lock_room(room_id)
    stations_qs = Station.objects.filter(room=room)
    stations_total = stations_qs.count()
    station_labels = (
        [
            _resource_label(sku, name, pk)
            for sku, name, pk in stations_qs.order_by("pk").values_list("sku", "name", "pk")[:5]
        ]
        if stations_total
        else []
    )
    equipment_total, equipment_labels, equipment_categories = summarize_active_placements(room_id=room.pk, limit=5)

    if stations_total or equipment_total:
        details: dict[str, object] = {}
        if stations_total:
            details["stations_total"] = stations_total
            details["stations"] = station_labels
        if equipment_total:
            details["equipment_total"] = equipment_total
            details["equipment"] = equipment_labels
            details["equipment_categories"] = equipment_categories
        if stations_total and equipment_total:
            message = "Move or detach stations and move the equipment kept in this room before deleting it."
        elif stations_total:
            message = "Move or detach stations before deleting the room."
        else:
            message = "Move the equipment kept in this room before deleting it."
        raise RoomConflict(message, details=details)
    room.soft_delete(actor=actor)


def force_delete_room(*, room_id, reason, confirm=True, actor):
    """Detach child stations (preserving their lifecycle status), clear resting equipment placements, and soft-delete the room.

    Race guard: validates input before opening a transaction, then locks the room row, its child stations
    (PK order), and occupied room slots (PK order), matching the station placement lock order.
    Idempotency: calling again on a soft-deleted room raises ``Room.DoesNotExist`` (404).
    """
    if confirm is not True:
        raise ValidationError({"confirm": "Explicit confirmation is required to force-delete a room."})
    cleaned_reason = (reason or "").strip()
    if len(cleaned_reason) < FORCE_DELETE_REASON_MIN_LENGTH:
        raise ValidationError({"reason": f"Provide a reason of at least {FORCE_DELETE_REASON_MIN_LENGTH} characters."})
    if len(cleaned_reason) > FORCE_DELETE_REASON_MAX_LENGTH:
        raise ValidationError({"reason": f"Use at most {FORCE_DELETE_REASON_MAX_LENGTH} characters."})
    return _force_delete_room_tx(room_id=room_id, reason=cleaned_reason, actor=actor)


@_room_atomic_command
def _force_delete_room_tx(*, room_id, reason: str, actor):
    room = _lock_room(room_id)
    stations = list(Station.objects.select_for_update().filter(room_id=room.pk).order_by("pk"))
    slot_ids = sorted({station.slot_id for station in stations if station.slot_id is not None})
    if slot_ids:
        list(RoomSlot.objects.select_for_update().filter(pk__in=slot_ids).order_by("pk"))
    for station in stations:
        station.slot = None
        station.room = None
        station.save(actor=actor)
    released_equipment = close_placements_for_location(room_id=room.pk, actor=actor)
    ResourceDowntime.objects.close_all(room, actor=actor)
    released = {"stations": len(stations), "equipment": released_equipment}
    acting_user = actor if getattr(actor, "is_authenticated", False) else None
    if acting_user is not None:
        content_type = ContentType.objects.get_for_model(room, for_concrete_model=False)
        ResourceChangeLog(
            resource_content_type=content_type,
            resource_object_id=str(room.pk),
            action=ResourceChangeLog.Action.DELETE,
            field_name="force_delete",
            old_value=None,
            new_value={"reason": reason, "released": released},
        ).save(actor=acting_user)
    room.soft_delete(actor=actor)
    return {"id": room.pk, "released": released}


@_room_atomic_command
def generate_room_slots(*, room_id, actor):
    room = _lock_room(room_id)
    _sync_grid(room, actor)
    return room


def _room_slot(room, slot_id):
    try:
        return RoomSlot.objects.select_for_update().get(pk=slot_id, room_id=room.pk)
    except RoomSlot.DoesNotExist as error:
        raise RoomSlot.DoesNotExist("This slot is not in the room.") from error


@_room_atomic_command
def reserve_room_slot(*, room_id, slot_id, actor, reserved_for, reserved_until_date=None):
    """Hold a free slot for a team or project until a date (or open-ended); find-space then skips it."""
    room = _lock_room(room_id)
    slot = _room_slot(room, slot_id)
    if Station.objects.filter(slot_id=slot.pk, deleted_at__isnull=True).exists():
        raise RoomConflict("A station stands on this slot; only a free slot can be reserved.")
    if reserved_until_date is not None and reserved_until_date < timezone.localdate():
        raise ValidationError({"reserved_until_date": "The reservation cannot end in the past."})
    slot.reserved_for = reserved_for
    slot.reserved_until_date = reserved_until_date
    slot.save(actor=actor)
    return slot


SLOT_SIZE_MM = (100, 10000)


@_room_atomic_command
def place_room_slots(*, room_id, actor, slots):
    """Set where slots stand on the room's floor plan: centre, footprint and turn, in room millimetres."""
    room = _lock_room(room_id)
    wanted = [item["slot_id"] for item in slots]
    by_id = {slot.pk: slot for slot in RoomSlot.objects.select_for_update().filter(room_id=room.pk, pk__in=wanted)}
    missing = sorted(set(wanted) - set(by_id))
    if missing:
        raise ValidationError({"slots": f"These slots are not in the room: {', '.join(map(str, missing))}."})
    if len(by_id) != len(slots):
        raise ValidationError({"slots": "Each slot can be placed once per request."})
    bounds = (
        (round(float(room.width_m) * 1000), round(float(room.length_m) * 1000))
        if room.width_m and room.length_m
        else None
    )
    for item in slots:
        slot = by_id[item["slot_id"]]
        if bounds and not (0 <= item["x_mm"] <= bounds[0] and 0 <= item["y_mm"] <= bounds[1]):
            raise ValidationError(
                {"slots": f"Slot {slot.slot_code} must stand inside the room ({bounds[0]} x {bounds[1]} mm)."}
            )
        slot.x_mm = item["x_mm"]
        slot.y_mm = item["y_mm"]
        if "width_mm" in item or "depth_mm" in item:
            slot.width_mm = item.get("width_mm")
            slot.depth_mm = item.get("depth_mm")
        if "orientation_degrees" in item:
            slot.orientation_degrees = item["orientation_degrees"]
        slot.save(actor=actor)
    return room


@_room_atomic_command
def release_room_slot(*, room_id, slot_id, actor):
    room = _lock_room(room_id)
    slot = _room_slot(room, slot_id)
    slot.reserved_for = ""
    slot.reserved_until_date = None
    slot.save(actor=actor)
    return slot


def _has_active_stations(room) -> bool:
    # Read under the room lock; station writes lock the room first.
    return Station.objects.filter(room_id=room.pk).exclude(lifecycle_status=ResourceLifecycleStatus.RETIRED).exists()


@_room_atomic_command
def change_room_lifecycle(*, room_id, actor, lifecycle_status=None, access_policy=None, metadata=None):
    """Set ``lifecycle_status`` and/or ``access_policy``; returns the room. Race guard: the room row lock."""
    room = _lock_room(room_id)
    apply_lifecycle(
        room,
        record_model=RoomStatusRecord,
        record_field="room",
        actor=actor,
        lifecycle_status=lifecycle_status,
        access_policy=access_policy,
        metadata=metadata,
        has_active_children=_has_active_stations(room),
    )
    return room


@_room_atomic_command
def record_room_observation(*, room_id, **data):
    room = Room.objects.get(pk=room_id)
    observation = RoomObservation(room=room)
    _apply(observation, data, OBSERVATION_WRITE_FIELDS)
    observation.full_clean()
    observation.save()
    return observation


__all__ = [
    "change_room_lifecycle",
    "create_room",
    "delete_room",
    "force_delete_room",
    "generate_room_slots",
    "record_room_observation",
    "release_room_slot",
    "reserve_room_slot",
    "update_room",
]
