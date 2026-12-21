"""Lab furniture components."""

import math

from .. import textures
from ..storage_spec import STORAGE_SPEC_SCHEMA_VERSION
from .builder import Builder, _drawer_tray, _hollow_carcass
from .core_models import (
    _bench_outlets,
    _cabinet_hinge,
    _cam_lock,
    _drawer_fittings,
    _equipment_plate,
    _flush_screw,
    _pedestal,
    _storage_card,
    _storage_hinge,
    _storage_space,
)
from .instrument_parts import _chassis_screws

# --- Lab furniture components ------------------------------------------------------------------------------


def esd_corner_bench() -> Builder:
    """1800 × 1650 × 1400 mm L-shaped ESD electronics workstation, worktop at 900 mm."""
    b = Builder()
    w, d, top = 1.80, 1.40, 0.90
    main_d = 0.78
    wing_w = 0.72
    # Main bench along back (-z) + right return wing (+x, +z).
    back_z = -d / 2 + main_d / 2
    wing_x = w / 2 - wing_w / 2
    wing_z = d / 2 - (d - main_d) / 2
    # Steel legs with rubber leveling feet.
    leg_coords = (
        (-w / 2 + 0.05, -d / 2 + 0.05),
        (-w / 2 + 0.05, -d / 2 + main_d - 0.05),
        (w / 2 - 0.05, -d / 2 + 0.05),
        (w / 2 - wing_w + 0.05, d / 2 - 0.05),
        (w / 2 - 0.05, d / 2 - 0.05),
    )
    for lx, lz in leg_coords:
        b.cylinder("rubber", (lx, 0.01, lz), 0.028, 0.02)
        b.box("light_grey", (lx, (top - 0.04) / 2, lz), (0.05, top - 0.04, 0.05))
    # Worktop surfaces (L-shape) and grounded ESD mats.
    b.box("worktop", (0, top - 0.02, back_z), (w, 0.04, main_d))
    b.box("worktop", (wing_x, top - 0.02, wing_z), (wing_w, 0.04, d - main_d))
    b.box("esd_mat", (0, top + 0.002, back_z + 0.02), (w - 0.08, 0.004, main_d - 0.12))
    b.box("esd_mat", (wing_x, top + 0.002, wing_z), (wing_w - 0.08, 0.004, d - main_d - 0.06))
    b.box("led_green", (-w / 2 + 0.12, top + 0.006, -d / 2 + main_d - 0.05), (0.032, 0.006, 0.02))
    # Under-desk 3-drawer pedestal on the right wing.
    _pedestal(b, wing_x, 0.646, 0.05, 0.44, 0.81, 0.50)
    # Rear upright frame, perforated tool pegboard, upper shelf, power strip, and LED task bar.
    for ux in (-w / 2 + 0.05, 0.0, w / 2 - 0.05):
        b.box("light_grey", (ux, top + 0.375, -d / 2 + 0.04), (0.045, 0.75, 0.045))
    b.box("steel", (0, top + 0.34, -d / 2 + 0.05), (w - 0.14, 0.34, 0.018))  # tool pegboard
    b.box("steel", (0, top + 0.56, -d / 2 + 0.18), (w - 0.08, 0.024, 0.30))  # upper shelf
    b.box("led_white", (0, top + 0.72, -d / 2 + 0.26), (w - 0.26, 0.018, 0.038))
    b.box("light_grey", (0, top + 0.74, -d / 2 + 0.15), (w, 0.035, 0.28))  # overhead hood bar
    b.box("panel", (0, top + 0.10, -d / 2 + 0.06), (w - 0.18, 0.065, 0.045))
    for i in range(8):
        b.box("socket", (-0.70 + i * 0.20, top + 0.10, -d / 2 + 0.085), (0.052, 0.04, 0.004))
    if b.detail == "detail":
        _bench_outlets(b, top + 0.10, -d / 2 + 0.087)
        _equipment_plate(b, "ESD WORKSTATION", (-0.66, top - 0.02, back_z + main_d / 2))
        for row in range(6):
            for column in range(31):
                b.cylinder(
                    "cavity", ((column - 15) * 0.051, 1.114 + row * 0.05, -0.6408), 0.004, 0.0004, "z", segments=8
                )
    return b


