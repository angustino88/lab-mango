"""Buildings for the site map and the building view: what stands where, its condition and its free capacity.

Every number comes from its owning feature; this module only adds them up. The number of queries does not depend on
the number of buildings, rooms or racks.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from core.labs.features.benches.public import rack_shelf_spans
from core.labs.features.dashboard.contracts import (
    BuildingFloorDTO,
    BuildingOverviewDTO,
    BuildingRoomDTO,
    FootprintDTO,
)
from core.labs.features.equipment.public import rack_unit_spans
from core.labs.features.locations.public import (
    building_room_rows,
    floor_name,
    floor_number,
    get_building,
    list_buildings,
    list_rooms,
    room_station_totals,
)
from core.labs.features.telemetry.public import current_conditions, room_levels, worst
from core.labs.models import Building
from core.labs.models.telemetry import TelemetryLevel


class BuildingOverviewList:
    """Lazy, sliceable list, so the shared paginator counts in SQL and only one page is added up."""

    def __init__(self) -> None:
        self.rows = list_buildings()

    def count(self) -> int:
        return self.rows.count()

    def __len__(self) -> int:
        return self.count()

    def __getitem__(self, index: slice) -> list[BuildingOverviewDTO]:
        return _overviews(list(self.rows[index]))


def list_building_overviews() -> BuildingOverviewList:
    return BuildingOverviewList()


def get_building_overview(*, building_id: int) -> BuildingOverviewDTO:
    return _overviews([get_building(building_id=building_id)])[0]


def list_dashboard_rooms() -> Any:
    """Rooms with the building and floor they are in, for navigating the 3D dashboard."""
    return list_rooms().order_by("pk").values("id", "name", "floor", "building_id", "building__name")


def _overviews(buildings: list[Building]) -> list[BuildingOverviewDTO]:
    rooms: dict[int, list[BuildingRoomDTO]] = defaultdict(list)
    if buildings:
        for building_id, room in _rooms(building_ids=[building.pk for building in buildings]):
            rooms[building_id].append(room)
    return [_overview(building, rooms[building.pk]) for building in buildings]


def _rooms(*, building_ids: list[int]) -> list[tuple[int, BuildingRoomDTO]]:
    rows = list(building_room_rows(building_ids=building_ids))
    ids = [row["id"] for row in rows]
    if not ids:
        return []
    stations = room_station_totals(room_ids=ids)
    units_used = _rack_units_used([*rack_unit_spans(room_ids=ids), *rack_shelf_spans(room_ids=ids)])
    levels = room_levels(room_ids=ids)
    conditions = current_conditions(room_ids=ids)["rooms"]
    result = []
    for row in rows:
        totals = stations.get(row["id"], {})
        now = conditions.get(row["id"])
        capacity = _number(row["power_capacity_w"])
        power = now.power_w if now else None
        result.append(
            (
                row["building_id"],
                BuildingRoomDTO(
                    id=row["id"],
                    sku=row["sku"],
                    name=row["name"],
                    floor=row["floor"],
                    length_m=_number(row["length_m"]),
                    width_m=_number(row["width_m"]),
                    temperature_c=now.temperature_c if now else None,
                    humidity_percent=now.humidity_percent if now else None,
                    footprint=FootprintDTO(
                        level=levels.get(row["id"], TelemetryLevel.UNKNOWN),
                        station_count=totals.get("station_count", 0),
                        rack_count=totals.get("rack_count", 0),
                        rack_units_total=totals.get("rack_units", 0),
                        rack_units_used=units_used.get(row["id"], 0),
                        power_w=power,
                        power_capacity_w=capacity,
                        power_usage_percent=_percent([(power, capacity)]),
                        observed_at=now.observed_at if now else None,
                    ),
                ),
            )
        )
    return result


def _overview(building: Building, rooms: list[BuildingRoomDTO]) -> BuildingOverviewDTO:
    parts = [room.footprint for room in rooms]
    levels = [part.level for part in parts]
    city = building.city
    country = city.country if city else None
    return BuildingOverviewDTO(
        id=building.pk,
        name=building.name,
        address=building.address,
        timezone=building.timezone,
        coordinates=building.coordinates,
        city={"id": city.pk, "name": city.name} if city else None,
        country={"id": country.pk, "name": country.name} if country else None,
        room_count=len(rooms),
        critical_room_count=levels.count(TelemetryLevel.CRITICAL),
        warning_room_count=levels.count(TelemetryLevel.WARNING),
        unknown_room_count=levels.count(TelemetryLevel.UNKNOWN),
        footprint=FootprintDTO(
            level=worst(levels),
            station_count=sum(part.station_count for part in parts),
            rack_count=sum(part.rack_count for part in parts),
            rack_units_total=sum(part.rack_units_total for part in parts),
            rack_units_used=sum(part.rack_units_used for part in parts),
            power_w=_total(part.power_w for part in parts),
            power_capacity_w=_total(part.power_capacity_w for part in parts),
            power_usage_percent=_percent((part.power_w, part.power_capacity_w) for part in parts),
            observed_at=max((part.observed_at for part in parts if part.observed_at), default=None),
        ),
        floors=_floors(rooms),
    )


def _floors(rooms: list[BuildingRoomDTO]) -> list[BuildingFloorDTO]:
    """Top storey first; floors whose text names no storey come last, by name."""
    groups: dict[tuple[int | None, str], list[BuildingRoomDTO]] = defaultdict(list)
    for room in rooms:
        number = floor_number(room.floor)
        groups[number, "" if number is not None else floor_name(room.floor).casefold()].append(room)
    ordered = sorted(groups.items(), key=lambda item: (item[0][0] is None, -(item[0][0] or 0), item[0][1]))
    return [
        BuildingFloorDTO(
            number=number,
            name=floor_name(members[0].floor),
            level=worst(room.footprint.level for room in members),
            rooms=members,
        )
        for (number, _), members in ordered
    ]


def _rack_units_used(spans: list[tuple[int, int, int, int]]) -> dict[int, int]:
    """Distinct occupied units per room: a device standing on a shelf does not count the shelf's units twice."""
    units: dict[int, set[tuple[int, int]]] = defaultdict(set)
    for room_id, station_id, bottom, height in spans:
        units[room_id].update((station_id, unit) for unit in range(bottom, bottom + (height or 1)))
    return {room_id: len(occupied) for room_id, occupied in units.items()}


def _percent(pairs: Iterable[tuple[float | None, float | None]]) -> float | None:
    """Usage over the rooms that have both a reading and a rated capacity; other rooms would distort it."""
    known = [(power, capacity) for power, capacity in pairs if power is not None and capacity]
    if not known:
        return None
    return round(100 * sum(power for power, _ in known) / sum(capacity for _, capacity in known), 1)


def _total(values: Iterable[float | None]) -> float | None:
    known = [value for value in values if value is not None]
    return round(sum(known), 1) if known else None


def _number(value: Any) -> float | None:
    return None if value is None else float(value)


__all__ = ("get_building_overview", "list_building_overviews", "list_dashboard_rooms")
