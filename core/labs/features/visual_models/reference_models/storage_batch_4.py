"""Security storage, cases and safety equipment (batch 4)."""

import math
from collections.abc import Callable
from typing import Any

from .. import textures
from .builder import Builder, Vec

# Batch 4: containers, security storage and lab safety.


def _batch4_compartment(
    key: str, label: str, kind: str, size: tuple[int, int, int], origin: Vec, doors: list[str], node: str | None = None
) -> dict[str, Any]:
    width, height, depth = size
    return {
        "id": key,
        "label": label,
        "kind": kind,
        "width_mm": width,
        "height_mm": height,
        "depth_mm": depth,
        "surface_origin_m": list(origin),
        "attach_to_node": node,
        "door_nodes": doors,
    }


def _batch4_hinge(node: str, axis: str, angle: float, covers: list[str]) -> dict[str, Any]:
    return {"node": node, "kind": "hinge", "axis": axis, "open_angle_deg": angle, "covers_compartments": covers}


def _batch4_storage(b: Builder, compartments: list[dict[str, Any]], actuators: list[dict[str, Any]]) -> None:
    b.storage_spec = {"schema_version": 2, "compartments": compartments, "actuators": actuators}


def _batch4_cabinet(b: Builder, w: float, h: float, d: float, y: float = 0.0, *, rear_access: bool = False) -> None:
    """Folded sheet carcass with front clearance for the gasket and moving door."""
    wall = 0.012
    mat = "powder_light_grey"
    b.beveled_box(mat, (0, y + wall / 2, 0), (w, wall, d), 0.003)
    b.beveled_box(mat, (0, y + h - wall / 2, 0), (w, wall, d), 0.003)
    for side in (-1, 1):
        x = side * (w - wall) / 2
        b.beveled_box(mat, (x, y + h / 2, 0), (wall, h - 2 * wall, d), 0.003)
        if b.detail == "detail":
            for z in (-d / 2 + 0.018, d / 2 - 0.027):
                b.beveled_box("stainless_brushed", (x - side * 0.008, y + h / 2, z), (0.004, h - 0.024, 0.014), 0.001)
                for i in range(16):
                    b.cylinder("bezel_dark", (x - side * 0.0105, y + h * (0.07 + i * 0.057), z), 0.0025, 0.001, "x", 8)
    if not rear_access:
        b.beveled_box(mat, (0, y + h / 2, -d / 2 + 0.007), (w - 0.024, h - 0.024, 0.014), 0.002)


def _batch4_door(
    b: Builder,
    name: str,
    x: float,
    y: float,
    z: float,
    width: float,
    height: float,
    *,
    side: int = 1,
    face: int = 1,
    window: bool = False,
    material: str = "powder_graphite",
) -> Builder:
    """Door local coordinates start at the hinge, with width extending toward the latch."""
    door = b.part(name, (x, y, z))
    centre = side * width / 2
    if window:
        stile = min(0.035, width / 7)
        for xx in (side * stile / 2, side * (width - stile / 2)):
            door.beveled_box(material, (xx, 0, 0), (stile, height, 0.013), 0.002)
        for yy in (-height / 2 + stile / 2, height / 2 - stile / 2):
            door.beveled_box(material, (centre, yy, 0), (width - 2 * stile, stile, 0.013), 0.002)
            door.box("rubber", (centre, yy - math.copysign(stile / 2, yy), 0), (width - 2 * stile, 0.006, 0.007))
        door.box("cabinet_glazing", (centre, 0, -0.001), (width - 2 * stile, height - 2 * stile, 0.003))
    else:
        door.beveled_box(material, (centre, 0, 0), (width, height, 0.013), 0.003)
        door.beveled_box("panel", (centre, 0, -face * 0.008), (width - 0.012, height - 0.012, 0.003), 0.001)
    latch_x = side * (width - 0.017)
    door.cylinder("stainless_brushed", (latch_x, 0, face * 0.008), 0.0085, 0.003, "z", 12)
    door.box("bezel_dark", (latch_x, 0, face * 0.010), (0.002, 0.008, 0.001))
    if b.detail == "detail":
        for yy in (-height * 0.31, height * 0.31):
            for n in range(3):
                door.cylinder("chrome", (side * 0.002, yy + (n - 1) * 0.009, face * 0.004), 0.004, 0.008, "y", 12)
            door.beveled_box("stainless_brushed", (side * 0.015, yy, -face * 0.009), (0.021, 0.025, 0.002), 0.001)
    return door


def _batch4_label(b: Builder, title: str, subtitle: str, centre: Vec, w: float, h: float, *, face: str = "+z") -> None:
    b.decal(title, textures.tex_storage_legend(title, subtitle), centre, w, h, face=face)