def mobile_lab_cart() -> Builder:
    """900 × 980 × 600 mm rolling 3-tier ESD instrument trolley, top tray at 860 mm."""
    x: float
    z: float
    b = Builder()
    w, h, d = 0.90, 0.98, 0.60
    tray_y = (0.16, 0.51, 0.86)
    # 4 swivel casters standing on y = 0.
    for x in (-1, 1):
        for z in (-1, 1):
            cx, cz = x * (w / 2 - 0.06), z * (d / 2 - 0.06)
            b.cylinder("rubber", (cx, 0.04, cz), 0.04, 0.028, axis="x")
            b.box("steel", (cx, 0.09, cz), (0.032, 0.05, 0.032))
            b.cylinder("chrome", (cx, 0.50, cz), 0.018, 0.78)
    # Three lipped steel trays + ESD mat on top work surface.
    for y in tray_y:
        b.box("light_grey", (0, y, 0), (w - 0.04, 0.024, d - 0.04))
        b.box("steel", (0, y + 0.02, -d / 2 + 0.025), (w - 0.04, 0.03, 0.012))
        b.box("steel", (0, y + 0.02, d / 2 - 0.025), (w - 0.04, 0.03, 0.012))
    b.box("esd_mat", (0, 0.875, 0), (w - 0.08, 0.006, d - 0.08))
    # Push handle on +X end (rising to h = 0.98).
    for hz in (-d / 2 + 0.06, d / 2 - 0.06):
        b.cylinder("chrome", (w / 2 - 0.06, 0.92, hz), 0.016, 0.12)
    b.cylinder("chrome", (w / 2 - 0.06, h - 0.016, 0), 0.016, d - 0.10, axis="z")
    # Side-mounted 6-outlet power strip.
    b.box("panel", (-w / 2 + 0.015, 0.72, 0), (0.035, 0.06, d - 0.14))
    for i in range(5):
        b.box("socket", (-w / 2 - 0.004, 0.72, -0.18 + i * 0.09), (0.004, 0.032, 0.042))
    if b.detail == "detail":
        _equipment_plate(b, "ESD TROLLEY", (0, 0.88, d / 2 - 0.019))
        for x in (-0.39, 0.39):
            for z in (-0.24, 0.24):
                for side in (-1, 1):
                    b.cylinder("chrome", (x + side * 0.016, 0.04, z), 0.017, 0.004, "x")
                    b.beveled_box("steel", (x + side * 0.020, 0.065, z), (0.004, 0.074, 0.023), 0.001)
                    _flush_screw(b, (x + side * 0.022, 0.04, z), axis="x", sign=side, radius=0.006)
                b.beveled_box("rubber", (x, 0.087, z + 0.017), (0.028, 0.008, 0.045), 0.002)
        for y in tray_y:
            for x in (-0.39, 0.39):
                for z in (-0.24, 0.24):
                    b.rounded_collar(
                        "aluminum_brushed",
                        (x, y - 0.019, z),
                        (0.042, 0.014, 0.042),
                        0.004,
                        0.020,
                        axis="y",
                        corner_segs=4,
                    )
                    _flush_screw(b, (x, y - 0.019, z + 0.021), radius=0.003)
    return b


