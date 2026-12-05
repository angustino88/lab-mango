"""Bench-local geometry in millimetres, with front-left origin and clockwise yaw."""

from collections.abc import Iterable, Mapping
from itertools import combinations
from math import cos, radians, sin
from sys import float_info

DEFAULT_SURFACE_MM = (1600, 800)
DEFAULT_FOOTPRINT_MM = (160, 100)
EPSILON_MM = 1e-7


def resolve_surfaces(
    width_mm: int | None,
    depth_mm: int | None,
    shelf_count: int,
    slot_width_mm: int | None = None,
    slot_depth_mm: int | None = None,
    *,
    default_mm: tuple[int, int] = DEFAULT_SURFACE_MM,
) -> list[dict]:
    for width, depth, source in (
        (width_mm, depth_mm, "bench"),
        (slot_width_mm, slot_depth_mm, "station_slot"),
        (*default_mm, "default"),
    ):
        if width is not None and depth is not None and 100 <= width <= 10000 and 100 <= depth <= 10000:
            break
    else:
        raise ValueError("Bench surface dimensions must both be between 100 and 10000 mm.")
    surfaces = []
    for level in range(shelf_count + 1):
        level_depth = depth if level == 0 else depth * 35 // 100
        surfaces.append(
            {
                "level": level,
                "name": f"Shelf {level}" if level else "Work surface",
                "width_mm": width,
                "depth_mm": level_depth,
                "origin_x_mm": 0,
                "origin_y_mm": depth - level_depth,
                "height_mm": 300 * level,
                "source": source,
            }
        )
    return surfaces


def equipment_footprint(dimensions: object) -> dict:
    """Use a stable pair even when optional or historic JSON dimensions are incomplete."""
    if isinstance(dimensions, Mapping):
        width, depth = dimensions.get("width_mm"), dimensions.get("length_mm")
        if all(
            isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value <= float_info.max
            for value in (width, depth)
        ):
            return {"width": width, "depth": depth}
    width, depth = DEFAULT_FOOTPRINT_MM
    return {"width": width, "depth": depth}


def fits_surface(surface: dict, footprint: dict, position: dict) -> bool:
    angle = radians(position["rotation_deg"])
    x_radius = (abs(cos(angle)) * footprint["width"] + abs(sin(angle)) * footprint["depth"]) / 2
    y_radius = (abs(sin(angle)) * footprint["width"] + abs(cos(angle)) * footprint["depth"]) / 2
    x, y = position["x_mm"], position["y_mm"]
    return (
        x_radius - EPSILON_MM <= x <= surface["width_mm"] - x_radius + EPSILON_MM
        and y_radius - EPSILON_MM <= y <= surface["depth_mm"] - y_radius + EPSILON_MM
    )


def _rectangle(position, footprint):
    # Each pair of opposite edges supplies one separating axis. A touching edge is allowed.
    angle = radians(position["rotation_deg"])
    axes = ((cos(angle), -sin(angle)), (sin(angle), cos(angle)))
    centre = position["x_mm"], position["y_mm"]
    return centre, axes, (footprint["width"] / 2, footprint["depth"] / 2)


def _projection_radius(axes, radii, x, y):
    return sum(abs(x * unit_x + y * unit_y) * radius for (unit_x, unit_y), radius in zip(axes, radii, strict=True))


def _overlaps(a, b):
    centre_a, axes_a, radii_a = a
    centre_b, axes_b, radii_b = b
    dx, dy = centre_a[0] - centre_b[0], centre_a[1] - centre_b[1]
    for x, y in (*axes_a, *axes_b):
        reach = _projection_radius(axes_a, radii_a, x, y) + _projection_radius(axes_b, radii_b, x, y)
        if abs(dx * x + dy * y) >= reach - EPSILON_MM:
            return False
    return True


def overlap_warnings(items: Iterable[dict]) -> list[dict]:
    by_level: dict[int, list] = {}
    for item in items:
        position = item["position"]
        if position is not None:
            by_level.setdefault(position["level"], []).append(
                (item["equipment_id"], _rectangle(position, item["footprint_mm"]))
            )
    return [
        {"code": "overlap", "equipment_ids": [first, second]}
        for devices in by_level.values()
        for (first, a), (second, b) in combinations(devices, 2)
        if _overlaps(a, b)
    ]