def _smart_key_cabinet(count: int, w: float, h: float, d: float) -> Builder:
    b = Builder()
    _batch4_cabinet(b, w, h, d)
    z = d / 2 - 0.014
    door = _batch4_door(b, "door", -w / 2 + 0.013, h / 2, z, w - 0.027, h - 0.032, window=True)
    # Screen bezel on the glazing, with the card reader below it.
    door.beveled_box("powder_graphite", (w * 0.5, -0.154, 0.007), (0.169, 0.113, 0.012), 0.004)
    door.decal(
        "key_status",
        textures.tex_key_grid(count, 5, touchscreen=True),
        (w * 0.5, -0.15, 0.0135),
        0.155,
        0.084,
        emissive=0.4,
    )
    door.beveled_box("plastic_matte_black", (w * 0.5 + 0.121, -0.152, 0.009), (0.053, 0.069, 0.012), 0.005)
    _batch4_label(door, "PRESENT CARD", "13.56 MHz", (w * 0.5 + 0.121, -0.152, 0.0155), 0.048, 0.026)
    columns = 4 if count == 20 else 5
    rows = count // columns
    dx, dy = (w - 0.07) / columns, (h - 0.058) / rows
    # The backplate supports the bolt grid, light pipes and printed index.
    board_z = -d / 2 + 0.036
    b.beveled_box("panel", (0, h / 2, board_z), (w - 0.047, h - 0.036, 0.012), 0.003)
    b.decal(
        "numbered_positions", textures.tex_key_grid(count, columns), (0, h / 2, board_z + 0.0065), w - 0.07, h - 0.058
    )
    b.beveled_box("stainless_brushed", (0, h - 0.04, -d / 2 + 0.0025), (w - 0.085, 0.026, 0.005), 0.001)
    b.cylinder("rubber", (w * 0.27, 0.018, -d / 2 + 0.035), 0.009, 0.012, "y", 16)
    compartments: list[dict[str, Any]] = []
    actuators: list[dict[str, Any]] = []
    for row in range(rows):
        y = h / 2 + (rows / 2 - 0.5 - row) * dy
        for col in range(columns):
            number = row * columns + col + 1
            x = (col - columns / 2 + 0.5) * dx
            slot = f"key_{number:02d}"
            simple = count == 50 and b.detail == "room"
            if simple:
                b.box("plastic_matte_grey", (x, y, board_z + 0.020), (0.043, 0.036, 0.024))
            else:
                b.beveled_box("plastic_matte_grey", (x, y, board_z + 0.020), (0.043, 0.036, 0.024), 0.003)
            b.cylinder("stainless_brushed", (x, y + 0.002, board_z + 0.037), 0.006, 0.015, "z", 6 if simple else 12)
            b.cylinder("led_green", (x + 0.015, y + 0.011, board_z + 0.033), 0.0025, 0.003, "z", 6 if simple else 8)
            if b.detail == "detail":
                for off in (-0.016, 0.016):
                    b.cylinder("chrome", (x + off, y - 0.011, board_z + 0.033), 0.0016, 0.001, "z", 8)
                b.cylinder("bezel_dark", (x, y + 0.002, board_z + 0.045), 0.004, 0.002, "z", 12)
            holder = b.part(f"fob_{number:02d}", (x, y - 0.021, board_z + 0.04)) if count == 20 else b
            fx, fy, fz = (0.0, 0.0, 0.0) if count == 20 else (x, y - 0.021, board_z + 0.04)
            if simple:
                holder.box("usb_blue", (fx, fy, fz), (0.026, 0.031, 0.012))
            else:
                holder.beveled_box("usb_blue", (fx, fy, fz), (0.026, 0.031, 0.012), 0.003)
            holder.box("steel", (fx, fy + 0.018, fz), (0.009, 0.013, 0.004))
            if b.detail == "detail" and count == 20:
                holder.rounded_collar(
                    "chrome", (fx, fy - 0.018, fz), (0.015, 0.013, 0.003), 0.004, 0.002, axis="z", corner_segs=3
                )
            if count == 20:
                compartments.append(
                    _batch4_compartment(
                        slot, f"Key {number:02d}", "locker", (50, 90, 50), (x, y - 0.058, board_z + 0.066), ["door"]
                    )
                )
                actuators.append(
                    {
                        "node": f"fob_{number:02d}",
                        "kind": "detach",
                        "axis": "y",
                        "travel_m": 0.06,
                        "requires": ["door"],
                    }
                )
        if count != 20:
            compartments.append(
                _batch4_compartment(
                    f"row_{row + 1:02d}",
                    f"Row {row + 1:02d}",
                    "locker",
                    (round((w - 0.07) * 1000), 60, 70),
                    (0, y - 0.05, board_z + 0.074),
                    ["door"],
                )
            )
    actuators.insert(0, _batch4_hinge("door", "y", -110, [item["id"] for item in compartments]))
    _batch4_storage(b, compartments, actuators)
    return b