def fume_hood() -> Builder:
    """1520 × 2150 × 896 mm laboratory hood with a vertically sliding sash (typical class)."""
    b = Builder()
    w, h, d = 1.50, 2.15, 0.85
    deck_y = 0.90
    # Base chemical/filter storage cabinet.
    b.box("rubber", (0, 0.04, 0), (w - 0.04, 0.08, d - 0.06))
    _hollow_carcass(b, "light_grey", w, 0.7975, d, 0.08)
    doors = ["door_left", "door_right"]
    for side, name in zip((-1, 1), doors, strict=True):
        leaf = b.part(name, (side * 0.738, 0.48, 0.437))
        leaf.beveled_box("white_enclosure", (-side * 0.368, 0, 0), (0.736, 0.78, 0.02), 0.003)
        leaf.box("chrome", (-side * 0.683, 0.08, 0.016), (0.016, 0.18, 0.016))
        if b.detail == "detail":
            for sy in (-1, 1):
                _cabinet_hinge(leaf, sy * 0.30, -side, 0.02)
            _cam_lock(leaf, -side * 0.705, -0.06, 0.01)
    # Chemical-resistant dark phenolic work deck.
    b.box("frame", (0, deck_y, 0), (w + 0.02, 0.045, d + 0.02))
    # Upper hood enclosure (left, right, back, top plenum).
    wall_h = 1.05
    for side in (-1, 1):
        b.box("white_enclosure", (side * (w / 2 - 0.04), deck_y + wall_h / 2 + 0.02, 0), (0.08, wall_h, d))
    b.box("light_grey", (0, deck_y + wall_h / 2 + 0.02, -d / 2 + 0.04), (w - 0.14, wall_h, 0.08))
    b.box("white_enclosure", (0, h - 0.18, 0), (w, 0.20, d))
    # Vertical sash rides in front of the baffles, stopping below the plenum.
    sash = b.part("sash", (0, 0.958, 0.396))
    sash.box("cabinet_glazing", (0, 0.31, 0), (1.30, 0.62, 0.012))
    sash.beveled_box("chrome", (0, 0.005, 0.008), (1.306, 0.026, 0.032), 0.003)
    sash.box("frame", (0, 0.62, 0), (1.306, 0.016, 0.016))
    for side in (-1, 1):
        b.box("frame", (side * 0.663, 1.39, 0.396), (0.014, 0.94, 0.032))
        sash.box("steel", (side * 0.653, 0.31, 0), (0.006, 0.60, 0.018))
    b.beveled_box("steel", (0, 0.933, 0.412), (1.33, 0.021, 0.046), 0.008)
    if b.detail == "detail":
        for y in (1.11, 1.43, 1.75):
            b.beveled_box("powder_white", (0, y, -0.273), (1.33, 0.284, 0.014), 0.003)
            for sx in (-1, 1):
                b.box("steel", (sx * 0.58, y, -0.3125), (0.025, 0.26, 0.065))
                _chassis_screws(b, [(sx * 0.58, y + dy, -0.266) for dy in (-0.105, 0.105)])
        for x in (-0.71, 0.71):
            for i, mat in enumerate(("accent", "yellow_terminal", "red_terminal")):
                y = 1.08 + i * 0.14
                b.cylinder("chrome", (x, y, 0.431), 0.028, 0.012, "z")
                b.cylinder(mat, (x, y, 0.448), 0.022, 0.022, "z")
                b.box("socket", (x, y + 0.01, 0.460), (0.003, 0.014, 0.002))
            b.box("panel", (x, 1.706, 0.426), (0.064, 0.16, 0.002))
            for i in range(12):
                b.rounded_box("cavity", (x, 1.64 + i * 0.012, 0.428), (0.052, 0.005, 0.002), 0.002, corner_segs=2)
        for x in (-0.58, 0.58):
            b.tube(
                "chrome",
                [(x, 0.9225, -0.20), (x, 1.19, -0.20), (x, 1.23, -0.16), (x, 1.23, -0.05), (x, 1.20, -0.05)],
                0.008,
            )
        for i in range(30):
            b.box("cavity", (-0.58 + i * 0.04, 0.937, 0.435), (0.025, 0.003, 0.001))
    b.storage_spec = {
        "schema_version": 2,
        "compartments": [
            _storage_space("base", "Base cabinet", "locker", (0, 0.10, 0.01), (1440, 750, 810), *doors),
            _storage_space("work_area", "Extraction deck", "shelf", (0, 0.9225, 0.05), (1080, 380, 610)),
        ],
        "actuators": [
            _storage_hinge("door_left", -105, "base"),
            _storage_hinge("door_right", 105, "base"),
            {"node": "sash", "kind": "slide", "axis": "y", "travel_m": 0.28, "exclusive": False},
        ],
    }
    # Internal overhead task lighting & digital face-velocity airflow monitor.
    b.box("led_white", (0, deck_y + wall_h - 0.02, 0.05), (w - 0.32, 0.018, 0.08))
    b.beveled_box("bezel_dark", (w / 2 - 0.26, h - 0.18, d / 2 + 0.008), (0.30, 0.105, 0.014), bevel=0.003)
    b.decal(
        "fume_monitor",
        textures.tex_fume_hood_monitor(),
        (w / 2 - 0.26, h - 0.18, d / 2 + 0.016),
        0.27,
        0.092,
        face="+z",
        metallic=0.05,
        roughness=0.28,
        emissive=0.45,
    )
    # Top circular exhaust duct collar.
    b.cylinder("steel", (0, h - 0.04, -0.05), 0.14, 0.08)
    return b


