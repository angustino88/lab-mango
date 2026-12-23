"""Add a building and correct one: its name, city, address, time zone and position on the site map."""

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.utils import timezone

from core.common.db.transactions import apply_fields, atomic_command
from core.labs.features.locations.exceptions import LocationConflict
from core.labs.models import Building, City, ResourceChangeLog, Room

BUILDING_WRITE_FIELDS = ("name", "city_id", "address", "timezone", "latitude", "longitude")
_COORDINATE_STEP = Decimal("0.000001")  # about 0.1 m, the columns' precision
_AXIS_LIMITS = {"latitude": 90, "longitude": 180}
_one_name_per_city = atomic_command(
    LocationConflict,
    constraints=("building_city_name_uniq", "building_name_without_city_uniq"),
    message="This city already has a building with this name.",
)


@_one_name_per_city
def create_building(*, actor: Any, **data: Any) -> Building:
    """Add one building; ``coordinates`` is ``{"latitude", "longitude"}`` or None for one not on the map yet.

    Race guard: the unique name in a city (``building_city_name_uniq``) and the lock on the city row. Safe to run
    twice: the second run is a conflict and writes nothing.
    """
    building = Building()
    apply_fields(building, _columns(data), BUILDING_WRITE_FIELDS)
    building.full_clean(validate_unique=False, validate_constraints=False)
    building.save(actor=actor)
    values = _recorded(building)
    _log(building, ResourceChangeLog.Action.CREATE, old={}, new=values, actor=actor)
    return building


@_one_name_per_city
def update_building(*, building_id: int, actor: Any, **data: Any) -> Building:
    """Set the given fields; ``coordinates`` as in ``create_building``, None takes the building off the map.

    Race guard: the building row lock and the unique name in a city; the pair and its range are also a database
    check (``building_coordinates_valid``). Idempotent: it sets a target state, so a repeat changes nothing and
    logs nothing. Every change is kept in ``ResourceChangeLog``. Another city also becomes the city of its rooms.
    """
    building = Building.objects.select_for_update().get(pk=building_id)
    before = _recorded(building)
    apply_fields(building, _columns(data), BUILDING_WRITE_FIELDS)
    after = _recorded(building)
    changed = [field for field in after if after[field] != before[field]]
    if not changed:
        return building  # so ``updated_at`` stays (STR-2)
    building.full_clean(validate_unique=False, validate_constraints=False)
    building.save(actor=actor)
    if "city_id" in changed:
        _move_rooms(building)
    _log(
        building,
        ResourceChangeLog.Action.UPDATE,
        old={field: before[field] for field in changed},
        new={field: after[field] for field in changed},
        actor=actor,
    )
    return building


def _move_rooms(building: Building) -> None:
    """A room keeps a copy of its building's city and country and cannot be saved while they differ.

    ``building.save`` already told the caches of rooms, benches and equipment.
    """
    rooms = Room._base_manager.filter(building=building)  # deleted ones too: they can be restored
    list(rooms.select_for_update().order_by("pk").values_list("pk", flat=True))
    country_id = building.city.country_id if building.city else None
    rooms.update(
        city_id=building.city_id,
        country_id=country_id,
        modified=timezone.now(),
        last_modified_by_id=building.last_modified_by_id,
    )


def _columns(data: Mapping[str, Any]) -> dict[str, Any]:
    """The command's input as model columns. Locks the city, so it cannot be deleted before the building is saved."""
    values = dict(data)
    if "coordinates" in values:
        values.update(_position(values.pop("coordinates")))
    if values.get("timezone", "") is None:
        values["timezone"] = ""
    city_id = values.get("city_id")
    if city_id is not None and not City.objects.select_for_update().filter(pk=city_id).exists():
        raise ValidationError({"city_id": "This city does not exist."})
    return values


def _position(point: Mapping[str, Any] | None) -> dict[str, Decimal | None]:
    if point is None:
        return dict.fromkeys(_AXIS_LIMITS)
    position: dict[str, Decimal | None] = {}
    for axis, limit in _AXIS_LIMITS.items():
        if point.get(axis) is None:
            raise ValidationError({axis: "Enter the latitude and the longitude together."})
        value = Decimal(str(point[axis]))
        if abs(value) > limit:
            raise ValidationError({axis: f"Enter a {axis} from -{limit} to {limit}."})
        position[axis] = value.quantize(_COORDINATE_STEP)
    return position


def _recorded(building: Building) -> dict[str, Any]:
    """The writable fields as the change log stores them."""
    values = {field: getattr(building, field) for field in BUILDING_WRITE_FIELDS}
    return {field: str(value) if isinstance(value, Decimal) else value for field, value in values.items()}


def _log(building: Building, action: str, *, old: dict[str, Any], new: dict[str, Any], actor: Any) -> None:
    if not getattr(actor, "is_authenticated", False):
        return
    ResourceChangeLog(
        resource_content_type=ContentType.objects.get_for_model(building),
        resource_object_id=str(building.pk),
        action=action,
        old_value=old,
        new_value=new,
    ).save(actor=actor)


__all__ = ["create_building", "update_building"]