def smart_key_cabinet_20() -> Builder:
    """673 × 622 × 230 mm wall cabinet, CK-GYC20 dimensions from the quality-pass brief."""
    return _smart_key_cabinet(20, 0.673, 0.622, 0.230)


def smart_key_cabinet_50() -> Builder:
    """700 × 850 × 190 mm wall cabinet, typical of 50-position electronic lockers."""
    return _smart_key_cabinet(50, 0.7, 0.85, 0.19)


def mechanical_key_cabinet_48() -> Builder:
    """300 × 400 × 80 mm wall cabinet, typical of 48-hook mechanical key storage."""
    b = Builder()
    _batch4_cabinet(b, 0.3, 0.4, 0.08)
    door = _batch4_door(b, "door", -0.136, 0.2, 0.029, 0.272, 0.367)
    _batch4_label(door, "KEY REGISTER", "48 HOOKS", (0.133, 0.104, 0.007), 0.12, 0.043)
    b.decal("numbered_hooks", textures.tex_key_grid(48, 8), (0, 0.2, -0.023), 0.26, 0.34)
    for row in range(6):
        yy = 0.2 + (2.5 - row) * 0.056
        b.box("panel", (0, yy, -0.021), (0.262, 0.009, 0.006))
        for col in range(8):
            xx = (col - 3.5) * 0.0325
            b.tube(
                "stainless_brushed",
                [(xx, yy, -0.018), (xx, yy - 0.005, -0.006), (xx, yy + 0.004, -0.001)],
                0.0016,
                segments=8,
            )
            if b.detail == "detail":
                b.cylinder("chrome", (xx, yy, -0.017), 0.003, 0.002, "z", 12)
    compartment = _batch4_compartment("hooks", "Hook board", "locker", (260, 355, 50), (0, 0.014, 0.002), ["door"])
    _batch4_storage(b, [compartment], [_batch4_hinge("door", "y", -108, ["hooks"])])
    return b


def _numbered_storage_locker(w: float, h: float, d: float, rows: int, cols: int, *, garment: bool) -> Builder:
    b = Builder()
    _batch4_cabinet(b, w, h, d)
    dx, dy = (w - 0.06) / cols, (h - 0.11) / rows
    z = d / 2 - 0.018
    compartments: list[dict[str, Any]] = []
    actuators: list[dict[str, Any]] = []
    for row in range(rows):
        y = 0.024 + row * dy
        for col in range(cols):
            x = (col - cols / 2 + 0.5) * dx
            index = (rows - row - 1) * cols + col + 1
            name = f"bay_{index:02d}"
            node = f"door_{index:02d}"
            b.beveled_box("powder_light_grey", (x, y + 0.007, -0.009), (dx, 0.014, d - 0.045), 0.002)
            b.beveled_box("powder_light_grey", (x - dx / 2, y + dy / 2, -0.009), (0.011, dy - 0.014, d - 0.045), 0.001)
            door = _batch4_door(
                b,
                node,
                x - dx / 2 + 0.009,
                y + dy / 2,
                z,
                dx - 0.016,
                dy - 0.019,
                material="powder_light_grey" if garment else "powder_graphite",
            )
            _batch4_label(door, f"{index:02d}", "SMOCK" if garment else "BAY", (0.052, dy * 0.30, 0.007), 0.055, 0.027)
            if garment:
                b.cylinder("stainless_brushed", (x, y + dy - 0.071, 0.01), 0.009, dx - 0.025, "x", 16)
                b.box("panel", (x, y + 0.139, -0.014), (dx - 0.018, 0.009, d - 0.073))
                for k in range(7):
                    door.beveled_box(
                        "panel", (dx * 0.5 - 0.009, dy * 0.15 - k * 0.009, 0.007), (dx * 0.62, 0.004, 0.003), 0.001
                    )
                b.cylinder("chrome", (x, y + 0.045, -d / 2 + 0.018), 0.0055, 0.005, "z", 12)
            else:
                door.cylinder("led_blue", (0.065, dy * 0.29, 0.008), 0.0028, 0.003, "z", 8)
            if b.detail == "detail":
                for k in range(5):
                    door.beveled_box(
                        "stainless_brushed", (dx - 0.039, (k - 2) * 0.012, -0.011), (0.012, 0.007, 0.004), 0.001
                    )
            compartments.append(
                _batch4_compartment(
                    name,
                    f"Bay {index:02d}",
                    "locker",
                    (int((dx - 0.018) * 1000), int((dy - 0.022) * 1000), int((d - 0.052) * 1000)),
                    (x, y + 0.014, -0.009),
                    [node],
                )
            )
            actuators.append(_batch4_hinge(node, "y", -103, [name]))
    if not garment:
        b.beveled_box("bezel_dark", (0, h - 0.058, z), (0.26, 0.069, 0.019), 0.004)
        _batch4_label(b, "ASSET LOCKER", "TOUCH TO IDENTIFY", (0, h - 0.059, z + 0.010), 0.178, 0.045)
        _batch4_label(b, "RFID", "CARD", (0.109, h - 0.059, z + 0.010), 0.034, 0.029)
    _batch4_storage(b, compartments, actuators)
    return b