def safety_cabinet() -> Builder:
    """1100 × 1650 × 500 mm OSHA/EN flammable & Li-ion battery safety cabinet with hinged doors and 4 shelves."""
    b = Builder()
    w, h, d = 1.10, 1.65, 0.50
    feet_h = 0.030
    wall, back, bottom, top = 0.032, 0.028, 0.060, 0.032
    # Leveling feet + hollow fire-rated double-wall yellow carcass with bottom spill sump.
    for x in (-1, 1):
        for z in (-1, 1):
            b.cylinder("rubber", (x * (w / 2 - 0.05), feet_h / 2, z * (d / 2 - 0.05)), 0.025, feet_h)
    _hollow_carcass(b, "fluke_yellow", w, h - feet_h, d, feet_h, wall=wall, back=back, bottom=bottom, top=top)
    inner_w = w - 2 * wall  # 1.036 m
    shelf_d = 0.432
    shelf_z = 0.008
    # 3 galvanized steel spill-catcher shelves above the bottom sump deck (y = 0.090).
    for sy in (0.470, 0.850, 1.230):
        b.box("steel", (0.0, sy, shelf_z), (inner_w - 0.008, 0.018, shelf_d))
    # Side flame-arrester vent bungs.
    for side in (-1, 1):
        b.cylinder("steel", (side * (w / 2 + 0.01), 0.35, 0.0), 0.032, 0.02, axis="x")
        b.cylinder("steel", (side * (w / 2 + 0.01), h - 0.30, 0.0), 0.032, 0.02, axis="x")

    b.box("fluke_yellow", (0, 0.116, 0.242), (inner_w, 0.052, 0.016))
    if b.detail == "detail":
        for sx in (-1, 1):
            for y in (0.35, h - 0.30):
                for i in range(-4, 5):
                    b.box("cavity", (sx * 0.5701, y + i * 0.005, 0), (0.0002, 0.003, 0.048 - abs(i) * 0.003))
            b.cylinder("copper", (sx * 0.555, 0.174, 0.17), 0.013, 0.01, "x")
            b.cylinder("steel", (sx * 0.563, 0.174, 0.17), 0.009, 0.006, "x", segments=6)
        for y in (0.470, 0.850, 1.230):
            for i in range(26):
                b.cylinder("cavity", (-0.475 + 0.038 * i, y + 0.0092, 0.208), 0.004, 0.0004, segments=8)

    # 2 hinged doors pivoted at outer vertical edges.
    door_w = w / 2 - 0.022  # 0.528 m
    door_h = h - 0.12
    door_t = 0.024
    door_cy = h / 2 + 0.02
    hinge_z = d / 2 + door_t / 2
    placard_png = textures.tex_safety_placard()
    for side, name in ((-1, "door_left"), (1, "door_right")):
        hinge_x = side * (w / 2 - 0.018)
        sign = -side
        dp = b.part(name, pivot=(hinge_x, door_cy, hinge_z))
        dp.beveled_box("fluke_yellow", (sign * door_w / 2, 0.0, 0.0), (door_w, door_h, door_t), bevel=0.004)
        dp.decal(
            f"safety_placard_{name}",
            placard_png,
            (sign * door_w / 2, h * 0.68 - door_cy, door_t / 2 + 0.0015),
            0.34,
            0.146,
            face="+z",
            metallic=0.04,
            roughness=0.42,
        )
        if side == 1:
            dp.beveled_box(
                "chrome",
                (sign * (door_w - 0.055), h * 0.50 - door_cy, door_t / 2 + 0.010),
                (0.026, 0.15, 0.022),
                bevel=0.003,
            )

        if b.detail == "detail":
            for y in (-0.66, 0.0, 0.66):
                _cabinet_hinge(dp, y, sign, door_t)
                # Return spring winds about the vertical pin.
                for turn in range(8):
                    dp.cylinder("chrome", (0, y + 0.043 + turn * 0.003, 0), 0.008, 0.002, segments=12)
            if side == 1:
                _cam_lock(dp, -0.473, -0.15, 0.012)
                dp.cylinder("steel", (-0.473, 0, -0.021), 0.006, door_h - 0.008)
                for y in (-0.70, 0, 0.70):
                    dp.box("panel", (-0.473, y, -0.016), (0.042, 0.026, 0.008))

    doors = ["door_left", "door_right"]
    levels = (
        ("shelf_1", "Shelf 1 (Sump deck)", 0.090, 365),
        ("shelf_2", "Shelf 2", 0.479, 360),
        ("shelf_3", "Shelf 3", 0.859, 360),
        ("shelf_4", "Shelf 4 (Top)", 1.239, 370),
    )
    b.storage_spec = {
        "schema_version": STORAGE_SPEC_SCHEMA_VERSION,
        "compartments": [
            {
                "id": cid,
                "label": label,
                "kind": "shelf",
                "width_mm": 1010,
                "depth_mm": 420,
                "height_mm": clear_h,
                "attach_to_node": None,
                "surface_origin_m": [0.0, top_y, shelf_z],
                "door_nodes": doors,
            }
            for cid, label, top_y, clear_h in levels
        ],
        "actuators": [
            {
                "node": "door_left",
                "kind": "hinge",
                "axis": "y",
                "open_angle_deg": -105.0,
                "covers_compartments": ["shelf_1", "shelf_2", "shelf_3", "shelf_4"],
            },
            {
                "node": "door_right",
                "kind": "hinge",
                "axis": "y",
                "open_angle_deg": 105.0,
                "covers_compartments": ["shelf_1", "shelf_2", "shelf_3", "shelf_4"],
            },
        ],
    }
    return b


