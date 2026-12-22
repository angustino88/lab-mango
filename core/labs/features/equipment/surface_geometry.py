"""Bench-local geometry in millimetres, with front-left origin and clockwise yaw."""

from collections.abc import Iterable, Mapping
from itertools import combinations
from math import cos, radians, sin
from sys import float_info

from core.labs.features.visual_models.public import category_size_mm

DEFAULT_SURFACE_MM = (1600, 800)
DEFAULT_FOOTPRINT_MM = (160, 100)
# Typical sizes (width, length, height in mm) for devices whose own dimensions were never recorded,
# so a computer is drawn like a desktop and not like a 160 x 100 mm puck. Recorded dimensions always win.
CATEGORY_DEFAULT_DIMENSIONS_MM: dict[str, tuple[int, int, int]] = {
    "Accessory": (160, 100, 60),
    "Computing": (180, 360, 350),
    "Debugging": (120, 80, 30),
    "Display": (540, 200, 400),
    "Instrument": (380, 260, 200),
    "Laboratory": (300, 300, 200),
    "Networking": (440, 250, 44),
    "Power": (220, 320, 110),
    "Sample": (120, 80, 20),
}
EPSILON_MM = 1e-7


def _typical_size(category: str | None) -> tuple[int, int, int] | None:
    if not category:
        return None
    return CATEGORY_DEFAULT_DIMENSIONS_MM.get(category) or category_size_mm(category)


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
                # A table or shelf has nothing above it that limits a device's height.
                "clear_height_mm": None,
                "source": source,
            }
        )
    return surfaces


def compartment_accepts(compartment: Mapping, category: str | None) -> bool:
    """A compartment that holds one category (a monitor carriage) takes only that category; others take anything."""
    holds = compartment.get("holds")
    return holds is None or holds == category


def shown_compartments(compartments: Iterable[Mapping], categories: Iterable[str | None]) -> list:
    """Compartments to list: one that holds a category is left out until a device of that category is there."""
    present = set(categories)
    return [compartment for compartment in compartments if compartment.get("holds") in (None, *present)]


def compartment_surfaces(compartments: Iterable[Mapping], mount_models: Mapping[str, int] | None = None) -> list[dict]:
    """A rack bench's tiers are the rack's storage compartments, in spec order, sized by their inside floor.

    ``mount_models`` maps built-in model keys to their asset ids: a tier whose compartment names a ``mount_model``
    (a monitor carriage) gives that asset as ``mount_visual_model_id``, the model a device there is drawn as.
    """
    return [
        {
            "level": level,
            "name": compartment["label"],
            "width_mm": compartment["width_mm"],
            "depth_mm": compartment["depth_mm"],
            "origin_x_mm": 0,
            "origin_y_mm": 0,
            # Floor height inside the rack model, for display; tiers are placed on their compartment, not stacked.
            "height_mm": round(compartment["surface_origin_m"][1] * 1000),
            # The compartment's inside height: a taller device would go through the tier or the roof above it.
            "clear_height_mm": compartment.get("height_mm"),
            "source": "storage_compartment",
            "compartment_id": compartment["id"],
            "holds": compartment.get("holds"),
            "mount_visual_model_id": (mount_models or {}).get(compartment.get("mount_model") or ""),
        }
        for level, compartment in enumerate(compartments)
    ]