def smart_asset_locker_12() -> Builder:
    """900 × 1850 × 500 mm smart asset locker, typical 3-column, 4-row layout."""
    return _numbered_storage_locker(0.9, 1.85, 0.5, 4, 3, garment=False)


def esd_garment_locker() -> Builder:
    """900 × 1800 × 450 mm ESD garment locker, typical six-bay layout."""
    return _numbered_storage_locker(0.9, 1.8, 0.45, 2, 3, garment=True)


def laptop_charging_cart_16() -> Builder:
    """700 × 1000 × 550 mm 16-slot charging cart, typical 2-tier configuration."""
    b = Builder()
    w, d = 0.7, 0.55
    plinth = 0.095
    _batch4_cabinet(b, w, 0.878, d, plinth, rear_access=True)
    for x in (-0.292, 0.292):
        for z in (-0.209, 0.209):
            b.cylinder("rubber", (x, 0.039, z), 0.039, 0.031, "x", 18)
            b.cylinder("stainless_brushed", (x, 0.038, z), 0.013, 0.04, "x", 14)
            b.beveled_box("stainless_brushed", (x, 0.076, z), (0.031, 0.038, 0.042), 0.003)
            b.beveled_box("red_safety", (x, 0.063, z + 0.026), (0.023, 0.008, 0.02), 0.001)
    _batch4_door(b, "left_door", -0.333, 0.525, 0.259, 0.329, 0.817, window=True)
    _batch4_door(b, "right_door", 0.333, 0.525, 0.259, 0.329, 0.817, side=-1, window=True)
    rear = _batch4_door(b, "service_door", -0.33, 0.528, -0.259, 0.66, 0.814, face=-1)
    _batch4_label(rear, "CHARGE CART", "SERVICE PANEL", (0.337, 0.27, -0.007), 0.15, 0.039, face="-z")
    for x in (-0.30, 0.30):
        b.tube(
            "stainless_brushed",
            [(x, 0.919, -0.204), (x, 0.988, -0.204), (x, 0.988, 0.187), (x, 0.919, 0.187)],
            0.012,
            segments=12,
        )
    compartments = []
    for shelf in range(2):
        y = 0.137 + 0.36 * shelf
        b.beveled_box("powder_light_grey", (0, y - 0.009, -0.002), (0.665, 0.018, 0.49), 0.003)
        b.box("panel", (0, y + 0.247, -0.210), (0.639, 0.05, 0.031))
        for i in range(8):
            x = (i - 3.5) * 0.081
            if i > 0:
                b.beveled_box("powder_light_grey", (x - 0.0405, y + 0.147, 0.012), (0.006, 0.294, 0.401), 0.002)
            b.beveled_box("rubber", (x, y + 0.003, 0.012), (0.068, 0.006, 0.401), 0.001)
            b.box("bezel_dark", (x, y + 0.247, -0.191), (0.021, 0.013, 0.005))
            b.cylinder("led_green", (x + 0.016, y + 0.249, -0.189), 0.0024, 0.003, "z", 8)
            if b.detail == "detail":
                b.tube(
                    "plastic_matte_black",
                    [(x, y + 0.243, -0.187), (x, y + 0.229, -0.157), (x, y + 0.05, -0.157)],
                    0.0021,
                    segments=8,
                )
                for dx in (-0.027, 0.027):
                    b.cylinder("chrome", (x + dx, y + 0.242, -0.193), 0.002, 0.002, "z", 8)
            num = shelf * 8 + i + 1
            compartments.append(
                _batch4_compartment(
                    f"slot_{num:02d}",
                    f"Laptop {num:02d}",
                    "locker",
                    (72, 290, 400),
                    (x, y + 0.006, 0.012),
                    ["left_door" if x < 0 else "right_door"],
                )
            )
    _batch4_storage(
        b,
        compartments,
        [
            _batch4_hinge("left_door", "y", -109, [c["id"] for c in compartments if "left_door" in c["door_nodes"]]),
            _batch4_hinge("right_door", "y", 109, [c["id"] for c in compartments if "right_door" in c["door_nodes"]]),
            _batch4_hinge("service_door", "y", 105, []),
        ],
    )
    return b