def lab_chair() -> Builder:
    """620 × 1050 × 620 mm ESD ergonomic lab stool/chair on 5-star caster base."""
    b = Builder()
    # 5-star base spokes and casters standing on y = 0.
    for i in range(5):
        angle = 2 * math.pi * i / 5
        rx, rz = math.cos(angle) * 0.27, math.sin(angle) * 0.27
        for side in (-1, 1):
            b.cylinder("rubber", (rx + side * 0.012, 0.024, rz), 0.024, 0.013, axis="x", segments=16)
            b.cylinder("steel", (rx + side * 0.020, 0.024, rz), 0.012, 0.003, "x")
            if b.detail == "detail":
                _flush_screw(b, (rx + side * 0.02114, 0.024, rz), axis="x", sign=side, radius=0.003)
        b.box("frame", (rx, 0.041, rz), (0.011, 0.045, 0.019))
        b.rotated_box("frame", (rx / 2, 0.068, rz / 2), (0.28, 0.026, 0.032), ry=-angle)
    # Pneumatic chrome cylinder and circular footring (approximated with 10 segments).
    b.cylinder("chrome", (0, 0.34, 0), 0.026, 0.52)
    b.cylinder("frame", (0, 0.16, 0), 0.042, 0.18)
    for i in range(10):
        angle = 2 * math.pi * i / 10
        fx, fz = math.cos(angle) * 0.20, math.sin(angle) * 0.20
        b.rotated_box("chrome", (fx, 0.25, fz), (0.13, 0.016, 0.016), ry=-angle + math.pi / 2)
    for i in range(5):
        angle = 2 * math.pi * i / 5
        b.rotated_box(
            "chrome", (math.cos(angle) * 0.10, 0.25, math.sin(angle) * 0.10), (0.20, 0.012, 0.012), ry=-angle
        )
    # Contoured ESD seat cushion + armrests.
    b.box("frame", (0, 0.59, 0), (0.36, 0.03, 0.34))
    b.box("panel", (0, 0.635, 0.01), (0.46, 0.065, 0.44))
    for side in (-1, 1):
        b.box("frame", (side * 0.24, 0.72, 0.0), (0.024, 0.18, 0.03))
        b.box("rubber", (side * 0.25, 0.81, 0.02), (0.055, 0.024, 0.24))
    # Backrest spine and slightly angled ESD lumbar pad.
    b.box("frame", (0, 0.74, -0.21), (0.06, 0.28, 0.028))
    b.rotated_box("panel", (0, 0.90, -0.21), (0.42, 0.30, 0.05), rx=-0.10)
    if b.detail == "detail":
        _equipment_plate(b, "ESD SEATING", (0, 0.59, 0.17), 0.094)
        b.cylinder("chrome", (0.142, 0.558, 0.08), 0.005, 0.138, "x")
        b.box("steel", (0.083, 0.566, 0.08), (0.024, 0.018, 0.022))
        b.rounded_box("rubber", (0.205, 0.558, 0.08), (0.045, 0.018, 0.056), 0.008, axis="y")
    return b


