"""Find rack stations that cannot behave as racks, and optionally repair them.

A rack-kind station (its type's ``kind`` is ``rack``) needs a rack height (``rack_units``) and a rack model with
rails. Older data can lack both: the station type was a rack only by name, and a storage cabinet model was set
by hand. ``audit_rack_stations`` lists them; with ``fix=True`` it repairs what it can through the normal commands,
so every rule (mounted equipment, shelves, locks) still applies.
"""

from dataclasses import dataclass, field

from core.labs.features.visual_models.public import (
    select_reference_model,
    sized_rack_shell_key,
    station_rack_model_warnings,
)
from core.labs.models.resource.bench.bench import Bench
from core.labs.models.resource.location.station import Station, StationKind

from .services import update_station

DEFAULT_SHELF_UNITS = 2


@dataclass
class RackAuditRow:
    station_id: int
    name: str
    type_name: str
    rack_units: int | None
    problems: list[str] = field(default_factory=list)
    fixes: list[str] = field(default_factory=list)


def _lowest_free_unit(rack_units: int, used: list[tuple[int, int]], height: int) -> int | None:
    for low in range(1, rack_units - height + 2):
        high = low + height - 1
        if not any(unit <= high and low <= unit + size - 1 for unit, size in used):
            return low
    return None


def audit_rack_stations(
    *,
    fix: bool = False,
    station_ids: tuple[int, ...] = (),
    units: int | None = None,
    place_shelves: bool = False,
    shelf_units: int = DEFAULT_SHELF_UNITS,
    actor=None,
) -> list[RackAuditRow]:
    """List rack-kind stations with no rack height, a non-rack model, or (with ``place_shelves``) benches with
    no unit position. With ``fix``: set the rack height from the type (or ``units``), show the sized rack shell
    that fits the station, and give each unplaced bench the lowest free units as a shelf."""
    stations = Station.objects.filter(type__kind=StationKind.RACK).select_related("type").order_by("pk")
    if station_ids:
        stations = stations.filter(pk__in=station_ids)
    stations = list(stations)
    warnings = station_rack_model_warnings([station.pk for station in stations])
    rows = []
    for station in stations:
        row = RackAuditRow(station.pk, station.name, station.type.name, station.rack_units)
        if station.rack_units is None:
            row.problems.append("no rack height (rack_units)")
            height = units or station.type.default_rack_units
            if fix and height:
                station = update_station(station_id=station.pk, actor=actor, rack_units=height)
                row.rack_units = station.rack_units
                row.fixes.append(f"rack_units set to {height}")
            elif fix:
                row.fixes.append("skipped rack_units: the type has no default; pass --units")
        if station.pk in warnings:
            row.problems.append("shows a model that is not a rack")
            key = sized_rack_shell_key(units=station.rack_units, width_mm=station.width_mm, depth_mm=station.depth_mm)
            if fix:
                done = select_reference_model("stations", station.pk, key)
                row.fixes.append(
                    f"model set to {key}" if done else f"skipped model: run seed_reference_models ({key})"
                )
        if place_shelves:
            _audit_shelves(station, row, fix=fix, shelf_units=shelf_units, actor=actor)
        if row.problems:
            rows.append(row)
    return rows


def _audit_shelves(station, row, *, fix, shelf_units, actor):
    from core.labs.features.benches.public import update_bench
    from core.labs.features.equipment.public import rack_mounted_rows

    benches = list(Bench.objects.filter(setup_location_id=station.pk).order_by("pk"))
    unplaced = [bench for bench in benches if bench.rack_unit is None]
    if not unplaced:
        return
    row.problems.append(f"{len(unplaced)} bench(es) with no rack position")
    if not fix:
        return
    rack_units = Station.objects.values_list("rack_units", flat=True).get(pk=station.pk)
    if not rack_units:
        row.fixes.append("skipped shelves: the rack has no height")
        return
    used = [
        (item["rack_unit"], item["rack_unit_height"])
        for item in rack_mounted_rows(station_ids=[station.pk])
        if item["rack_mount_type"] != "zero_u"  # side channel, not rack units
    ]
    used += [(bench.rack_unit, bench.rack_unit_height) for bench in benches if bench.rack_unit is not None]
    for bench in unplaced:
        low = _lowest_free_unit(rack_units, used, shelf_units)
        if low is None:
            row.fixes.append(f"skipped {bench.name or bench.sku}: no {shelf_units} free units")
            continue
        update_bench(bench_id=bench.pk, actor=actor, rack_unit=low, rack_unit_height=shelf_units, rack_face="front")
        used.append((low, shelf_units))
        row.fixes.append(f"{bench.name or bench.sku} placed as a shelf at U{low}")
