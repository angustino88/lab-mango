"""Atomically replace the compartment & surface positions of a storage station's active equipment."""

from __future__ import annotations

import logging
from functools import partial
from typing import Any

from django.contrib.contenttypes.models import ContentType
from django.db import transaction

from core.common.domain.errors import ValidationFailed, VersionConflict
from core.labs.models import EquipmentAssignment, ResourceChangeLog, Station
from core.websocket.publish_service import publish_dashboard_status_update

from ..contracts import SaveStationStorageLayoutInput
from ..queries.station_storage_layout import (
    MAX_STORAGE_LAYOUT_ITEMS,
    STORAGE_LAYOUT_COLUMNS,
    StationStorageLayoutState,
    latest_storage_layout_change,
    load_station_storage_state,
)
from ..surface_geometry import compartment_accepts, fits_surface

logger = logging.getLogger(__name__)


def _validate_items(
    command: SaveStationStorageLayoutInput, state: StationStorageLayoutState
) -> dict[int, tuple[str | None, dict[str, int] | None]]:
    if len(command.items) > MAX_STORAGE_LAYOUT_ITEMS:
        raise ValidationFailed("At most 200 devices may be submitted.", code="max_items")
    current_by_id = {item["equipment_id"]: item for item in state.items}
    compartments_by_id = {comp["id"]: comp for comp in state.compartments}
    targets: dict[int, tuple[str | None, dict[str, int] | None]] = {}

    for index, requested in enumerate(command.items):
        device_id = requested["equipment_id"]
        path = f"items[{index}]"
        if device_id in targets:
            raise ValidationFailed(
                "A device occurs twice.", code="duplicate_item", details={path: "Duplicate device."}
            )
        current = current_by_id.get(device_id)
        if current is None:
            raise ValidationFailed(
                "Device is not placed in this storage station.",
                code="not_in_station",
                details={path: "Unknown device."},
            )
        if requested["assignment_id"] != current["assignment_id"]:
            raise VersionConflict()

        compartment_id = requested.get("compartment_id") or None
        position = requested.get("position")
        if position is not None and compartment_id is None:
            raise ValidationFailed(
                "Select a compartment before setting coordinates.",
                code="compartment_required",
                details={f"{path}.compartment_id": "A compartment is required when position is set."},
            )
        if compartment_id is not None:
            compartment = compartments_by_id.get(compartment_id)
            if compartment is None:
                raise ValidationFailed(
                    "Unknown compartment for this storage station.",
                    code="invalid_compartment",
                    details={f"{path}.compartment_id": f"Unknown compartment '{compartment_id}'."},
                )
            if not compartment_accepts(compartment, current["category"]):
                raise ValidationFailed(
                    f"{compartment['label']} holds only {compartment['holds']} equipment.",
                    code="wrong_compartment",
                    details={f"{path}.compartment_id": f"Only {compartment['holds']} equipment can go here."},
                )
            if position is not None and not fits_surface(compartment, current["footprint_mm"], position):
                raise ValidationFailed(
                    "Device is outside the compartment surface.",
                    code="out_of_bounds",
                    details={f"{path}.position": "The rotated footprint must fit inside the selected compartment."},
                )
        targets[device_id] = (compartment_id, position)
    return targets


@transaction.atomic
def save_station_storage_layout(command: SaveStationStorageLayoutInput, *, actor: Any) -> dict[str, Any]:
    """Save compartment assignments and 2D positions for equipment in a storage station.

    Race guard: locks ``Station`` then its active ``EquipmentAssignment`` rows in PK order
    (never locking ``Equipment``), paired with optimistic ``storage_layout_version`` + ``revision``
    checks. Idempotent: identical target state does not bump version or add an audit row (WRT-5).
    """
    state = load_station_storage_state(command.station_id, for_update=True)
    station = state.station
    if command.version != station.storage_layout_version or command.revision != state.revision():
        logger.info(
            "station_storage_layout_conflict",
            extra={
                "station_id": station.pk,
                "client_version": command.version,
                "server_version": station.storage_layout_version,
            },
        )
        raise VersionConflict()

    targets = _validate_items(command, state)
    changed: list[EquipmentAssignment] = []
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}

    for row, item in zip(state.assignments, state.items, strict=True):
        compartment_id, position = targets.get(row.equipment_id, (None, None))
        prev_value = {"compartment_id": item["compartment_id"], "position": item["position"]}
        next_value = {"compartment_id": compartment_id, "position": position}
        if prev_value == next_value:
            continue
        before[str(row.equipment_id)] = prev_value
        after[str(row.equipment_id)] = next_value
        row.storage_compartment = compartment_id or ""
        row.layout_x_mm = position["x_mm"] if position is not None else None
        row.layout_y_mm = position["y_mm"] if position is not None else None
        row.layout_level = None
        row.layout_rotation_deg = position["rotation_deg"] if position is not None else 0
        changed.append(row)
        item["compartment_id"] = compartment_id
        item["position"] = position
        item["is_out_of_bounds"] = False

    if not changed:
        return state.representation(latest_storage_layout_change(station))

    EquipmentAssignment.all_placements.bulk_update(changed, STORAGE_LAYOUT_COLUMNS)
    station.storage_layout_version += 1
    Station.objects.filter(pk=station.pk).update(storage_layout_version=station.storage_layout_version)
    change = ResourceChangeLog(
        resource_content_type=ContentType.objects.get_for_model(station),
        resource_object_id=str(station.pk),
        action=ResourceChangeLog.Action.UPDATE,
        field_name="storage_layout",
        old_value=before,
        new_value=after,
        metadata={"version": station.storage_layout_version},
    )
    change.save(actor=actor)
    transaction.on_commit(
        partial(
            publish_dashboard_status_update,
            "station_storage_layout_updated",
            {"station_id": station.pk, "version": station.storage_layout_version},
        ),
        robust=True,
    )
    logger.info(
        "station_storage_layout_saved",
        extra={
            "station_id": station.pk,
            "version": station.storage_layout_version,
            "changed_count": len(changed),
            "actor_id": getattr(actor, "pk", None),
        },
    )
    return state.representation(change)
