"""Placement review: how the stations of a room sit on its floor, checked against common data-centre practice.

Advisory, with two exceptions: moving a station so it would reach past the walls or overlap another station is
refused by the station commands (``validate_floor_position``), because neither can happen on a real floor. The
rest are findings to look at, not refusals. The review reads the measured plan (room size, slot centres,
footprints, orientation) and the room's DCIM floor equipment and containment zones.

Coordinates are the room's: millimetres from its back-left corner, +X to the right, +Y to the front. A station at
0 degrees faces +Y (its front, the air intake of a rack, points to the front of the room); orientation turns it
clockwise seen from above, as on the 3D dashboard.

Rules and their sources (figures from the standards' common readings; check the edition your site adopted):

- ``outside_room`` (error): the footprint leaves the room.
- ``overlap`` (error): the footprint overlaps another station or floor-standing DCIM equipment.
- ``front_clearance`` (warning): less than 914 mm (36 in) clear in front, or the slot's own ``clearance_width_mm``
  when it is larger. 36 in is the minimum service clearance rack vendors give and the NEC 110.26 working depth
  for low-voltage equipment.
- ``rear_clearance`` (warning, racks): less than 914 mm clear behind a rack, the TIA-942 hot-aisle minimum (0.9 m)
  and the vendors' rear service clearance.
- ``narrow_cold_aisle`` (info, racks): front clearance below 1.2 m, the TIA-942 cold-aisle width that leaves two
  full 600 mm floor tiles between cabinet fronts.
- ``intake_faces_exhaust`` (warning, racks): the nearest rack in front faces the same way, so this rack breathes
  its exhaust. TIA-942 rows alternate: fronts face each other across a cold aisle, rears across a hot aisle.
- ``intake_in_hot_aisle`` / ``exhaust_into_cold_aisle`` (warning, racks): the front draws from a hot-aisle zone, or
  the rear blows into a cold-aisle zone, of the room's DCIM containment.
- ``electrical_working_space`` (warning): the footprint stands in the 914 mm working space in front of a UPS or
  floor PDU (NEC 110.26(A)).
- ``off_grid_rotation`` (info): orientation is not a multiple of 90 degrees, so the footprint cannot follow the
  floor-tile grid.
- ``unmeasured`` (info): the slot has no coordinates, so nothing else could be checked.
- ``rack_without_units`` (warning): the station type is a rack, but the station has no rack height, so no unit can
  be mounted and the dashboard shows no rack elevation.
- ``rack_model_not_rack`` (warning): a rack station shows a built-in model that is not a rack (for example a
  storage cabinet), so it has no rails.

Each placed station also gets a TIA-606 style grid location: the 600 mm floor tile under the back-left corner of
its footprint, columns lettered from ``AA`` and rows numbered from ``01`` (``AC07`` = third tile across, seventh
tile back to front).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError

from core.labs.features.visual_models.public import station_rack_model_warnings
from core.labs.models.dcim_topology.models import (
    ContainmentZoneType,
    DcimContainmentZone,
    DcimInfrastructureNode,
    DcimNodeKind,
)
from core.labs.models.resource.location.room import Room
from core.labs.models.resource.location.room_slot import RoomSlot
from core.labs.models.resource.location.station import Station, StationKind

TILE_MM = 600
SERVICE_CLEARANCE_MM = 914  # 36 in
COLD_AISLE_MM = 1200  # two full floor tiles
ELECTRICAL_WORKING_DEPTH_MM = 914
ELECTRICAL_WORKING_WIDTH_MM = 762  # 30 in
DEFAULT_FOOTPRINT_MM = (600, 1200)  # a standard 600 x 1200 mm cabinet
SAME_DIRECTION = 0.7  # cos 45 degrees
TOUCH_MM = 1.0  # footprints that only touch (racks bayed side by side) do not overlap
# Floor-standing equipment: not underfloor plenum, not overhead (busway, cable tray).
FLOOR_ELEVATION_MM = range(0, 1000)
ELECTRICAL_KINDS = frozenset({DcimNodeKind.UPS, DcimNodeKind.PDU})

ERROR, WARNING, INFO = "error", "warning", "info"


@dataclass(frozen=True)
class Footprint:
    """A rectangle on the floor: centre, width across the front, depth front to back, orientation in degrees."""

    x: float
    y: float
    width: float
    depth: float
    degrees: float

    @property
    def front(self) -> tuple[float, float]:
        radians = math.radians(self.degrees)
        return (-math.sin(radians), math.cos(radians))

    @property
    def side(self) -> tuple[float, float]:
        radians = math.radians(self.degrees)
        return (math.cos(radians), math.sin(radians))

    def corners(self) -> list[tuple[float, float]]:
        (fx, fy), (sx, sy) = self.front, self.side
        half_w, half_d = self.width / 2, self.depth / 2
        return [
            (self.x + sx * u * half_w + fx * v * half_d, self.y + sy * u * half_w + fy * v * half_d)
            for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1))
        ]

    def local(self, point: tuple[float, float]) -> tuple[float, float]:
        """(across, ahead) of a point, from the centre: across along the side axis, ahead along the front."""
        dx, dy = point[0] - self.x, point[1] - self.y
        return (dx * self.side[0] + dy * self.side[1], dx * self.front[0] + dy * self.front[1])

    def ahead(self, distance: float, *, behind: bool = False) -> tuple[float, float]:
        """The point ``distance`` beyond the middle of the front face (rear face when ``behind``)."""
        sign = -1 if behind else 1
        reach = self.depth / 2 + distance
        return (self.x + sign * self.front[0] * reach, self.y + sign * self.front[1] * reach)

    def bounds(self) -> tuple[float, float, float, float]:
        xs, ys = zip(*self.corners(), strict=True)
        return min(xs), min(ys), max(xs), max(ys)


def overlaps(a: Footprint, b: Footprint) -> bool:
    """Separating-axis test; edges that only touch do not overlap."""
    a_corners, b_corners = a.corners(), b.corners()
    for axis in (a.front, a.side, b.front, b.side):
        a_proj = [x * axis[0] + y * axis[1] for x, y in a_corners]
        b_proj = [x * axis[0] + y * axis[1] for x, y in b_corners]
        if min(a_proj) >= max(b_proj) - TOUCH_MM or min(b_proj) >= max(a_proj) - TOUCH_MM:
            return False
    return True


def clear_distance(subject: Footprint, obstacle: Footprint, *, behind: bool = False) -> float | None:
    """Clear distance from the subject's front (or rear) face to the obstacle in the corridor the face sweeps.

    None when the obstacle is not in that corridor.
    """
    sign = -1 if behind else 1
    points = [subject.local(corner) for corner in obstacle.corners()]
    across = [u for u, _ in points]
    ahead = [sign * v for _, v in points]
    half_w, half_d = subject.width / 2, subject.depth / 2
    if min(across) >= half_w - TOUCH_MM or max(across) <= -half_w + TOUCH_MM or max(ahead) <= half_d:
        return None
    return max(0.0, min(ahead) - half_d)


def wall_distance(subject: Footprint, room_size: tuple[float, float], *, behind: bool = False) -> float:
    """Distance from the subject's front (or rear) face to the wall it faces, the shortest over the face's width."""
    width, length = room_size
    sign = -1 if behind else 1
    dx, dy = sign * subject.front[0], sign * subject.front[1]
    half_w = subject.width / 2
    shortest = math.inf
    for u in (-half_w, 0.0, half_w):
        start = subject.ahead(0.0, behind=behind)
        px, py = start[0] + subject.side[0] * u, start[1] + subject.side[1] * u
        steps = []
        if dx > 1e-9:
            steps.append((width - px) / dx)
        elif dx < -1e-9:
            steps.append(-px / dx)
        if dy > 1e-9:
            steps.append((length - py) / dy)
        elif dy < -1e-9:
            steps.append(-py / dy)
        if steps:
            shortest = min(shortest, max(0.0, min(steps)))
    return shortest


def grid_location(footprint: Footprint, *, tile_mm: int = TILE_MM) -> str:
    """TIA-606 style floor-grid location of the tile under the footprint's back-left corner, e.g. ``AC07``."""
    min_x, min_y, _, _ = footprint.bounds()
    column = max(0, int(min_x // tile_mm))
    row = max(0, int(min_y // tile_mm))
    letters = chr(65 + (column // 26) % 26) + chr(65 + column % 26)
    return f"{letters}{row + 1:02d}"


@dataclass
class Finding:
    code: str
    severity: str
    message: str
    related_station_id: int | None = None
    related_node_code: str | None = None


@dataclass
class Placed:
    station_id: int
    name: str
    slot_id: int
    slot_code: str
    is_rack: bool
    footprint: Footprint | None
    # A rack-kind station with no rack height, and the warning for a non-rack model on a rack (both from the data).
    rack_units_missing: bool = False
    rack_model_warning: str | None = None
    footprint_assumed: bool = False
    required_front_mm: int = SERVICE_CLEARANCE_MM
    front_clearance_mm: int | None = None
    rear_clearance_mm: int | None = None
    findings: list[Finding] = field(default_factory=list)


@dataclass(frozen=True)
class FloorNode:
    code: str
    kind: str
    footprint: Footprint


@dataclass(frozen=True)
class Zone:
    code: str
    zone_type: str
    bounds: tuple[float, float, float, float]

    def contains(self, point: tuple[float, float]) -> bool:
        min_x, min_y, max_x, max_y = self.bounds
        return min_x <= point[0] <= max_x and min_y <= point[1] <= max_y


def _nearest(
    subject: Placed, others: Iterable[Placed], nodes: Sequence[FloorNode], *, behind: bool
) -> tuple[float | None, Placed | None]:
    assert subject.footprint is not None
    best: float | None = None
    best_station: Placed | None = None
    for other in others:
        if other is subject or other.footprint is None:
            continue
        distance = clear_distance(subject.footprint, other.footprint, behind=behind)
        if distance is not None and (best is None or distance < best):
            best, best_station = distance, other
    for node in nodes:
        distance = clear_distance(subject.footprint, node.footprint, behind=behind)
        if distance is not None and (best is None or distance < best):
            best, best_station = distance, None
    return best, best_station


def review(
    placed: list[Placed],
    *,
    room_size: tuple[float, float] | None,
    nodes: Sequence[FloorNode] = (),
    zones: Sequence[Zone] = (),
) -> list[Placed]:
    """Fill in clearances and findings of each placed station (see the module docstring for the rules)."""
    measured = [item for item in placed if item.footprint is not None]
    for item in placed:
        _check_rack_setup(item)
        footprint = item.footprint
        if footprint is None:
            item.findings.append(
                Finding("unmeasured", INFO, "The slot has no floor coordinates, so placement was not checked.")
            )
            continue
        _check_bounds_and_overlaps(item, footprint, measured, nodes, room_size)
        _check_clearances(item, footprint, measured, nodes, room_size)
        if item.is_rack:
            _check_airflow(item, footprint, zones)
        for node in nodes:
            if node.kind in ELECTRICAL_KINDS and overlaps(footprint, _working_space(node.footprint)):
                item.findings.append(
                    Finding(
                        "electrical_working_space",
                        WARNING,
                        f"Stands in the 914 mm working space in front of {node.code} (NEC 110.26).",
                        related_node_code=node.code,
                    )
                )
        if footprint.degrees % 90:
            item.findings.append(
                Finding(
                    "off_grid_rotation", INFO, "Turned off the 90-degree grid; rows cannot follow the floor tiles."
                )
            )
    return placed


def _check_rack_setup(item):
    if item.rack_units_missing:
        item.findings.append(
            Finding(
                "rack_without_units",
                WARNING,
                "The station type is a rack, but the station has no rack height (U), so nothing can be mounted.",
            )
        )
    if item.rack_model_warning:
        item.findings.append(Finding("rack_model_not_rack", WARNING, item.rack_model_warning))


def _check_bounds_and_overlaps(item, footprint, measured, nodes, room_size):
    if room_size is not None:
        min_x, min_y, max_x, max_y = footprint.bounds()
        if (
            min_x < -TOUCH_MM
            or min_y < -TOUCH_MM
            or max_x > room_size[0] + TOUCH_MM
            or max_y > room_size[1] + TOUCH_MM
        ):
            item.findings.append(Finding("outside_room", ERROR, "The footprint reaches past the room's walls."))
    for other in measured:
        if other is not item and overlaps(footprint, other.footprint):
            item.findings.append(
                Finding("overlap", ERROR, f"Overlaps {other.name}.", related_station_id=other.station_id)
            )
    for node in nodes:
        if overlaps(footprint, node.footprint):
            item.findings.append(Finding("overlap", ERROR, f"Overlaps {node.code}.", related_node_code=node.code))


def _check_clearances(item, footprint, measured, nodes, room_size):
    front, front_station = _nearest(item, measured, nodes, behind=False)
    rear, _ = _nearest(item, measured, nodes, behind=True)
    if room_size is not None:
        front_wall = wall_distance(footprint, room_size)
        if front is None or front_wall < front:
            front, front_station = front_wall, None  # the wall is the nearest obstacle
        rear = min(rear if rear is not None else math.inf, wall_distance(footprint, room_size, behind=True))
    item.front_clearance_mm = None if front is None or math.isinf(front) else round(front)
    item.rear_clearance_mm = None if rear is None or math.isinf(rear) else round(rear)

    if item.front_clearance_mm is not None and item.front_clearance_mm < item.required_front_mm:
        item.findings.append(
            Finding(
                "front_clearance",
                WARNING,
                f"{item.front_clearance_mm} mm clear in front; service access needs {item.required_front_mm} mm.",
            )
        )
    elif item.is_rack and item.front_clearance_mm is not None and item.front_clearance_mm < COLD_AISLE_MM:
        item.findings.append(
            Finding(
                "narrow_cold_aisle",
                INFO,
                f"{item.front_clearance_mm} mm in front; TIA-942 recommends a 1200 mm cold aisle (two floor tiles).",
            )
        )
    if item.is_rack and item.rear_clearance_mm is not None and item.rear_clearance_mm < SERVICE_CLEARANCE_MM:
        item.findings.append(
            Finding(
                "rear_clearance",
                WARNING,
                f"{item.rear_clearance_mm} mm clear behind; a hot aisle needs at least {SERVICE_CLEARANCE_MM} mm.",
            )
        )
    facing = front_station.footprint if front_station is not None and front_station.is_rack else None
    if (
        item.is_rack
        and front_station is not None
        and facing is not None
        and _dot(footprint.front, facing.front) > SAME_DIRECTION
    ):
        item.findings.append(
            Finding(
                "intake_faces_exhaust",
                WARNING,
                f"Faces the rear of {front_station.name} and draws in its exhaust; turn one row so fronts face "
                "each other across a cold aisle.",
                related_station_id=front_station.station_id,
            )
        )


def _check_airflow(item, footprint, zones):
    intake = footprint.ahead(TILE_MM / 2)
    exhaust = footprint.ahead(TILE_MM / 2, behind=True)
    for zone in zones:
        if zone.zone_type == ContainmentZoneType.HOT_AISLE and zone.contains(intake):
            item.findings.append(
                Finding("intake_in_hot_aisle", WARNING, f"Draws its intake air from hot aisle {zone.code}.")
            )
        if zone.zone_type == ContainmentZoneType.COLD_AISLE and zone.contains(exhaust):
            item.findings.append(Finding("exhaust_into_cold_aisle", WARNING, f"Exhausts into cold aisle {zone.code}."))


def _working_space(node: Footprint) -> Footprint:
    """The NEC 110.26 working space in front of electrical equipment, as a footprint."""
    reach = node.depth / 2 + ELECTRICAL_WORKING_DEPTH_MM / 2
    return Footprint(
        x=node.x + node.front[0] * reach,
        y=node.y + node.front[1] * reach,
        width=max(node.width, ELECTRICAL_WORKING_WIDTH_MM),
        depth=ELECTRICAL_WORKING_DEPTH_MM,
        degrees=node.degrees,
    )


def _dot(a: tuple[float, float], b: tuple[float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1]


# --- Loading ---------------------------------------------------------------------------------------------------


def station_footprint(
    station: Station, slot: RoomSlot, *, degrees: int | None = None
) -> tuple[Footprint | None, bool]:
    """The station's footprint in the slot, and whether its size was assumed; None without slot coordinates."""
    if slot.x_mm is None or slot.y_mm is None:
        return None, False
    width = station.width_mm or slot.width_mm
    depth = station.depth_mm or slot.depth_mm
    assumed = not width or not depth
    if degrees is None:
        # As on the 3D dashboard: the station's own orientation when set, otherwise the slot's.
        degrees = station.orientation_degrees or slot.orientation_degrees or 0
    return (
        Footprint(
            x=slot.x_mm,
            y=slot.y_mm,
            width=width or DEFAULT_FOOTPRINT_MM[0],
            depth=depth or DEFAULT_FOOTPRINT_MM[1],
            degrees=degrees,
        ),
        assumed,
    )


def review_room_placement(
    *,
    room_id: int,
    station_id: int | None = None,
    slot_id: int | None = None,
    orientation_degrees: int | None = None,
) -> dict:
    """Review the room's placed stations; with ``station_id`` and ``slot_id``, as if that station stood in that slot.

    The preview moves nothing. ``orientation_degrees`` turns the previewed station (default: as it is).
    """
    room = Room.objects.get(pk=room_id, deleted_at__isnull=True)
    stations = list(
        Station.objects.filter(room_id=room_id, slot__isnull=False, deleted_at__isnull=True)
        .select_related("slot", "type")
        .order_by("slot__row_index", "slot__col_index", "pk")
    )
    if (station_id is None) != (slot_id is None):
        raise ValidationError({"slot_id": "Provide both station_id and slot_id to preview a move."})
    preview_id = None
    if station_id is not None and slot_id is not None:
        moving = Station.objects.filter(pk=station_id, deleted_at__isnull=True).select_related("type").first()
        target = RoomSlot.objects.filter(pk=slot_id, room_id=room_id).first()
        if moving is None:
            raise ValidationError({"station_id": "Unknown station."})
        if target is None:
            raise ValidationError({"slot_id": "The slot is not in this room."})
        occupant = next((item for item in stations if item.slot_id == target.pk and item.pk != moving.pk), None)
        if occupant is not None:
            raise ValidationError({"slot_id": f"The slot is taken by {occupant.name}."})
        moving.slot = target
        stations = [item for item in stations if item.pk != moving.pk] + [moving]
        preview_id = moving.pk

    model_warnings = station_rack_model_warnings([station.pk for station in stations])
    placed = []
    for station in stations:
        rack_kind = station.type is not None and station.type.kind == StationKind.RACK
        slot = station.slot
        degrees = orientation_degrees if station.pk == preview_id else None
        footprint, assumed = station_footprint(station, slot, degrees=degrees)
        placed.append(
            Placed(
                station_id=station.pk,
                name=station.name,
                slot_id=slot.pk,
                slot_code=slot.slot_code,
                is_rack=station.rack_units is not None or rack_kind,
                rack_units_missing=rack_kind and station.rack_units is None,
                rack_model_warning=model_warnings.get(station.pk),
                footprint=footprint,
                footprint_assumed=assumed,
                required_front_mm=max(SERVICE_CLEARANCE_MM, slot.clearance_width_mm or 0),
            )
        )
    room_size = (
        (float(room.width_m) * 1000, float(room.length_m) * 1000)
        if room.width_m is not None and room.length_m is not None
        else None
    )
    nodes = [
        FloorNode(
            code=node.code,
            kind=node.kind,
            footprint=Footprint(
                x=node.position_x_mm,
                y=node.position_y_mm,
                width=node.width_mm,
                depth=node.depth_mm,
                degrees=node.orientation_degrees,
            ),
        )
        for node in DcimInfrastructureNode.objects.filter(room_id=room_id).order_by("code")
        if node.elevation_mm in FLOOR_ELEVATION_MM
    ]
    zones = [
        Zone(
            code=zone.code,
            zone_type=zone.zone_type,
            bounds=(
                zone.x_mm - zone.width_mm / 2,
                zone.y_mm - zone.depth_mm / 2,
                zone.x_mm + zone.width_mm / 2,
                zone.y_mm + zone.depth_mm / 2,
            ),
        )
        for zone in DcimContainmentZone.objects.filter(room_id=room_id).order_by("code")
    ]
    review(placed, room_size=room_size, nodes=nodes, zones=zones)

    severities = [finding.severity for item in placed for finding in item.findings]
    return {
        "room_id": room.pk,
        "tile_mm": TILE_MM,
        "is_room_measured": room_size is not None,
        "preview_station_id": preview_id,
        "summary": {
            "error_count": severities.count(ERROR),
            "warning_count": severities.count(WARNING),
            "info_count": severities.count(INFO),
        },
        "stations": [
            {
                "station_id": item.station_id,
                "name": item.name,
                "slot_id": item.slot_id,
                "slot_code": item.slot_code,
                "is_rack": item.is_rack,
                "grid_location": grid_location(item.footprint) if item.footprint else None,
                "orientation_degrees": round(item.footprint.degrees) if item.footprint else None,
                "is_footprint_assumed": item.footprint_assumed,
                "front_clearance_mm": item.front_clearance_mm,
                "rear_clearance_mm": item.rear_clearance_mm,
                "findings": [
                    {
                        "code": finding.code,
                        "severity": finding.severity,
                        "message": finding.message,
                        "related_station_id": finding.related_station_id,
                        "related_node_code": finding.related_node_code,
                    }
                    for finding in item.findings
                ],
            }
            for item in placed
        ],
    }


__all__ = [
    "station_footprint",
    "Footprint",
    "clear_distance",
    "grid_location",
    "overlaps",
    "review",
    "review_room_placement",
    "wall_distance",
]