def _batch4_tray_shell(b: Builder, w: float, d: float, h: float, wall: float, material: str) -> None:
    b.beveled_box(material, (0, wall / 2, 0), (w, wall, d), min(wall / 3, 0.004))
    for side in (-1, 1):
        b.beveled_box(material, (side * (w - wall) / 2, h / 2, 0), (wall, h, d), min(wall / 3, 0.004))
        b.beveled_box(material, (0, h / 2, side * (d - wall) / 2), (w - 2 * wall, h, wall), min(wall / 3, 0.004))


def esd_stackable_tote() -> Builder:
    """600 × 220 × 400 mm conductive Euro-footprint tote with split hinged lid."""
    b = Builder()
    _batch4_tray_shell(b, 0.6, 0.4, 0.207, 0.011, "plastic_matte_black")
    for x in (-0.274, 0.274):
        b.beveled_box("plastic_matte_grey", (x, 0.014, 0), (0.025, 0.023, 0.378), 0.003)
    for side in (-1, 1):
        for i in range(10):
            x = (i - 4.5) * 0.055
            b.beveled_box("powder_graphite", (x, 0.105, side * 0.192), (0.012, 0.174, 0.011), 0.002)
        lid = b.part("lid_left" if side < 0 else "lid_right", (side * 0.295, 0.210, 0))
        lid.beveled_box("plastic_matte_black", (-side * 0.1465, 0.003, 0), (0.292, 0.014, 0.398), 0.003)
        for z in (-0.144, 0.0, 0.144):
            lid.cylinder("stainless_brushed", (0, 0, z), 0.004, 0.02, "z", 12)
        if b.detail == "detail":
            for row in range(7):
                for col in range(5):
                    lid.beveled_box(
                        "plastic_matte_grey",
                        (-side * (0.034 + col * 0.053), -0.006, (row - 3) * 0.052),
                        (0.043, 0.004, 0.038),
                        0.001,
                    )
    _batch4_label(b, "ESD TOTE", "CONDUCTIVE 600 × 400", (0, 0.134, 0.2005), 0.119, 0.032)
    ids = ["contents"]
    _batch4_storage(
        b,
        # Usable floor between the two 25 mm runners (inner faces at x = ±0.2615).
        [_batch4_compartment("contents", "Tote", "tray", (520, 194, 376), (0, 0.011, 0), ["lid_left", "lid_right"])],
        [_batch4_hinge("lid_left", "z", 108, ids), _batch4_hinge("lid_right", "z", -108, ids)],
    )
    return b


def esd_component_organizer() -> Builder:
    """330 × 55 × 215 mm organizer with 24 removable 50 mm cell inserts."""
    b = Builder()
    _batch4_tray_shell(b, 0.330, 0.215, 0.047, 0.003, "plastic_matte_black")
    lid = b.part("lid", (0, 0.048, -0.104))
    lid.beveled_box("cabinet_glazing", (0, 0.003, 0.104), (0.329, 0.008, 0.209), 0.002)
    lid.beveled_box("plastic_matte_grey", (0, -0.003, 0.207), (0.043, 0.008, 0.007), 0.002)
    _batch4_label(lid, "24-CELL ORGANIZER", "ESD COMPONENT STORAGE", (0, 0.0075, 0.028), 0.143, 0.024, face="+y")
    compartments = []
    actuators = [_batch4_hinge("lid", "x", -105, [f"cell_{i:02d}" for i in range(1, 25)])]
    for row in range(4):
        for col in range(6):
            number = row * 6 + col + 1
            x, z = (col - 2.5) * 0.054, (row - 1.5) * 0.052
            node = b.part(f"insert_{number:02d}", (x, 0.003, z))
            _batch4_tray_shell(node, 0.0535, 0.0518, 0.036, 0.0008, "plastic_matte_grey")
            if b.detail == "detail":
                for sx in (-1, 1):
                    node.beveled_box("plastic_matte_black", (sx * 0.025, 0.019, 0), (0.002, 0.013, 0.022), 0.0006)
            compartments.append(
                _batch4_compartment(
                    f"cell_{number:02d}",
                    f"Cell {number:02d}",
                    "tray",
                    (50, 33, 50),
                    (0, 0.0008, 0),
                    ["lid"],
                    f"insert_{number:02d}",
                )
            )
            actuators.append(
                {"node": f"insert_{number:02d}", "kind": "detach", "axis": "y", "travel_m": 0.075, "requires": ["lid"]}
            )
    _batch4_storage(b, compartments, actuators)
    return b


