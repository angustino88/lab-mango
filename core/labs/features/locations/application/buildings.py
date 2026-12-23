"""Where a building stands: its map coordinates, time zone and address. Buildings are created by the catalog import."""

from decimal import Decimal
from typing import Any

from core.common.db.transactions import apply_fields, atomic_command
from core.labs.features.locations.exceptions import LocationConflict
from core.labs.models import Building

BUILDING_WRITE_FIELDS = ("address", "timezone", "latitude", "longitude")
_COORDINATE_STEP = Decimal("0.000001")  # about 0.1 m, the columns' precision


@atomic_command(LocationConflict, constraints=())
def update_building(*, building_id: int, actor: Any, **data: Any) -> Building:
    """Set the given fields; ``coordinates`` is ``{"latitude", "longitude"}`` or None to take it off the map.

    Race guard: the building row lock; the pair and its range are also a database check
    (``building_coordinates_valid``). Idempotent: it sets a target state, so a repeat changes nothing.
    """
    building = Building.objects.select_for_update().get(pk=building_id)
    if "coordinates" in data:
        point = data.pop("coordinates")
        for axis in ("latitude", "longitude"):
            data[axis] = None if point is None else Decimal(str(point[axis])).quantize(_COORDINATE_STEP)
    if data.get("timezone", "") is None:
        data["timezone"] = ""
    before = {field: getattr(building, field) for field in BUILDING_WRITE_FIELDS}
    apply_fields(building, data, BUILDING_WRITE_FIELDS)
    if all(getattr(building, field) == value for field, value in before.items()):
        return building  # nothing changed, so ``updated_at`` stays (STR-2)
    building.full_clean(validate_unique=False, validate_constraints=False)
    building.save(actor=actor)
    return building


__all__ = ["update_building"]