def component_drawer_cabinet() -> Builder:
    """950 × 1450 × 580 mm 7-drawer heavy-duty ESD SMD/component storage cabinet with pull-out trays."""
    b = Builder()
    w, h, d = 0.95, 1.45, 0.58
    plinth_h = 0.07
    wall, back, bottom, top = 0.024, 0.022, 0.020, 0.024
    b.box("rubber", (0.0, plinth_h / 2, 0.0), (w - 0.04, plinth_h, d - 0.04))
    _hollow_carcass(b, "frame", w, h - plinth_h, d, plinth_h, wall=wall, back=back, bottom=bottom, top=top)
    b.box("esd_mat", (0.0, h + 0.003, 0.0), (w - 0.04, 0.006, d - 0.04))
    # Top front header rail carrying the central cylinder lock.
    b.box("frame", (0.0, h - 0.038, d / 2 - 0.014), (w - 2 * wall, 0.036, 0.028))
    b.cylinder("chrome", (w / 2 - 0.055, h - 0.038, d / 2 + 0.004), 0.012, 0.008, axis="z")

    if b.detail == "detail":
        b.box("chrome", (0.420, 0.746, -0.265), (0.018, 1.30, 0.006))
        b.box("cavity", (0.420, h - 0.038, 0.2982), (0.002, 0.015, 0.0004))
    # 7 full-width modular pull-out drawers (taller on bottom, shallower SMD drawers on top).
    heights = (0.24, 0.22, 0.20, 0.17, 0.15, 0.14, 0.13)
    gap = 0.006
    cursor = plinth_h + bottom + 0.004  # 0.094 m
    tray_w = 0.876
    tray_d = 0.516
    tray_z = -0.004
    compartments = []
    actuators = []
    for idx, dh in enumerate(heights):
        num = idx + 1
        node_name = f"drawer_{num}"
        dp = b.part(node_name, pivot=(0.0, round(cursor, 6), 0.0))
        surface_y = _drawer_tray(
            dp,
            tray_w=tray_w,
            tray_d=tray_d,
            tray_z=tray_z,
            side_h=min(dh - 0.028, 0.140),
            bottom_t=0.010,
            wall_t=0.010,
            tray_mat="steel",
            liner_mat="esd_mat",
        )
        _drawer_fittings(dp, num, tray_w, tray_d, tray_z, surface_y, 0.310)
        dp.box("steel", (0, 0.027, 0.272), (tray_w, 0.054, 0.036))
        face_mat = "dark_blue" if idx % 2 == 0 else "panel"
        dp.beveled_box(face_mat, (0.0, dh / 2, d / 2 + 0.010), (w - 0.056, dh - 0.006, 0.020), 0.003)
        dp.box("chrome", (0.0, dh * 0.74, d / 2 + 0.024), (w - 0.12, 0.022, 0.012))
        dp.box("socket", (0.0, dh * 0.74, d / 2 + 0.031), (w - 0.24, 0.011, 0.002))  # label strip
        suffix = " (Bottom)" if idx == 0 else " (Top)" if idx == len(heights) - 1 else ""
        compartments.append(
            {
                "id": node_name,
                "label": f"Drawer {num}{suffix}",
                "kind": "drawer",
                "width_mm": 846,
                "depth_mm": 486,
                "height_mm": round((dh - 0.020) * 1000),
                "attach_to_node": node_name,
                "surface_origin_m": [0.0, surface_y, tray_z],
                "door_nodes": [],
            }
        )
        actuators.append(
            {
                "node": node_name,
                "kind": "slide",
                "axis": "z",
                "travel_m": 0.38,
                "compartment_id": node_name,
            }
        )
        cursor += dh + gap

    b.storage_spec = {
        "schema_version": STORAGE_SPEC_SCHEMA_VERSION,
        "compartments": compartments,
        "actuators": actuators,
    }
    return b