def smd_reel_tower() -> Builder:
    """400 × 1200 × 400 mm ESD tower with slotted 7- and 13-inch reel decks.

    The decks are drawn empty: the reels are what users place there, so none is modelled inside a compartment.
    """
    b = Builder()
    for x in (-0.185, 0.185):
        for z in (-0.185, 0.185):
            b.beveled_box("powder_graphite", (x, 0.609, z), (0.03, 1.182, 0.03), 0.003)
            b.beveled_box("rubber", (x, 0.009, z), (0.03, 0.018, 0.03), 0.004)
    compartments = []
    for tier, y in enumerate((0.052, 0.425, 0.798)):
        b.beveled_box("powder_light_grey", (0, y - 0.008, 0), (0.374, 0.016, 0.381), 0.002)
        _batch4_label(b, f"REEL TIER {tier + 1}", "CONDUCTIVE STORAGE", (0, y - 0.008, 0.191), 0.144, 0.014)
        for j in range(9):
            x = (j - 4) * 0.039
            b.beveled_box("powder_graphite", (x, y + 0.022, 0), (0.009, 0.044, 0.335), 0.002)
            if b.detail == "detail":
                for z in (-0.15, -0.075, 0.0, 0.075, 0.15):
                    b.cylinder("chrome", (x, y + 0.044, z), 0.0024, 0.001, "y", 8)
        # Reels stand in the slots; anything else rests on the 44 mm dividers, up to the underside of the next
        # deck (0.313 m clear) or, on the top deck, the frame height.
        clear_mm = 310 if tier < 2 else 355
        compartments.append(
            _batch4_compartment(
                f"reels_{tier + 1}", f"Reel deck {tier + 1}", "shelf", (340, clear_mm, 348), (0, y + 0.044, -0.002), []
            )
        )
    _batch4_storage(b, compartments, [])
    return b


def rolling_hard_case() -> Builder:
    """560 × 360 × 230 mm rolling instrument case envelope with pull handle."""
    b = Builder()
    _batch4_tray_shell(b, 0.544, 0.216, 0.253, 0.012, "powder_graphite")
    _batch4_tray_shell(b, 0.512, 0.188, 0.242, 0.006, "plastic_matte_black")
    for x in (-0.228, 0.228):
        b.cylinder("rubber", (x, 0.040, -0.083), 0.040, 0.024, "x", 20)
        b.cylinder("stainless_brushed", (x, 0.040, -0.083), 0.013, 0.027, "x", 14)
    lid = b.part("lid", (0, 0.253, -0.105))
    lid.beveled_box("powder_graphite", (0, 0.054, 0.105), (0.560, 0.106, 0.220), 0.013)
    lid.beveled_box("rubber", (0, 0.002, 0.105), (0.514, 0.004, 0.186), 0.001)
    floor = 0.042
    b.beveled_box("plastic_matte_black", (0, 0.027, 0), (0.496, 0.030, 0.17), 0.002)
    for x in (-0.214, 0.224):
        b.beveled_box("plastic_matte_grey", (x, 0.054, 0), (0.052, 0.024, 0.163), 0.001)
    for z in (-0.062, 0.062):
        b.beveled_box("plastic_matte_grey", (0.005, 0.054, z), (0.386, 0.024, 0.038), 0.001)
    b.decal("foam_grid", textures.tex_storage_foam(), (0.005, floor + 0.0005, 0), 0.377, 0.083, face="+y")
    for x in (-0.172, 0.172):
        lid.beveled_box("stainless_brushed", (x, 0.014, 0.210), (0.037, 0.029, 0.005), 0.002)
        lid.beveled_box("powder_graphite", (x, 0.013, 0.214), (0.022, 0.022, 0.012), 0.003)
        for yy in (0.009, 0.025):
            lid.cylinder("chrome", (x, yy, 0.219), 0.004, 0.002, "z", 10)
        if b.detail == "detail":
            for i in range(5):
                b.cylinder("chrome", (x + (i - 2) * 0.005, 0.249, -0.105), 0.003, 0.004, "x", 10)
    b.cylinder("panel", (0.223, 0.221, 0.108), 0.010, 0.008, "z", 18)
    lid.tube(
        "rubber",
        [(-0.073, 0.070, 0.177), (-0.059, 0.069, 0.208), (0.059, 0.069, 0.208), (0.073, 0.070, 0.177)],
        0.012,
        segments=10,
    )
    handle = b.part("pull_handle", (0, 0.272, -0.101))
    for x in (-0.196, 0.196):
        b.beveled_box("plastic_matte_black", (x, 0.161, -0.101), (0.026, 0.175, 0.022), 0.003)
        handle.beveled_box("aluminum_brushed", (x, -0.095, 0), (0.013, 0.315, 0.012), 0.002)
    handle.beveled_box("rubber", (0, 0.070, 0), (0.417, 0.026, 0.027), 0.004)
    _batch4_storage(
        b,
        [_batch4_compartment("tray", "Foam tray", "tray", (370, 210, 80), (0.005, floor, 0), ["lid"])],
        [
            _batch4_hinge("lid", "x", -100, ["tray"]),
            {"node": "pull_handle", "kind": "slide", "axis": "y", "travel_m": 0.4},
        ],
    )
    return b


