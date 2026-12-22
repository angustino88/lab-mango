"""Compose graphic-only placement context through resource-owned public read facades."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from django.conf import settings
from django.core import signing
from django.db.models import Case, IntegerField, Q, QuerySet, Value, When

from core.labs.features.benches.public import (
    bench_mapping_list,
    bench_mapping_rows,
    bench_mapping_summary,
    get_bench_for_mapping,
)
from core.labs.features.equipment.public import (
    bench_equipment_categories,
    equipment_footprint,
    equipment_height_mm,
    equipment_mapping_rows,
    get_equipment_for_mapping,
    known_size_mm,
    model_dimensions_from_row,
    rack_compartment_surfaces_by_station,
    rack_mounted_rows,
    resolve_surfaces,
    shown_compartments,
    station_installed_totals,
)
from core.labs.features.licenses.public import active_license_assignment_mapping_rows, license_mapping_rows
from core.labs.features.locations.public import (
    get_room_for_mapping,
    get_station_for_mapping,
    room_mapping_rows,
    room_slot_mapping_rows,
    station_mapping_rows,
    station_slot_mapping_rows,
)
from core.labs.features.telemetry.public import current_conditions
from core.labs.features.visual_models.public import effective_visual_models, visual_render_assets

COLLECTIONS = (
    "rooms",
    "room_slots",
    "stations",
    "station_slots",
    "benches",
    "equipment",
    "licenses",
    "license_assignments",
)
DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100
_CURSOR_SALT = "labs.resource-mappings.cursor"


class MappingQueryError(ValueError):
    """A mapping cursor is malformed, expired, or bound to another collection/context."""


class MappingPageNotFound(LookupError):
    """The requested page of the bench mapping list is beyond the last page."""


def _root_resource(resource_type: str, resource_id: int) -> Any | None:
    selectors: dict[str, Callable[..., Any]] = {
        "rooms": get_room_for_mapping,
        "stations": get_station_for_mapping,
        "benches": get_bench_for_mapping,
        "equipment": get_equipment_for_mapping,
    }
    argument = {
        "rooms": "room_id",
        "stations": "station_id",
        "benches": "bench_id",
        "equipment": "equipment_id",
    }[resource_type]
    return selectors[resource_type](**{argument: resource_id})


def _materialize(
    queryset: QuerySet,
    collection: str,
    *,
    root_type: str,
    root_id: int,
    page_size: int,
    cursor: str | None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    total = queryset.count()
    direction = "next"
    anchor = None
    if cursor:
        try:
            payload = signing.loads(cursor, salt=_CURSOR_SALT, max_age=86400)
        except signing.BadSignature as exc:
            raise MappingQueryError("Invalid or expired cursor.") from exc
        if (
            payload.get("root_type") != root_type
            or payload.get("root_id") != root_id
            or payload.get("collection") != collection
            or payload.get("page_size") != page_size
            or payload.get("direction") not in {"next", "previous"}
            or type(payload.get("anchor")) is not int
        ):
            raise MappingQueryError("Cursor does not match this mapping request.")
        anchor = payload.get("anchor")
        direction = payload["direction"]
        if type(anchor) is not int or anchor < 1:
            raise MappingQueryError("Invalid cursor position.")

    pin_root = collection == root_type
    if pin_root:
        queryset = queryset.annotate(
            _mapping_root_order=Case(
                When(pk=root_id, then=Value(0)),
                default=Value(1),
                output_field=IntegerField(),
            )
        )

    if anchor is not None:
        if pin_root:
            anchor_row = queryset.filter(pk=anchor).values("_mapping_root_order").first()
            if anchor_row is None:
                raise MappingQueryError("Cursor position is no longer present.")
            anchor_root_order = anchor_row["_mapping_root_order"]
            if direction == "next":
                queryset = queryset.filter(
                    Q(_mapping_root_order__gt=anchor_root_order)
                    | Q(_mapping_root_order=anchor_root_order, pk__gt=anchor)
                )
            else:
                queryset = queryset.filter(
                    Q(_mapping_root_order__lt=anchor_root_order)
                    | Q(_mapping_root_order=anchor_root_order, pk__lt=anchor)
                )
        elif direction == "next":
            queryset = queryset.filter(pk__gt=anchor)
        else:
            queryset = queryset.filter(pk__lt=anchor)

    ordering: tuple[str, ...] = ("_mapping_root_order", "pk") if pin_root else ("pk",)
    if direction == "previous":
        ordering = tuple(f"-{field}" for field in ordering)
    rows = list(queryset.order_by(*ordering)[: page_size + 1])
    has_more = len(rows) > page_size
    rows = rows[:page_size]
    if direction == "previous":
        rows.reverse()

    def token(*, row: dict[str, Any], token_direction: str) -> str:
        return signing.dumps(
            {
                "root_type": root_type,
                "root_id": root_id,
                "collection": collection,
                "page_size": page_size,
                "anchor": row["id"],
                "direction": token_direction,
            },
            salt=_CURSOR_SALT,
        )

    has_previous = anchor is not None and (direction == "next" or has_more)
    has_next = has_more if direction == "next" else anchor is not None
    pagination = {
        "count": total,
        "page_size": page_size,
        "next_cursor": token(row=rows[-1], token_direction="next") if rows and has_next else None,
        "previous_cursor": token(row=rows[0], token_direction="previous") if rows and has_previous else None,
    }
    return rows, pagination


def _scope_querysets(*, root_type: str, root: dict[str, Any]) -> tuple[dict[str, QuerySet], dict[str, Any]]:
    room_ids: list[int] = []
    station_ids: list[int] = []
    bench_ids: list[int] = []
    equipment_ids: list[int] = []

    if root_type == "rooms":
        room_ids = [root["id"]]
    elif root_type == "stations":
        station_ids = [root["id"]]
        if root["room_id"] and get_room_for_mapping(room_id=root["room_id"]):
            room_ids = [root["room_id"]]
    elif root_type == "benches":
        bench_ids = [root["id"]]
        if root["setup_location_id"]:
            station = get_station_for_mapping(station_id=root["setup_location_id"])
            if station:
                station_ids = [station["id"]]
                if station["room_id"] and get_room_for_mapping(room_id=station["room_id"]):
                    room_ids = [station["room_id"]]
    else:
        equipment_ids = [root["id"]]
        equipment_rows = list(equipment_mapping_rows(equipment_ids=equipment_ids)[:1])
        if equipment_rows and equipment_rows[0]["mapping_bench_id"]:
            equipment_ids = []
            bench = get_bench_for_mapping(bench_id=equipment_rows[0]["mapping_bench_id"])
            if bench:
                bench_ids = [bench["id"]]
                if bench["setup_location_id"]:
                    station = get_station_for_mapping(station_id=bench["setup_location_id"])
                    if station:
                        station_ids = [station["id"]]
                        if station["room_id"] and get_room_for_mapping(room_id=station["room_id"]):
                            room_ids = [station["room_id"]]

    room_query = room_mapping_rows(room_ids=room_ids)
    room_slot_query = room_slot_mapping_rows(room_ids=room_ids)
    station_query = station_mapping_rows(station_ids=station_ids, room_ids=room_ids)
    station_slot_query = station_slot_mapping_rows(station_ids=station_ids, room_ids=room_ids)
    bench_query = bench_mapping_rows(bench_ids=bench_ids, station_ids=station_ids, room_ids=room_ids)
    equipment_query = equipment_mapping_rows(
        equipment_ids=equipment_ids,
        bench_ids=bench_ids,
        station_ids=station_ids,
        room_ids=room_ids,
    )
    license_assignment_query = active_license_assignment_mapping_rows(
        equipment_ids=equipment_ids,
        bench_ids=bench_ids,
        station_ids=station_ids,
        room_ids=room_ids,
    )
    license_ids = license_assignment_query.order_by().values("license_id")
    license_query = license_mapping_rows(license_ids=license_ids)

    sources = {
        "rooms": room_query,
        "room_slots": room_slot_query,
        "stations": station_query,
        "station_slots": station_slot_query,
        "benches": bench_query,
        "equipment": equipment_query,
        "licenses": license_query,
        "license_assignments": license_assignment_query,
    }
    ids = {"room_ids": room_ids, "station_ids": station_ids, "bench_ids": bench_ids, "equipment_ids": equipment_ids}
    return sources, ids


def get_resource_mapping(
    *,
    resource_type: str,
    resource_id: int,
    page_size: int = DEFAULT_PAGE_SIZE,
    cursors: dict[str, str | None] | None = None,
    floorplan_only: bool = False,
) -> dict[str, Any] | None:
    """Return one flat, independently cursor-paginated graphic placement projection."""
    root = _root_resource(resource_type, resource_id)
    if root is None:
        return None
    sources, ids = _scope_querysets(root_type=resource_type, root=root)
    data: dict[str, list[dict[str, Any]]] = {}
    pagination: dict[str, dict[str, Any]] = {}
    collections = (
        ("rooms", "room_slots", "stations", "station_slots", "benches", "equipment") if floorplan_only else COLLECTIONS
    )
    for collection in collections:
        rows, page_meta = _materialize(
            sources[collection],
            collection,
            root_type=resource_type,
            root_id=resource_id,
            page_size=page_size,
            cursor=(cursors or {}).get(collection),
        )
        data[collection] = [_shape_row(collection, row) for row in rows]
        pagination[collection] = page_meta
    # Dashboard readers see what stations contain and their live conditions, but not power and weight figures.
    model_ids = _attach_visual_models(data) | _attach_dcim(data, with_load=not floorplan_only)
    if resource_type == "rooms":
        data["visual_models"] = [dict(asset) for asset in visual_render_assets(model_ids)]

    return {"data": data, "meta": {"pagination": pagination}}


def list_bench_mappings(
    *,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
    state: str | None = None,
    q: str | None = None,
    room_id: int | None = None,
    station_id: int | None = None,
    bench_id: int | None = None,
    equipment_category_id: int | None = None,
) -> dict[str, Any]:
    """One page of benches with everything they are mapped to, in the flat collection shape of a mapping read.

    The page holds benches (ordered by SKU); the other collections hold only the rows those benches reference:
    their stations and occupied station slots, the stations' rooms and occupied room slots, the units placed on
    the benches and the licenses active on those units. ``summary`` counts the whole filtered set before ``state``
    narrows it, so the overview does not depend on the page.

    Query budget: summary 1, count 0 (from the summary), benches 1, then one query per related collection (7):
    fixed, whatever the page size.
    """
    scoped = bench_mapping_list(
        q=q, room_id=room_id, station_id=station_id, bench_id=bench_id, equipment_category_id=equipment_category_id
    )
    summary = bench_mapping_summary(scoped)
    count = summary[state] if state else summary["benches"]
    if state:
        scoped = scoped.filter(mapping_state=state)
    offset = (page - 1) * page_size
    if page > 1 and offset >= count:
        raise MappingPageNotFound(f"Page {page} is beyond the last page.")
    benches = list(
        scoped.values(
            "id",
            "uid",
            "sku",
            "name",
            "setup_location_id",
            "station_slot_id",
            "surface_width_mm",
            "surface_depth_mm",
            "shelf_count",
            "layout_version",
            "station_slot__width_mm",
            "station_slot__depth_mm",
            "station_slot__station_id",
            "rack_unit",
            "rack_unit_height",
            "rack_face",
        )[offset : offset + page_size]
    )
    bench_ids = [bench["id"] for bench in benches]
    # A bench in a rack with storage compartments has them as its tiers, as its layout endpoint reports.
    rack_tiers = rack_compartment_surfaces_by_station(
        {bench["station_slot__station_id"] for bench in benches if bench["station_slot__station_id"]}
    )
    # A tier that holds one category (a monitor carriage) is listed once the bench has a device of that category.
    categories = bench_equipment_categories(bench_ids) if rack_tiers else {}
    for bench in benches:
        tiers = rack_tiers.get(bench["station_slot__station_id"])
        bench["compartment_surfaces"] = (
            shown_compartments(tiers, categories.get(bench["id"], ())) if tiers else None
        )
    station_ids = sorted({bench["setup_location_id"] for bench in benches if bench["setup_location_id"]})
    station_slot_ids = [bench["station_slot_id"] for bench in benches if bench["station_slot_id"]]
    stations = list(station_mapping_rows(station_ids=station_ids)) if station_ids else []
    room_ids = sorted({station["room_id"] for station in stations if station["room_id"]})
    room_slot_ids = [station["slot_id"] for station in stations if station["slot_id"]]
    license_assignments = list(active_license_assignment_mapping_rows(bench_ids=bench_ids)) if bench_ids else []
    license_ids = sorted({row["license_id"] for row in license_assignments})
    rows: dict[str, list[Any]] = {
        "rooms": list(room_mapping_rows(room_ids=room_ids)),
        "room_slots": list(room_slot_mapping_rows(room_ids=room_ids).filter(pk__in=room_slot_ids))
        if room_slot_ids
        else [],
        "stations": stations,
        "station_slots": list(station_slot_mapping_rows(station_ids=station_ids).filter(pk__in=station_slot_ids))
        if station_slot_ids
        else [],
        "benches": benches,
        "equipment": list(equipment_mapping_rows(bench_ids=bench_ids)) if bench_ids else [],
        "licenses": list(license_mapping_rows(license_ids=license_ids)) if license_ids else [],
        "license_assignments": license_assignments,
    }
    data = {collection: [_shape_row(collection, row) for row in rows[collection]] for collection in COLLECTIONS}
    _attach_visual_models(data)
    _attach_dcim(data)
    return {"data": data, "count": count, "summary": summary}


def _attach_visual_models(data: dict[str, list[dict[str, Any]]]) -> set[int]:
    """Add the effective model ID and collect the assets used by this page."""
    model_ids: set[int] = set()
    for collection in ("stations", "benches", "equipment"):
        shown = effective_visual_models(collection, [row["id"] for row in data[collection]])
        for row in data[collection]:
            asset_id = shown.get(row["id"])
            row["visual_model_id"] = asset_id
            if asset_id is not None:
                model_ids.add(asset_id)
    return model_ids


def _conditions(value) -> dict[str, Any] | None:
    if value is None:
        return None
    return {
        "temperature_c": value.temperature_c,
        "humidity_percent": value.humidity_percent,
        "power_w": value.power_w,
        "observed_at": value.observed_at,
        "channel_count": value.channel_count,
    }


def _attach_dcim(data: dict[str, list[dict[str, Any]]], *, with_load: bool = True) -> set[int]:
    """Live conditions per room and station, and installed load and rack contents per station.

    Returns the 3D models of the rack items, so a room read can send their assets. Without ``with_load`` the
    rated power of rack items is null and the installed power and weight totals are left out.
    Fixed cost: telemetry rollup (2-6 queries) plus three equipment queries, whatever the page size.
    """
    station_ids = [row["id"] for row in data["stations"]]
    conditions = current_conditions(room_ids=[row["id"] for row in data["rooms"]], station_ids=station_ids)
    for row in data["rooms"]:
        row["conditions"] = _conditions(conditions["rooms"].get(row["id"]))
    if not station_ids:
        return set()
    installed = station_installed_totals(station_ids=station_ids, include_storage_units=True)
    rack_items: dict[int, list[dict[str, Any]]] = {}
    mounted = list(rack_mounted_rows(station_ids=station_ids))
    item_models = effective_visual_models("equipment", [item["equipment_id"] for item in mounted])
    for item in mounted:
        rack_items.setdefault(item["station_id"], []).append(
            {
                "equipment_id": item["equipment_id"],
                "sku": item["equipment__sku"],
                "name": item["equipment__name"],
                "category": item["equipment__kind__category__name"],
                "power_draw_w": item["equipment__power_draw_w"] if with_load else None,
                "rack_unit": item["rack_unit"],
                "rack_unit_height": item["rack_unit_height"],
                "rack_face": item["rack_face"],
                "mount_type": item["rack_mount_type"] or "rails",
                "zero_u_side": item["rack_zero_u_side"] or None,
                "depth_mm": item["rack_depth_mm"],
                "size_mm": known_size_mm(
                    item["equipment__dimensions"], model_dimensions_from_row(item, "equipment__product_model__")
                ),
                "shelf_offset_mm": item["rack_shelf_offset_mm"],
                "visual_model_id": item_models.get(item["equipment_id"]),
            }
        )
    shelf_units: dict[int, list[tuple[int, int]]] = {}
    for bench in data.get("benches", []):
        if bench.get("rack") and bench["setup_location_id"] is not None:
            shelf_units.setdefault(bench["setup_location_id"], []).append(
                (bench["rack"]["rack_unit"], bench["rack"]["rack_unit_height"])
            )
    for row in data["stations"]:
        totals = installed.get(row["id"], {})
        items = rack_items.get(row["id"], [])
        row["conditions"] = _conditions(conditions["stations"].get(row["id"]))
        row["capacity"].update(
            installed_units=totals.get("units", 0),
            # Units taken by mounted equipment and rack shelves (benches with a unit position) loaded on this page.
            # A unit used on both faces counts once; 0U units sit in side channels and use none.
            rack_units_used=_units_used(
                [(item["rack_unit"], item["rack_unit_height"]) for item in items if item["mount_type"] != "zero_u"]
                + shelf_units.get(row["id"], [])
            ),
        )
        if with_load:
            row["capacity"].update(
                power_installed_w=round(totals.get("power_w", 0.0), 1),
                load_installed_kg=round(totals.get("weight_kg", 0.0), 2),
            )
        row["rack"] = items
        row["storage_items_count"] = int(totals.get("storage_units", 0))
    return {model_id for model_id in item_models.values() if model_id is not None}


def _units_used(spans: list[tuple[int, int]]) -> int:
    return len({unit for bottom, height in spans for unit in range(bottom, bottom + height)})


def _station_placement(placement: dict[str, Any] | None) -> dict[str, Any] | None:
    if placement is None:
        return None
    return {
        "station_id": placement["station_id"],
        "compartment_id": placement["compartment_id"] or None,
        "position": (
            {key: placement[key] for key in ("x_mm", "y_mm", "rotation_deg")}
            if placement["x_mm"] is not None
            else None
        ),
    }


def _shape_row(collection: str, row: Any) -> dict[str, Any]:
    if collection == "rooms":
        return {
            key: row[key]
            for key in (
                "id",
                "uid",
                "sku",
                "name",
                "layout_rows",
                "layout_columns",
                "length_m",
                "width_m",
                "usable_height_m",
                "floor_load_kn_m2",
                "geometry",
                "floor_tiles",
            )
        }
    if collection == "room_slots":
        return {
            key: row[key]
            for key in (
                "id",
                "room_id",
                "row_index",
                "col_index",
                "slot_code",
                "x_mm",
                "y_mm",
                "width_mm",
                "depth_mm",
                "orientation_degrees",
                "slot_type",
                "status",
                "reserved_for",
                "reserved_until_date",
            )
        }
    if collection == "stations":
        shaped = {key: row[key] for key in ("id", "uid", "sku", "name", "room_id", "slot_id")}
        shaped["type"] = (
            {
                "id": row["type_id"],
                "name": row["type__name"],
                "kind": row["type__kind"],
                "default_rack_units": row["type__default_rack_units"],
            }
            if row["type_id"] is not None
            else None
        )
        shaped["layout"] = {
            key: row[key] for key in ("width_mm", "depth_mm", "height_mm", "orientation_degrees")
        }
        shaped["capacity"] = {
            key: row[key]
            for key in (
                "bench_capacity", "rack_units", "power_capacity_w", "power_reserved_w", "max_load_kg",
                "network_port_capacity",
            )
        }
        return shaped
    if collection == "station_slots":
        return {key: row[key] for key in ("id", "station_id", "position_index", "slot_code", "label", "width_mm")}
    if collection == "benches":
        return {
            **{
                key: row[key]
                for key in ("id", "uid", "sku", "name", "setup_location_id", "station_slot_id", "layout_version")
            },
            "surfaces": row.get("compartment_surfaces")
            or [
                {**surface, "compartment_id": None, "holds": None, "mount_visual_model_id": None}
                for surface in resolve_surfaces(
                    row["surface_width_mm"],
                    row["surface_depth_mm"],
                    row["shelf_count"],
                    row["station_slot__width_mm"],
                    row["station_slot__depth_mm"],
                    default_mm=settings.BENCH_SURFACE_DEFAULT_MM,
                )
            ],
            # A bench at a rack station is a shelf at this unit range; None when no position is set.
            "rack": (
                {
                    "rack_unit": row["rack_unit"],
                    "rack_unit_height": row["rack_unit_height"],
                    "rack_face": row["rack_face"],
                }
                if row.get("rack_unit") is not None
                else None
            ),
        }
    if collection == "equipment":
        model_size = model_dimensions_from_row(row)
        return {
            "id": row["id"],
            "uid": row["uid"],
            "sku": row["sku"],
            "name": row["name"],
            "category": {"id": row["kind__category_id"], "name": row["kind__category__name"]},
            "product_model": (
                {"id": row["product_model_id"], "name": " ".join(filter(None, [
                    row["product_model__manufacturer__name"], row["product_model__name"],
                ]))}
                if row["product_model_id"] is not None else None
            ),
            "footprint_mm": equipment_footprint(row["dimensions"], row["kind__category__name"], model_size),
            "height_mm": equipment_height_mm(row["dimensions"], row["kind__category__name"], model_size),
            "bench_id": row["mapping_bench_id"],
            "bench_assignment": (
                {
                    "id": row["mapping_assignment_id"],
                    "layout": row["mapping_layout"],
                    "role": row["mapping_role"],
                    "position": row["mapping_position"],
                    "is_monitored": row["mapping_monitor"],
                    "assigned_at": row["mapping_assigned_at"],
                }
                if row["mapping_assignment_id"] is not None
                else None
            ),
            "station_placement": _station_placement(row["mapping_station_placement"]),
        }
    if collection == "licenses":
        return {
            "id": row["id"],
            "uid": row["uid"],
            "sku": row["sku"],
            "name": row["name"],
            "category": {"id": row["category_id"], "name": row["category__name"]},
        }
    return {key: row[key] for key in ("id", "equipment_id", "license_id", "assigned_at")}