def cable_tray_overhead() -> Builder:
    """1800 × 2200 × 650 mm overhead power/data service gantry bridge."""
    b = Builder()
    w, h, d = 1.80, 2.20, 0.65
    # Twin H-frame floor bases and vertical columns.
    for side in (-1, 1):
        cx = side * (w / 2 - 0.04)
        b.box("frame", (cx, 0.02, 0), (0.08, 0.04, d))
        for z in (-d / 2 + 0.08, d / 2 - 0.08):
            b.box("light_grey", (cx, h / 2, z), (0.055, h - 0.04, 0.055))
        b.box("light_grey", (cx, 0.88, 0), (0.045, 0.045, d - 0.10))  # bench-height tie bar
    # Overhead ladder cable tray with color-coded power (red) and network (blue) busways.
    b.box("steel", (0, h - 0.06, -0.14), (w, 0.06, 0.03))
    b.box("steel", (0, h - 0.06, 0.14), (w, 0.06, 0.03))
    for i in range(9):
        b.box("steel", (-0.72 + i * 0.18, h - 0.08, 0), (0.025, 0.02, 0.28))
    b.box("red_safety", (0, h - 0.03, -0.06), (w - 0.10, 0.04, 0.06))  # power busway
    b.box("accent", (0, h - 0.03, 0.06), (w - 0.10, 0.04, 0.06))  # network fiber/Cu tray
    # Twin suspended overhead LED work lights.
    for lx in (-0.42, 0.42):
        b.box("frame", (lx, h - 0.18, 0.0), (0.62, 0.03, 0.10))
        b.box("led_white", (lx, h - 0.20, 0.0), (0.58, 0.01, 0.08))
        for sx in (-1, 1):
            b.cylinder("steel", (lx + sx * 0.26, h - 0.1275, 0), 0.004, 0.075)
    _storage_card(b, "POWER", -0.45, 2.14, 0.155, 0.18)
    _storage_card(b, "DATA", 0.45, 2.14, 0.155, 0.18)
    if b.detail == "detail":
        for i in range(42):
            x = -0.82 + i * 0.04
            for sz in (-1, 1):
                b.rounded_box("cavity", (x, h - 0.063, sz * 0.1552), (0.025, 0.011, 0.0004), 0.005, corner_segs=3)
        for i in range(9):
            for sz in (-1, 1):
                b.box("rubber", (-0.72 + i * 0.18, h - 0.032, sz * 0.06), (0.013, 0.042, 0.064))
        for x in (-0.86, 0.86):
            for z in (-0.245, 0.245):
                for y in (0.13, 0.88, 2.12):
                    _chassis_screws(
                        b, [(x + dx, y + dy, z + 0.0275) for dx in (-0.014, 0.014) for dy in (-0.014, 0.014)]
                    )
    b.tube("rubber", [(-0.74, 1.76, 0), (-0.74, 2.07, 0), (-0.74, 2.12, -0.06), (-0.74, 2.15, -0.06)], 0.012)
    # Suspended vertical power/Ethernet drop box on left side.
    b.box("panel", (-w / 2 + 0.16, 1.48, 0.0), (0.10, 0.56, 0.10))
    for i in range(4):
        b.box("socket", (-w / 2 + 0.16, 1.30 + i * 0.10, 0.053), (0.05, 0.045, 0.004))
    return b