def lithium_battery_safe_cabinet() -> Builder:
    """600 × 1100 × 600 mm double-door charging enclosure, typical lab cabinet."""
    w, h, d = 0.6, 1.1, 0.6
    b = Builder()
    _batch4_cabinet(b, w, h - 0.035, d)
    b.beveled_box("powder_graphite", (0.188, h - 0.018, -0.19), (0.122, 0.036, 0.118), 0.004)
    b.cylinder("bezel_dark", (0.188, h - 0.004, -0.19), 0.043, 0.008, "y", 22)
    front = d / 2 - 0.018
    for sign, name in ((-1, "left"), (1, "right")):
        door = _batch4_door(b, name, sign * 0.286, 0.53, front, 0.281, 1.026, side=-sign, material="powder_light_grey")
        _batch4_label(door, "BATTERY CHARGING", "KEEP DOORS SHUT", (-sign * 0.132, 0.285, 0.007), 0.191, 0.047)
        for row in range(9):
            door.beveled_box("panel", (-sign * 0.14, -0.248 - row * 0.008, 0.007), (0.138, 0.004, 0.003), 0.001)
        if b.detail == "detail":
            for yy in (-0.363, 0.0, 0.363):
                door.cylinder("chrome", (-sign * 0.248, yy, -0.012), 0.005, 0.008, "z", 14)
                door.beveled_box("panel", (-sign * 0.251, yy - 0.014, -0.011), (0.043, 0.012, 0.006), 0.001)
    compartments = []
    for shelf, y in enumerate((0.052, 0.353, 0.654)):
        b.beveled_box("powder_graphite", (0, y - 0.010, 0), (0.571, 0.020, 0.541), 0.003)
        b.beveled_box("stainless_brushed", (0, y + 0.007, 0.264), (0.568, 0.014, 0.01), 0.002)
        for x in (-0.196, -0.064, 0.064, 0.196):
            b.beveled_box("panel", (x, y + 0.088, -0.26), (0.050, 0.048, 0.029), 0.003)
            for dx in (-0.008, 0.008):
                b.cylinder("bezel_dark", (x + dx, y + 0.084, -0.245), 0.003, 0.002, "z", 10)
            b.cylinder("stainless_brushed", (x, y + 0.098, -0.244), 0.003, 0.004, "z", 12)
        compartments.append(
            _batch4_compartment(
                f"charge_{shelf + 1}",
                f"Charging shelf {shelf + 1}",
                "shelf",
                # Clear of the outlet strip on the back wall (to z = -0.2455) and the front lip (from z = 0.259).
                (565, 275, 490),
                (0, y, 0.0075),
                ["left", "right"],
            )
        )
    ids = [item["id"] for item in compartments]
    _batch4_storage(b, compartments, [_batch4_hinge("left", "y", -112, ids), _batch4_hinge("right", "y", 112, ids)])
    return b


def esd_louvre_bin_wall() -> Builder:
    """1000 × 1000 × 200 mm louvred panel with four conductive hanging bin sizes."""
    b = Builder()
    b.beveled_box("powder_graphite", (0, 0.5, -0.083), (1.0, 1.0, 0.034), 0.009)
    for y in (0.019, 0.981):
        b.beveled_box("stainless_brushed", (0, y, -0.054), (0.969, 0.018, 0.021), 0.002)
    for row in range(18):
        yy = 0.034 + row * 0.053
        for col in range(9):
            xx = (col - 4) * 0.106
            if b.detail == "detail" or row % 2 == 0:
                b.rotated_box("steel", (xx, yy, -0.059), (0.079, 0.011, 0.015), rx=-0.31)
                if b.detail == "detail":
                    b.beveled_box("bezel_dark", (xx, yy + 0.007, -0.066), (0.08, 0.007, 0.002), 0.0005)
    compartments = []
    index = 1
    for row, (w, h, d, cols) in enumerate(
        ((0.216, 0.161, 0.165, 4), (0.184, 0.142, 0.150, 5), (0.152, 0.120, 0.126, 6), (0.118, 0.099, 0.110, 7))
    ):
        y = 0.062 + row * 0.227
        z = -0.065 + d / 2
        for col in range(cols):
            x = (col - (cols - 1) / 2) * (0.95 / cols)
            b.beveled_box("plastic_matte_black", (x, y, z), (w, 0.012, d), 0.004)
            for side in (-1, 1):
                b.beveled_box("plastic_matte_black", (x + side * (w - 0.008) / 2, y + h / 2, z), (0.008, h, d), 0.002)
            b.beveled_box("plastic_matte_black", (x, y + h / 2, -0.060), (w - 0.016, h, 0.010), 0.002)
            b.beveled_box(
                "plastic_matte_grey", (x, y + h * 0.18, z + d / 2 - 0.006), (w - 0.016, h * 0.36, 0.012), 0.002
            )
            label_z = z + d / 2 + 0.0004
            _batch4_label(b, "ESD BIN", "COMPONENTS", (x, y + h * 0.19, label_z), 0.072, 0.022)
            compartments.append(
                _batch4_compartment(
                    f"bin_{index:02d}",
                    f"Bin {index:02d}",
                    "tray",
                    (round((w - 0.016) * 1000), round((h - 0.009) * 1000), round((d - 0.022) * 1000)),
                    (x, y + 0.006, z),
                    [],
                )
            )
            index += 1
    _batch4_storage(b, compartments, [])
    return b


