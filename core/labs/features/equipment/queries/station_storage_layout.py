"""Read-only state and edit token for a storage station's interactive 3D layout."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from django.contrib.contenttypes.models import ContentType

from core.common.domain.errors import NotFound, ValidationFailed
from core.labs.features.visual_models.public import (
    effective_visual_models,
    fallback_storage_spec,
    validate_storage_spec,
    visual_render_assets,
)
from core.labs.models import EquipmentAssignment, ResourceChangeLog, Station

from ..surface_geometry import (
    dimensions_source,
    equipment_footprint,
    equipment_height_mm,
    fits_surface,
    model_dimensions,
    shown_compartments,
    storage_layout_warnings,
)

MAX_STORAGE_LAYOUT_ITEMS = 200
STORAGE_POSITION_FIELDS = ("x_mm", "y_mm", "rotation_deg")
STORAGE_LAYOUT_COLUMNS = ("storage_compartment", "layout_x_mm", "layout_y_mm", "layout_level", "layout_rotation_deg")


@dataclass
class StationStorageLayoutState:
    station: Station
    visual_model_id: int | None
    spec_source: str
    compartments: list[dict[str, Any]]
    actuators: list[dict[str, Any]]
    assignments: list[EquipmentAssignment]
    items: list[dict[str, Any]]
    visual_models: list[dict[str, Any]]

    def revision(self) -> str:
        # Include assignment IDs so a returning device invalidates stale edit tokens even if version is unchanged.
        fingerprint = [
            self.station.pk,
            self.station.storage_layout_version,
            self.visual_model_id,
            self.compartments,
            [
                {
                    "equipment_id": item["equipment_id"],
                    "assignment_id": item["assignment_id"],
                    "compartment_id": item["compartment_id"],
                    "position": item["position"],
                }
                for item in self.items
            ],
        ]
        encoded = json.dumps(fingerprint, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(encoded).hexdigest()

    def representation(self, change: ResourceChangeLog | None) -> dict[str, Any]:
        creator = change.creator if change is not None else None
        compartments_by_id = {comp["id"]: comp for comp in self.compartments}
        return {
            "station_id": self.station.pk,
            "version": self.station.storage_layout_version,
            "revision": self.revision(),
            "visual_model_id": self.visual_model_id,
            "spec_source": self.spec_source,
            "compartments": self.compartments,
            "actuators": self.actuators,
            "items": self.items,
            "visual_models": self.visual_models,
            "warnings": storage_layout_warnings(self.items, compartments_by_id),
            "updated_at": change.created if change else None,
            "updated_by": (
                {"id": creator.pk, "name": creator.display_name or creator.name or creator.username}
                if creator is not None
                else None
            ),
        }


def resolve_station_storage_spec(station: Station) -> tuple[int | None, str, dict[str, Any]]:
    """Resolve the station's effective visual model and storage_spec (or schematic fallback)."""
    asset = station.visual_model or (station.type.visual_model if station.type_id and station.type else None)
    visual_model_id = asset.pk if asset is not None else None
    if asset is not None and asset.storage_spec:
        spec = validate_storage_spec(asset.storage_spec)
        if spec:
            return visual_model_id, "visual_model", spec
    fallback = fallback_storage_spec(
        width_mm=station.width_mm,
        depth_mm=station.depth_mm,
        height_mm=station.height_mm,
    )
    return visual_model_id, "fallback", fallback


def latest_storage_layout_change(station: Station) -> ResourceChangeLog | None:
    if station.storage_layout_version == 0:
        return None
    return (
        ResourceChangeLog.objects.filter(
            resource_content_type=ContentType.objects.get_for_model(station),
            resource_object_id=str(station.pk),
            field_name="storage_layout",
            metadata__version=station.storage_layout_version,
        )
        .select_related("creator")
        .first()
    )


def load_station_storage_state(station_id: int, *, for_update: bool = False) -> StationStorageLayoutState:
    stations = Station.objects.select_related("type", "visual_model", "type__visual_model")
    assignments = EquipmentAssignment.all_placements.select_related(
        "equipment",
        "equipment__kind__category",
        "equipment__product_model",
    ).filter(
        station_id=station_id,
        unassigned_at__isnull=True,
        rack_unit__isnull=True,
        equipment__deleted_at__isnull=True,
    )
    if for_update:
        # Lock order: Station -> EquipmentAssignment (never lock Equipment through the join, matching place_equipment).
        stations = stations.select_for_update(of=("self",))
        assignments = assignments.select_for_update(of=("self",))

    station = stations.filter(pk=station_id, deleted_at__isnull=True).first()
    if station is None:
        raise NotFound()

    rows = list(assignments.order_by("pk")[: MAX_STORAGE_LAYOUT_ITEMS + 1])
    if len(rows) > MAX_STORAGE_LAYOUT_ITEMS:
        raise ValidationFailed("This station exceeds the 200-device storage layout limit.", code="max_items")

    visual_model_id, spec_source, spec = resolve_station_storage_spec(station)
    compartments = spec.get("compartments", [])
    actuators = spec.get("actuators", [])
    compartments_by_id = {comp["id"]: comp for comp in compartments}

    equipment_ids = [row.equipment_id for row in rows]
    resolved_models = effective_visual_models("equipment", equipment_ids) if equipment_ids else {}
    model_ids: set[int] = {mid for mid in resolved_models.values() if mid is not None}
    if visual_model_id is not None:
        model_ids.add(visual_model_id)
    visual_models = [dict(asset) for asset in visual_render_assets(model_ids)]

    rows.sort(key=lambda row: (row.storage_compartment or "\xff", row.equipment_id))
    items: list[dict[str, Any]] = []
    for row in rows:
        equipment = row.equipment
        category = equipment.kind.category.name if equipment.kind_id and equipment.kind.category_id else None
        model = model_dimensions(equipment.product_model)
        footprint = equipment_footprint(equipment.dimensions, category, model)
        height_mm = equipment_height_mm(equipment.dimensions, category, model)
        compartment_id = row.storage_compartment or None
        position = (
            {
                "x_mm": row.layout_x_mm,
                "y_mm": row.layout_y_mm,
                "rotation_deg": row.layout_rotation_deg,
            }
            if row.layout_x_mm is not None and row.layout_y_mm is not None
            else None
        )
        comp = compartments_by_id.get(compartment_id) if compartment_id else None
        out_of_bounds = bool(
            (compartment_id is not None and comp is None)
            or (position is not None and comp is not None and not fits_surface(comp, footprint, position))
        )
        category_name = equipment.kind.category.name if equipment.kind_id and equipment.kind.category_id else None
        items.append(
            {
                "equipment_id": row.equipment_id,
                "assignment_id": row.pk,
                "sku": equipment.sku,
                "name": equipment.name or "",
                "category": category_name,
                "visual_model_id": resolved_models.get(row.equipment_id),
                "compartment_id": compartment_id,
                "footprint_mm": footprint,
                "height_mm": height_mm,
                "dimensions_source": dimensions_source(equipment.dimensions, category, model),
                "position": position,
                "is_out_of_bounds": out_of_bounds,
            }
        )
    # A compartment that holds one category (a monitor carriage) is listed once a device of that category is here.
    compartments = shown_compartments(compartments, (item["category"] for item in items))
    return StationStorageLayoutState(
        station, visual_model_id, spec_source, compartments, actuators, rows, items, visual_models
    )


def get_station_storage_layout(*, station_id: int) -> dict[str, Any]:
    state = load_station_storage_state(station_id)
    return state.representation(latest_storage_layout_change(state.station))
