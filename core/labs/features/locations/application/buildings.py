"""Where a building stands: its map coordinates, time zone and address. Buildings are created by the catalog import."""

from decimal import Decimal
from typing import Any

from django.contrib.contenttypes.models import ContentType

from core.common.db.transactions import apply_fields, atomic_command
from core.labs.features.locations.exceptions import LocationConflict
from core.labs.models import Building, ResourceChangeLog

BUILDING_WRITE_FIELDS = ("address", "timezone", "latitude", "longitude")
_COORDINATE_STEP = Decimal("0.000001")  # about 0.1 m, the columns' precision


@atomic_command(LocationConflict, constraints=())
def update_building(*, building_id: int, actor: Any, **data: Any) -> Building:
    """Set the given fields; ``coordinates`` is ``{"latitude", "longitude"}`` or None to take it off the map.

    Race guard: the building row lock; the pair and its range are also a database check
    (``building_coordinates_valid``). Idempotent: it sets a target state, so a repeat changes nothing
    and logs nothing. Every change is kept in ``ResourceChangeLog``.
    """
    building = Building.objects.select_for_update().get(pk=building_id)
    if "coordinates" in data:
        point = data.pop("coordinates")
        for axis in ("latitude", "longitude"):
            data[axis] = None if point is None else Decimal(str(point[axis])).quantize(_COORDINATE_STEP)
    if data.get("timezone", "") is None:
        data["timezone"] = ""
    before = _location(building)
    apply_fields(building, data, BUILDING_WRITE_FIELDS)
    after = _location(building)
    changed = [field for field in after if after[field] != before[field]]
    if not changed:
        return building  # so ``updated_at`` stays (STR-2)
    building.full_clean(validate_unique=False, validate_constraints=False)
    building.save(actor=actor)
    if getattr(actor, "is_authenticated", False):
        ResourceChangeLog(
            resource_content_type=ContentType.objects.get_for_model(building),
            resource_object_id=str(building.pk),
            action=ResourceChangeLog.Action.UPDATE,
            field_name="location",
            old_value={field: before[field] for field in changed},
            new_value={field: after[field] for field in changed},
        ).save(actor=actor)
    return building


def _location(building: Building) -> dict[str, str | None]:
    """The writable fields as the change log stores them."""
    values = {field: getattr(building, field) for field in BUILDING_WRITE_FIELDS}
    return {field: str(value) if isinstance(value, Decimal) else value for field, value in values.items()}


__all__ = ["update_building"]