def co2_fire_extinguisher() -> Builder:
    """140 mm cylinder, 650 mm tall with horn and wall bracket, typical 5 kg CO₂ class."""
    b = Builder()
    x = -0.044
    b.cylinder("red_safety", (x, 0.242, 0), 0.070, 0.456, segments=36)
    b.frustum("red_safety", (x, 0.503, 0), 0.070, 0.030, 0.066, segments=36)
    b.cylinder("rubber", (x, 0.012, 0), 0.070, 0.024, segments=36)
    b.cylinder("red_safety", (x, 0.556, 0), 0.029, 0.039, segments=20)
    b.cylinder("gold", (x, 0.589, 0), 0.022, 0.035, segments=18)
    b.beveled_box("red_safety", (x - 0.020, 0.636, 0), (0.107, 0.028, 0.024), 0.004)
    b.beveled_box("panel", (x - 0.027, 0.611, 0), (0.084, 0.011, 0.024), 0.002)
    b.cylinder("stainless_brushed", (x + 0.009, 0.620, 0.011), 0.003, 0.032, "z", 12)
    b.rounded_collar(
        "chrome", (x + 0.009, 0.620, 0.030), (0.025, 0.023, 0.003), 0.008, 0.0025, axis="z", corner_segs=4
    )
    b.tube(
        "rubber",
        [(x + 0.015, 0.592, 0), (0.043, 0.575, 0), (0.086, 0.540, 0), (0.099, 0.431, 0), (0.105, 0.377, 0)],
        0.007,
        segments=12,
    )
    b.frustum("plastic_matte_black", (0.105, 0.295, 0), 0.043, 0.013, 0.173, segments=30)
    b.cylinder("bezel_dark", (0.105, 0.209, 0), 0.041, 0.003, segments=32)
    b.beveled_box("stainless_brushed", (x, 0.292, -0.080), (0.100, 0.33, 0.02), 0.004)
    for y in (0.167, 0.412):
        b.rounded_collar("powder_graphite", (x, y, 0), (0.145, 0.145, 0.010), 0.064, 0.003, axis="y", corner_segs=7)
        if b.detail == "detail":
            for xx in (x - 0.034, x + 0.034):
                b.cylinder("chrome", (xx, y, -0.069), 0.005, 0.004, "z", 16)
    b.beveled_box("red_safety", (x, 0.320, 0.061), (0.091, 0.151, 0.018), 0.008)
    b.decal("co2_safety_label", textures.tex_co2_extinguisher_label(), (x, 0.320, 0.0705), 0.085, 0.141)
    return b


STORAGE_BATCH_4: tuple[tuple[str, str, Callable[[], Builder]], ...] = (
    ("smart-key-cabinet-20", "Smart key cabinet, 20 keys", smart_key_cabinet_20),
    ("smart-key-cabinet-50", "Smart key cabinet, 50 keys", smart_key_cabinet_50),
    ("mechanical-key-cabinet-48", "Key cabinet with hook board, 48 hooks", mechanical_key_cabinet_48),
    ("smart-asset-locker-12", "Smart asset locker, 12 doors", smart_asset_locker_12),
    ("laptop-charging-cart-16", "Laptop charging cart, 16 slots", laptop_charging_cart_16),
    ("esd-stackable-tote", "ESD stackable tote with lid, 600 × 400 mm", esd_stackable_tote),
    ("esd-component-organizer", "ESD component organizer, 24 cells", esd_component_organizer),
    ("smd-reel-tower", "SMD reel storage tower", smd_reel_tower),
    ("rolling-hard-case", "Rolling hard case with pull handle", rolling_hard_case),
    ("lithium-battery-safe-cabinet", "Lithium battery charging safe cabinet", lithium_battery_safe_cabinet),
    ("esd-louvre-bin-wall", "Louvre panel with hanging bins", esd_louvre_bin_wall),
    ("esd-garment-locker", "ESD smock locker, 6 doors", esd_garment_locker),
    ("co2-fire-extinguisher", "CO₂ fire extinguisher with wall bracket", co2_fire_extinguisher),
)
