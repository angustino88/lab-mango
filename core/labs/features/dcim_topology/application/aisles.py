"""Hot and cold aisle zones derived from where the racks stand and which way they face.

TIA-942 lays racks out in rows that alternate: fronts face each other across a cold aisle, rears across a hot
aisle. The bootstrap draws containment from the racks themselves rather than from fixed fractions of the room:

1. Racks turned to a multiple of 90 degrees are grouped into rows: same facing, centres within 300 mm front to
   back, and no gap wider than 2.4 m between neighbours along the row (a wider gap starts another row; a narrower
   one, such as a cross aisle, stays inside the row's containment).
2. Each side of a row looks for the nearest row across from it that overlaps it along the row.
   - Two fronts facing each other: a cold aisle between them, enclosed (cold-aisle containment).
   - Two rears facing each other: a hot aisle between them.
   - A front facing a rear: no zone. That rack breathes its neighbour's exhaust; the placement review flags it.
3. A side with no row across from it (the room's perimeter) gets an open zone up to 1.2 m deep: cold in front of
   the row, hot behind it, cut at the wall.

Racks turned off the 90-degree grid are left out. Room coordinates: millimetres from the back-left corner,
+X right, +Y front; a rack at 0 degrees faces +Y.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

ROW_TOLERANCE_MM = 300
ROW_BREAK_MM = 2400
PERIMETER_ZONE_MM = 1200
MIN_ZONE_MM = 200
COLD, HOT = "cold_aisle", "hot_aisle"


@dataclass(frozen=True)
class Rack:
    x: float
    y: float
    width: float
    depth: float
    degrees: int


@dataclass(frozen=True)
class AisleZone:
    zone_type: str
    x_mm: int
    y_mm: int
    width_mm: int
    depth_mm: int
    is_enclosed: bool


@dataclass(frozen=True)
class _Row:
    axis: str  # "y": the row runs along X and faces +Y or -Y; "x": it runs along Y and faces +X or -X
    sign: int  # the direction its fronts face along the axis
    across: float  # centre along the axis
    depth: float
    lo: float  # extent along the row
    hi: float

    def edge(self, side: int) -> float:
        """Face position toward ``side`` (+1 or -1 along the axis)."""
        return self.across + side * self.depth / 2

    def faces(self, side: int) -> str:
        return "front" if side == self.sign else "rear"


_FACING = {0: ("y", 1), 180: ("y", -1), 90: ("x", -1), 270: ("x", 1)}


def _rows(racks: Sequence[Rack]) -> list[_Row]:
    placed = []
    for rack in racks:
        facing = _FACING.get(rack.degrees % 360)
        if facing is None:
            continue
        axis, sign = facing
        across, along = (rack.y, rack.x) if axis == "y" else (rack.x, rack.y)
        placed.append((axis, sign, across, along, rack))
    placed.sort(key=lambda item: (item[0], item[1], item[2]))

    groups: list[list[tuple]] = []
    for item in placed:
        last = groups[-1] if groups else None
        if last and last[0][:2] == item[:2] and item[2] - last[0][2] <= ROW_TOLERANCE_MM:
            last.append(item)
        else:
            groups.append([item])

    rows = []
    for group in groups:
        group.sort(key=lambda item: item[3])
        segment: list[tuple] = []
        for item in group:
            if segment and item[3] - item[4].width / 2 - (segment[-1][3] + segment[-1][4].width / 2) > ROW_BREAK_MM:
                rows.append(_row(segment))
                segment = []
            segment.append(item)
        rows.append(_row(segment))
    return rows


def _row(items: list[tuple]) -> _Row:
    axis, sign = items[0][0], items[0][1]
    return _Row(
        axis=axis,
        sign=sign,
        across=sum(item[2] for item in items) / len(items),
        depth=max(item[4].depth for item in items),
        lo=min(item[3] - item[4].width / 2 for item in items),
        hi=max(item[3] + item[4].width / 2 for item in items),
    )


def _across(row: _Row, rows: list[_Row], side: int) -> _Row | None:
    """The nearest row on ``side`` of ``row`` that overlaps it along the row."""
    best = None
    for other in rows:
        if other is row or other.axis != row.axis or (other.across - row.across) * side <= 0:
            continue
        if min(row.hi, other.hi) - max(row.lo, other.lo) <= 0:
            continue
        if best is None or abs(other.across - row.across) < abs(best.across - row.across):
            best = other
    return best


def _zone(axis: str, zone_type: str, a: float, b: float, lo: float, hi: float, *, enclosed: bool) -> AisleZone | None:
    near, far = sorted((a, b))
    if far - near < MIN_ZONE_MM or hi - lo < MIN_ZONE_MM:
        return None
    across_mid, across_size = round((near + far) / 2), round(far - near)
    along_mid, along_size = round((lo + hi) / 2), round(hi - lo)
    if axis == "y":
        return AisleZone(zone_type, along_mid, across_mid, along_size, across_size, enclosed)
    return AisleZone(zone_type, across_mid, along_mid, across_size, along_size, enclosed)


def derive_aisle_zones(racks: Sequence[Rack], room_size: tuple[float, float]) -> list[AisleZone]:
    """Aisle zones of the racks (see the module docstring), cold first, each kind front to back, left to right."""
    rows = _rows(racks)
    zones: list[AisleZone] = []
    for row in rows:
        wall_far = room_size[1] if row.axis == "y" else room_size[0]
        along_max = room_size[0] if row.axis == "y" else room_size[1]
        for side in (1, -1):
            edge = row.edge(side)
            other = _across(row, rows, side)
            if other is not None:
                if side == -1:
                    continue  # each pair once, from the row with the lower coordinate
                kinds = {row.faces(side), other.faces(-side)}
                if len(kinds) == 2:
                    continue  # a front facing a rear: no aisle to contain
                zone_type = COLD if kinds == {"front"} else HOT
                zone = _zone(
                    row.axis,
                    zone_type,
                    edge,
                    other.edge(-side),
                    max(0.0, min(row.lo, other.lo)),
                    min(along_max, max(row.hi, other.hi)),
                    enclosed=zone_type == COLD,
                )
            else:
                wall = wall_far if side == 1 else 0.0
                reach = min(PERIMETER_ZONE_MM, (wall - edge) * side)
                zone_type = COLD if row.faces(side) == "front" else HOT
                zone = _zone(
                    row.axis,
                    zone_type,
                    edge,
                    edge + side * reach,
                    max(0.0, row.lo),
                    min(along_max, row.hi),
                    enclosed=False,
                )
            if zone is not None:
                zones.append(zone)
    zones.sort(key=lambda zone: (zone.zone_type != COLD, zone.y_mm, zone.x_mm))
    return zones


__all__ = ["AisleZone", "Rack", "derive_aisle_zones"]
