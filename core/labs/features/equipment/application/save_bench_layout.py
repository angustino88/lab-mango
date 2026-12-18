"""Atomically replace the manual positions of one bench's current placement rows."""

import logging
from functools import partial

from django.contrib.contenttypes.models import ContentType
from django.db import transaction

from core.common.domain.errors import ValidationFailed, VersionConflict
from core.labs.models import Bench, EquipmentAssignment, ResourceChangeLog
from core.websocket.publish_service import publish_dashboard_status_update

from ..contracts import SaveBenchLayoutInput
from ..queries.bench_layout import (
    LAYOUT_COLUMNS,
    MAX_LAYOUT_ITEMS,
    POSITION_FIELDS,
    LayoutState,
    latest_layout_change,
    load_layout_state,
    surface_at,
)
from ..surface_geometry import compartment_accepts, fits_surface

logger = logging.getLogger(__name__)


def _positions(command: SaveBenchLayoutInput, state: LayoutState) -> dict:
    if len(command.items) > MAX_LAYOUT_ITEMS:
        raise ValidationFailed("At most 200 devices may be submitted.", code="max_items")
    items = {item["equipment_id"]: item for item in state.items}
    positions = {}
    for index, requested in enumerate(command.items):
        device_id = requested["equipment_id"]
        path = f"items[{index}]"
        if device_id in positions:
            raise ValidationFailed(
                "A device occurs twice.", code="duplicate_item", details={path: "Duplicate device."}
            )
        current = items.get(device_id)
        if current is None:
            raise ValidationFailed(
                "Device is not on this bench.", code="not_on_bench", details={path: "Unknown device."}
            )
        if requested["assignment_id"] != current["assignment_id"]:
            raise VersionConflict()
        position = requested["position"]
        if position is not None:
            surface = surface_at(state.surfaces, position["level"])
            if surface is not None and not compartment_accepts(surface, current["category"]):
                raise ValidationFailed(
                    f"{surface['name']} holds only {surface['holds']} equipment.",
                    code="wrong_tier",
                    details={f"{path}.position": f"Only {surface['holds']} equipment can go on this tier."},
                )
            if surface is None or not fits_surface(surface, current["footprint_mm"], position):
                raise ValidationFailed(
                    "Device is outside the surface.",
                    code="out_of_bounds",
                    details={f"{path}.position": "The rotated footprint must fit on the selected surface."},
                )
        positions[device_id] = position
    return positions


@transaction.atomic
def save_bench_layout(command: SaveBenchLayoutInput, *, actor) -> dict:
    state = load_layout_state(command.bench_id, for_update=True)
    bench = state.bench
    if command.version != bench.layout_version or command.revision != state.revision():
        logger.info(
            "bench_layout_conflict",
            extra={"bench_id": bench.pk, "client_version": command.version, "server_version": bench.layout_version},
        )
        raise VersionConflict()
    positions = _positions(command, state)
    changed = []
    before, after = {}, {}
    for row, item in zip(state.assignments, state.items, strict=True):
        position = positions.get(row.equipment_id)
        if item["position"] == position:
            continue
        before[str(row.equipment_id)] = item["position"]
        after[str(row.equipment_id)] = position
        for key, column in zip(POSITION_FIELDS, LAYOUT_COLUMNS, strict=True):
            setattr(row, column, position[key] if position is not None else (0 if key == "rotation_deg" else None))
        changed.append(row)
        item["position"] = position
        item["is_out_of_bounds"] = False
    if not changed:
        return state.representation(latest_layout_change(bench))

    EquipmentAssignment.all_placements.bulk_update(changed, LAYOUT_COLUMNS)
    bench.layout_version += 1
    Bench.objects.filter(pk=bench.pk).update(layout_version=bench.layout_version)
    change = ResourceChangeLog(
        resource_content_type=ContentType.objects.get_for_model(bench),
        resource_object_id=str(bench.pk),
        action=ResourceChangeLog.Action.UPDATE,
        field_name="layout",
        old_value=before,
        new_value=after,
        metadata={"version": bench.layout_version},
    )
    change.save(actor=actor)
    transaction.on_commit(
        partial(
            publish_dashboard_status_update,
            "bench_layout_updated",
            {"bench_id": bench.pk, "version": bench.layout_version},
        ),
        robust=True,
    )
    logger.info(
        "bench_layout_saved",
        extra={
            "bench_id": bench.pk,
            "version": bench.layout_version,
            "changed_count": len(changed),
            "actor_id": getattr(actor, "pk", None),
        },
    )
    return state.representation(change)