def _positive(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value <= float_info.max


def model_dimensions(product_model: object) -> dict | None:
    """The product model's published size in the assets' ``dimensions`` keys, or None without a width and depth."""
    if product_model is None:
        return None
    width, depth = getattr(product_model, "width_mm", None), getattr(product_model, "depth_mm", None)
    if not (_positive(width) and _positive(depth)):
        return None
    return {"width_mm": width, "length_mm": depth, "height_mm": getattr(product_model, "height_mm", None)}


def model_dimensions_from_row(row: Mapping, prefix: str = "product_model__") -> dict | None:
    """``model_dimensions`` for a ``values()`` row with the model's size under ``prefix``."""
    width, depth = row.get(f"{prefix}width_mm"), row.get(f"{prefix}depth_mm")
    if not (_positive(width) and _positive(depth)):
        return None
    return {"width_mm": width, "length_mm": depth, "height_mm": row.get(f"{prefix}height_mm")}


def _recorded_pair(dimensions: object) -> tuple | None:
    if isinstance(dimensions, Mapping):
        width, depth = dimensions.get("width_mm"), dimensions.get("length_mm")
        if _positive(width) and _positive(depth):
            return width, depth
    return None


def known_size_mm(dimensions: object, model: Mapping | None = None) -> dict | None:
    """The unit's recorded size, else its product model's; None when nothing is known. Never an estimate.

    A height may be known without a footprint; width and depth are then None.
    """
    width, depth = _recorded_pair(dimensions) or _recorded_pair(model) or (None, None)
    height = equipment_height_mm(dimensions, None, model)
    if width is None and height is None:
        return None
    return {"width": width, "depth": depth, "height": height}


def equipment_footprint(dimensions: object, category: str | None = None, model: Mapping | None = None) -> dict:
    """Use a stable pair even when optional or historic JSON dimensions are incomplete.

    Without a recorded width and length, use the product model's published size, then the category's typical size,
    then the generic default.
    """
    for source in (dimensions, model):
        pair = _recorded_pair(source)
        if pair:
            return {"width": pair[0], "depth": pair[1]}
    typical = _typical_size(category)
    width, depth = typical[:2] if typical else DEFAULT_FOOTPRINT_MM
    return {"width": width, "depth": depth}


def fits_surface(surface: Mapping, footprint: dict, position: dict) -> bool:
    """The device's rotated footprint lies on the surface.

    A tier that holds one category (a monitor carriage) hangs the device on its VESA plate with the stand taken off,
    so only the device's width has to fit: its recorded depth is the stand's, not the panel's.
    """
    if surface.get("holds") is not None:
        footprint = {"width": footprint["width"], "depth": min(footprint["depth"], surface["depth_mm"])}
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


DIMENSIONS_SOURCE_CHOICES = (
    ("recorded", "Recorded"),
    ("product_model", "Manufacturer model"),
    ("category_typical", "Typical for category"),
    ("default", "Generic default"),
)


def dimensions_source(dimensions: object, category: str | None = None, model: Mapping | None = None) -> str:
    """Where a device's drawn size comes from, so the UI can say when it is an estimate."""
    if _recorded_pair(dimensions):
        return "recorded"
    if _recorded_pair(model):
        return "product_model"
    return "category_typical" if _typical_size(category) is not None else "default"


def equipment_height_mm(
    dimensions: object, category: str | None = None, model: Mapping | None = None
) -> float | None:
    """The recorded height in millimetres, else the product model's, else the category's typical one, else None."""
    for source in (dimensions, model):
        if isinstance(source, Mapping) and _positive(source.get("height_mm")):
            return float(source["height_mm"])
    typical = _typical_size(category)
    return float(typical[2]) if typical else None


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


def bench_layout_warnings(items: Iterable[dict], surfaces: Iterable[Mapping]) -> list[dict]:
    """Non-blocking warnings for a bench layout: overlaps, and a device taller than its tier's clear height.

    Heights are often a category's typical size, so a tall device is flagged, never refused, as in storage. A tier
    that holds one category (a monitor carriage) is not checked: the recorded height includes the stand.
    """
    by_level = {surface["level"]: surface for surface in surfaces}
    warnings = []
    for item in items:
        position = item["position"]
        surface = by_level.get(position["level"]) if position is not None else None
        clear, height = (surface or {}).get("clear_height_mm"), item.get("height_mm")
        if surface and surface.get("holds") is None and clear is not None and height is not None and height > clear:
            warnings.append({"code": "height_exceeded", "equipment_ids": [item["equipment_id"]]})
    return [*overlap_warnings(items), *warnings]


def storage_layout_warnings(items: Iterable[dict], compartments_by_id: Mapping[str, Mapping]) -> list[dict]:
    """Compute non-blocking warnings for a station storage layout: overlaps, height overflow, orphaned compartments."""
    warnings: list[dict] = []
    by_compartment: dict[str, list] = {}
    for item in items:
        comp_id = item.get("compartment_id")
        if not comp_id:
            continue
        comp = compartments_by_id.get(comp_id)
        if comp is None:
            warnings.append({"code": "orphaned_compartment", "equipment_ids": [item["equipment_id"]]})
            continue
        height = item.get("height_mm")
        # A monitor on a carriage hangs without its stand, and the recorded height includes the stand.
        if height is not None and height > comp["height_mm"] and comp.get("holds") is None:
            warnings.append({"code": "height_exceeded", "equipment_ids": [item["equipment_id"]]})
        position = item.get("position")
        if position is not None:
            by_compartment.setdefault(comp_id, []).append(
                (item["equipment_id"], _rectangle(position, item["footprint_mm"]))
            )
    for devices in by_compartment.values():
        for (first, a), (second, b) in combinations(devices, 2):
            if _overlaps(a, b):
                warnings.append({"code": "overlap", "equipment_ids": [first, second]})
    return warnings
