"""The active physical layout and the edit token for one bench."""

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from django.conf import settings
from django.contrib.contenttypes.models import ContentType

from core.common.domain.errors import NotFound, ValidationFailed
from core.labs.models import Bench, EquipmentAssignment, ResourceChangeLog, Station, VisualModelAsset
from core.labs.models.resource.location.station import StationKind

from ..surface_geometry import (
    bench_layout_warnings,
    compartment_accepts,
    compartment_surfaces,
    dimensions_source,
    equipment_footprint,
    equipment_height_mm,
    fits_surface,
    model_dimensions,
    resolve_surfaces,
    shown_compartments,
)
from .station_storage_layout import resolve_station_storage_spec

MAX_LAYOUT_ITEMS = 200
POSITION_FIELDS = ("x_mm", "y_mm", "level", "rotation_deg")
LAYOUT_COLUMNS = tuple(f"layout_{key}" for key in POSITION_FIELDS)


@dataclass
class LayoutState:
    bench: Bench
    surfaces: list
    assignments: list[EquipmentAssignment]
    items: list[dict[str, Any]]

    def revision(self) -> str:
        # A unit returning to this bench has a new assignment ID even when the version is unchanged.
        state = [self.bench.pk, self.bench.layout_version, self.surfaces, self.items]
        encoded = json.dumps(state, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(encoded).hexdigest()

    def representation(self, change: ResourceChangeLog | None) -> dict:
        creator = change.creator if change is not None else None
        return {
            "bench_id": self.bench.pk,
            "version": self.bench.layout_version,
            "revision": self.revision(),
            "surfaces": self.surfaces,
            "items": self.items,
            "warnings": bench_layout_warnings(self.items, self.surfaces),
            "updated_at": change.created if change else None,
            "updated_by": (
                {"id": creator.pk, "name": creator.display_name or creator.name or creator.username}
                if creator is not None
                else None
            ),
        }


def latest_layout_change(bench: Bench) -> ResourceChangeLog | None:
    if bench.layout_version == 0:
        return None
    return (
        ResourceChangeLog.objects.filter(
            resource_content_type=ContentType.objects.get_for_model(bench),
            resource_object_id=str(bench.pk),
            field_name="layout",
            metadata__version=bench.layout_version,
        )
        .select_related("creator")
        .first()
    )


def _category(equipment) -> str | None:
    kind = equipment.kind if equipment.kind_id else None
    return kind.category.name if kind and kind.category_id else None


def surface_at(surfaces: list[dict], level: int) -> dict | None:
    """The tier at a level. Levels follow the rack's compartment order, so a hidden tier leaves a gap."""
    return next((surface for surface in surfaces if surface["level"] == level), None)


def rack_compartment_surfaces(station, categories=()) -> list[dict]:
    """A bench in a rack whose model declares storage compartments uses them as its tiers, like storage does.

    A compartment that holds one category (a monitor carriage) is a tier only once the bench has a device of that
    category; ``categories`` are the bench's device categories.
    """
    # Levels are numbered over every compartment first, so hiding one never moves a saved placement.
    return shown_compartments(_rack_tiers(station), categories)


def _rack_tiers(station) -> list[dict]:
    """Every compartment of the rack's model as a tier, including those that hold one category."""
    if (
        station is None
        or station.deleted_at is not None
        or not station.type_id
        or station.type.kind != StationKind.RACK
    ):
        return []
    _, source, spec = resolve_station_storage_spec(station)
    if source != "visual_model":
        return []
    compartments = spec.get("compartments", [])
    keys = {compartment["mount_model"] for compartment in compartments if compartment.get("mount_model")}
    mount_models = (
        dict(VisualModelAsset.objects.filter(reference_key__in=keys).values_list("reference_key", "pk")) if keys else {}
    )
    return compartment_surfaces(compartments, mount_models)


def rack_compartment_surfaces_by_station(station_ids) -> dict[int, list[dict]]:
    """Compartment tiers of every rack among these stations, in two queries, for read models listing many benches.

    Tiers that hold one category are included: filter each bench's with ``shown_compartments`` and its categories.
    """
    stations = Station.objects.filter(pk__in=station_ids, type__kind=StationKind.RACK).select_related(
        "type__visual_model", "visual_model"
    )
    return {station.pk: surfaces for station in stations if (surfaces := _rack_tiers(station))}


def bench_equipment_categories(bench_ids) -> dict[int, set[str | None]]:
    """The equipment categories on each of these benches (current placements), in one query."""
    categories: dict[int, set[str | None]] = {}
    rows = EquipmentAssignment.objects.filter(
        bench_id__in=bench_ids, unassigned_at__isnull=True, equipment__deleted_at__isnull=True
    ).values_list("bench_id", "equipment__kind__category__name")
    for bench_id, category in rows:
        categories.setdefault(bench_id, set()).add(category)
    return categories


def load_layout_state(bench_id: int, *, for_update: bool = False) -> LayoutState:
    benches = Bench.objects.select_related(
        "station_slot__station__type__visual_model", "station_slot__station__visual_model"
    )
    assignments = EquipmentAssignment.objects.select_related(
        "equipment__kind__category", "equipment__product_model"
    ).filter(
        bench_id=bench_id,
        unassigned_at__isnull=True,
        equipment__deleted_at__isnull=True,
    )
    if for_update:
        # Placement commands acquire Equipment before Bench. Never lock Equipment through the join.
        benches = benches.select_for_update(of=("self",))
        assignments = assignments.select_for_update(of=("self",))
    bench = benches.filter(pk=bench_id, deleted_at__isnull=True).first()
    if bench is None:
        raise NotFound()
    rows = list(assignments.order_by("pk")[: MAX_LAYOUT_ITEMS + 1])
    if len(rows) > MAX_LAYOUT_ITEMS:
        raise ValidationFailed("This bench exceeds the 200-device layout limit.", code="max_items")
    slot = bench.station_slot
    categories = {_category(row.equipment) for row in rows}
    surfaces = rack_compartment_surfaces(slot.station if slot else None, categories) or resolve_surfaces(
        bench.surface_width_mm,
        bench.surface_depth_mm,
        bench.shelf_count,
        slot.width_mm if slot else None,
        slot.depth_mm if slot else None,
        default_mm=settings.BENCH_SURFACE_DEFAULT_MM,
    )
    for surface in surfaces:
        surface.setdefault("compartment_id", None)
        surface.setdefault("holds", None)
        surface.setdefault("clear_height_mm", None)
        surface.setdefault("mount_visual_model_id", None)
    rows.sort(key=lambda row: (row.position, row.equipment_id))
    items = []
    for row in rows:
        category = _category(row.equipment)
        model = model_dimensions(row.equipment.product_model)
        footprint = equipment_footprint(row.equipment.dimensions, category, model)
        position = (
            {key: getattr(row, f"layout_{key}") for key in POSITION_FIELDS} if row.layout_x_mm is not None else None
        )
        surface = surface_at(surfaces, position["level"]) if position else None
        out_of_bounds = bool(
            position
            and (
                surface is None
                or not fits_surface(surface, footprint, position)
                or not compartment_accepts(surface, category)
            )
        )
        items.append(
            {
                "equipment_id": row.equipment_id,
                "assignment_id": row.pk,
                "category": category,
                "footprint_mm": footprint,
                "height_mm": equipment_height_mm(row.equipment.dimensions, category, model),
                "dimensions_source": dimensions_source(row.equipment.dimensions, category, model),
                "position": position,
                "is_out_of_bounds": out_of_bounds,
            }
        )
    return LayoutState(bench, surfaces, rows, items)


def get_bench_layout(*, bench_id: int) -> dict:
    state = load_layout_state(bench_id)
    return state.representation(latest_layout_change(state.bench))
