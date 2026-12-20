"""Stations and embedded racks."""

import math

from .. import textures
from ..storage_spec import STORAGE_SPEC_SCHEMA_VERSION
from .builder import Builder, _hollow_carcass
from .core_models import (
    _cabinet_hinge,
    _cam_lock,
    _display_back,
    _pedestal,
    _storage_card,
    _storage_hinge,
    _storage_space,
    rack_zone,
)
from .instrument_parts import _fan_grille, _shrouded_banana_jack
from .parts import U_PITCH, _rail_cage_nuts, _vector_rj45

# Stations and embedded racks -------------------------------------------------------------------------------


def _rack_posts(b: Builder, units: int, bottom: float, depth: float, *, post_x: float = 0.2445) -> None:
    """Four 19-inch posts whose rails span exactly ``units`` × 44.45 mm from ``bottom``, with cage-nut holes."""
    span = units * U_PITCH
    cy = bottom + span / 2
    for sx in (-1, 1):
        for face in (-1, 1):
            z = face * (depth / 2 - 0.03)
            b.box("rail", (sx * post_x, cy, z), (0.03, span, 0.018))
            b.decal(
                "rack_scale",
                textures.rack_scale(units),
                (sx * post_x, cy, z + face * 0.0095),
                0.022,
                span,
                face="+z" if face > 0 else "-z",
            )


def tabletop_rack_6u() -> Builder:
    """530 × 400 × 400 mm benchtop 6U open frame with carry handles, for interfaces and power next to a DUT.

    Typical of 6U benchtop 19-inch frames (EIA-310 rails, 400 mm deep, carry handles on the top frame).
    """
    b = Builder()
    units, depth = 6, 0.40
    bottom = 0.05
    span = units * U_PITCH
    top = bottom + span
    b.extras["labmango_rack"] = rack_zone(units, bottom)
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * 0.235, 0.005, sz * (depth / 2 - 0.03)), 0.014, 0.01, segments=18)
        b.beveled_box("frame", (sx * 0.25, 0.03, 0), (0.04, 0.04, depth), 0.003)
        b.beveled_box("frame", (sx * 0.25, top + 0.02, 0), (0.04, 0.04, depth), 0.003)
        for sz in (-1, 1):
            b.beveled_box("frame", (sx * 0.255, bottom + span / 2, sz * (depth / 2 - 0.02)), (0.02, span, 0.04), 0.002)
        # Carry handle on each side rail.
        b.tube(
            "stainless_brushed",
            [
                (sx * 0.25, top + 0.04, -0.1),
                (sx * 0.25, top + 0.075, -0.07),
                (sx * 0.25, top + 0.075, 0.07),
                (sx * 0.25, top + 0.04, 0.1),
            ],
            0.009,
            segments=14,
        )
    for sz in (-1, 1):
        b.beveled_box("frame", (0, 0.03, sz * (depth / 2 - 0.02)), (0.47, 0.03, 0.03), 0.002)
        b.beveled_box("frame", (0, top + 0.02, sz * (depth / 2 - 0.02)), (0.47, 0.03, 0.03), 0.002)
    _rack_posts(b, units, bottom, depth, post_x=0.2365)
    b.beveled_box("panel", (0, top + 0.036, 0), (0.46, 0.008, depth - 0.06), 0.002)
    b.decal(
        "rack_identity",
        textures.lab_panel("Bench rack", "6U · 19 in", (), "#57c8f2", aspect=0.44 / 0.026),
        (0, top + 0.02, depth / 2 - 0.0045),
        0.44,
        0.026,
    )
    for i in range(12):
        b.box("cavity", (-0.2 + i * 0.0364, top + 0.0402, 0), (0.012, 0.0004, depth - 0.12))
    if b.detail == "detail":
        for sx in (-1, 1):
            for face in (-1, 1):
                # The holes are on the left of the printed scale when seen from each face.
                x = sx * 0.2365 - face * 0.0055
                _rail_cage_nuts(b, x, face * (depth / 2 - 0.0204), bottom, units, face, step=1)
            # Rubber grip sleeve on each handle and the frame's corner screws.
            b.cylinder("rubber", (sx * 0.25, top + 0.0745, 0), 0.0093, 0.11, "z", segments=16)
            for rib in range(9):
                b.cylinder("rubber", (sx * 0.25, top + 0.0745, (rib - 4) * 0.012), 0.0095, 0.003, "z", segments=18)
            for sz in (-1, 1):
                # Elastomer feet with a recessed screw fixing and a metal load-distribution washer.
                foot = sx * 0.235, 0.010, sz * (depth / 2 - 0.03)
                b.cylinder("satin_alloy", foot, 0.008, 0.002, segments=18)
                b.cylinder("cavity", (foot[0], 0.0112, foot[2]), 0.0025, 0.0004, segments=6)
                for y in (0.0452, top + 0.0402):
                    b.cylinder("chrome", (sx * 0.25, y, sz * (depth / 2 - 0.02)), 0.0045, 0.0004, segments=10)
    return b


def mobile_hil_rack_cart() -> Builder:
    """600 × 935 × 800 mm 16U mobile HIL rack on locking casters with an ESD worktop, PDU and cable rings."""
    b = Builder()
    w, d, units = 0.60, 0.80, 16
    bottom = 0.16
    span = units * U_PITCH
    top = bottom + span
    b.extras["labmango_rack"] = rack_zone(units, bottom)
    for sx in (-1, 1):
        for sz in (-1, 1):
            cx, cz = sx * (w / 2 - 0.06), sz * (d / 2 - 0.06)
            b.cylinder("rubber", (cx, 0.04, cz), 0.04, 0.03, axis="x", segments=20)
            b.cylinder("chrome", (cx, 0.04, cz), 0.012, 0.034, axis="x", segments=12)
            for fx in (-0.019, 0.019):
                b.box("steel", (cx + fx, 0.07, cz), (0.006, 0.05, 0.05))
            b.box("steel", (cx, 0.098, cz), (0.07, 0.008, 0.07))
            if sz > 0:
                b.box("red_safety", (cx, 0.075, cz + 0.035), (0.03, 0.006, 0.02))
    b.beveled_box("frame", (0, 0.128, 0), (w, 0.056, d), 0.004)
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.beveled_box(
                "frame", (sx * (w / 2 - 0.02), bottom + span / 2, sz * (d / 2 - 0.02)), (0.04, span, 0.04), 0.003
            )
        b.decal(
            "cart_side",
            textures.service_panel("side"),
            (sx * (w / 2 - 0.0036), bottom + span / 2, 0),
            d - 0.1,
            span - 0.02,
            face="+x" if sx > 0 else "-x",
            metallic=0.26,
        )
        b.box("panel", (sx * (w / 2 - 0.008), bottom + span / 2, 0), (0.008, span, d - 0.08))
        b.tube(
            "stainless_brushed",
            [
                (sx * (w / 2), top - 0.02, -0.12),
                (sx * (w / 2 + 0.02), top - 0.02, -0.1),
                (sx * (w / 2 + 0.02), top - 0.02, 0.1),
                (sx * (w / 2), top - 0.02, 0.12),
            ],
            0.011,
            segments=14,
        )
    _rack_posts(b, units, bottom, d)
    # A 52 mm slot above the full 16U zone leaves 42 mm clear over the keyboard mat.
    # Full-extension slides run outside the tray, flush with the inner faces of the top frame.
    b.beveled_box("frame", (0, top + 0.055, 0), (w, 0.006, d), 0.002)
    for sx in (-1, 1):
        b.beveled_box("frame", (sx * 0.287, top + 0.026, 0), (0.026, 0.052, d), 0.003)
    b.beveled_box("frame", (0, top + 0.026, -d / 2 + 0.02), (0.548, 0.052, 0.04), 0.003)
    tray = b.part("tray_keyboard")
    tray.box("steel", (0, top + 0.007, 0.034), (0.528, 0.004, 0.70))
    tray.box("rubber", (0, top + 0.0095, 0.03), (0.524, 0.001, 0.64))
    tray.beveled_box("bezel_dark", (0, top + 0.026, d / 2 - 0.008), (0.528, 0.046, 0.016), 0.002)
    tray.rounded_box("aluminum_brushed", (0, top + 0.026, d / 2), (0.2, 0.008, 0.001), 0.003, axis="x")
    for sx in (-1, 1):
        b.box("steel", (sx * 0.2715, top + 0.012, -0.02), (0.005, 0.014, d - 0.12))
        tray.box("steel", (sx * 0.2655, top + 0.012, 0.034), (0.003, 0.01, 0.70))
    # The ESD mat and its edge trims end at the same height: the cart's top is its work surface.
    b.beveled_box("esd_mat_green", (0, top + 0.061, 0.0), (w - 0.04, 0.006, d - 0.04), 0.001)
    for sz in (-1, 1):
        b.beveled_box("aluminum_brushed", (0, top + 0.0605, sz * (d / 2 - 0.01)), (w - 0.02, 0.007, 0.012), 0.001)
    # Rear vertical outlet strip and cable rings.
    b.beveled_box("bezel_dark", (0.2, bottom + span / 2, -d / 2 + 0.06), (0.05, span - 0.06, 0.045), 0.003)
    for i in range(10):
        y = bottom + 0.06 + i * (span - 0.12) / 9
        b.rounded_box("socket", (0.2, y, -d / 2 + 0.084), (0.036, 0.036, 0.004), 0.004, axis="z")
        b.box("led_green", (0.2, y + 0.024, -d / 2 + 0.084), (0.006, 0.003, 0.003))
    for i in range(4):
        y = bottom + 0.1 + i * (span - 0.2) / 3
        for sx in (-1, 1):
            b.rounded_collar(
                "bezel_dark", (sx * 0.27, y, d / 2 - 0.03), (0.05, 0.012, 0.05), 0.006, 0.02, axis="y", corner_segs=6
            )
    if b.detail == "detail":
        # Caster swivel plates and brakes, the strip's breaker and earthing stud, and the worktop's press studs.
        for sx in (-1, 1):
            for face in (-1, 1):
                x = sx * 0.2445 - face * 0.0055
                _rail_cage_nuts(b, x, face * (d / 2 - 0.0204), bottom, units, face, step=4)
            for sz in (-1, 1):
                cx, cz = sx * (w / 2 - 0.06), sz * (d / 2 - 0.06)
                for bx in (-0.026, 0.026):
                    for bz in (-0.026, 0.026):
                        b.cylinder("chrome", (cx + bx, 0.1025, cz + bz), 0.004, 0.001, segments=10)
        b.rounded_box("red_safety", (0.2, top - 0.02, -d / 2 + 0.083), (0.026, 0.014, 0.002), 0.002, axis="z")
        b.cylinder("gold", (0.2, bottom + 0.02, -d / 2 + 0.0835), 0.005, 0.002, "z", segments=12)
        for sx in (-1, 1):
            b.cylinder("chrome", (sx * 0.24, top + 0.064, d / 2 - 0.06), 0.005, 0.0004, segments=14)
            for i in range(12):
                tray.cylinder("chrome", (sx * 0.268, top + 0.012, -0.3 + i * 0.05), 0.002, 0.002, "x", segments=8)
    b.storage_spec = {
        "schema_version": 2,
        "compartments": [
            {
                "id": "worktop",
                "label": "ESD worktop",
                "kind": "shelf",
                "width_mm": 560,
                "depth_mm": 760,
                "height_mm": 400,
                "attach_to_node": None,
                "surface_origin_m": [0.0, round(top + 0.064, 4), 0.0],
                "door_nodes": [],
            },
            {
                "id": "tray_keyboard",
                "label": "Keyboard tray",
                "kind": "tray",
                "width_mm": 524,
                "depth_mm": 640,
                "height_mm": 40,
                "attach_to_node": "tray_keyboard",
                "surface_origin_m": [0.0, round(top + 0.01, 4), 0.03],
                "door_nodes": [],
            },
        ],
        "actuators": [
            {"node": "tray_keyboard", "kind": "slide", "axis": "z", "travel_m": 0.4, "compartment_id": "tray_keyboard"},
        ],
    }
    return b


def ecu_harness_test_board() -> Builder:
    """1200 × 1700 × 500 mm freestanding ECU harness board: perforated panel, ECUs, breakout and wired DIN strip."""
    b = Builder()
    w, h, d = 1.2, 1.7, 0.5
    for sx in (-1, 1):
        b.beveled_box("steel", (sx * 0.56, 0.02, 0), (0.06, 0.04, d), 0.004)
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * 0.56, 0.003, sz * (d / 2 - 0.03)), 0.02, 0.006, segments=16)
        b.beveled_box("steel", (sx * 0.56, (h + 0.04) / 2, 0), (0.05, h - 0.04, 0.05), 0.004)
    panel_y0, panel_y1 = 0.45, 1.65
    panel_h = panel_y1 - panel_y0
    pc = panel_y0 + panel_h / 2
    b.box("light_grey", (0, pc, 0), (w - 0.13, panel_h, 0.012))
    perf = textures.tex_rack_perforated_door()
    for face, z in (("+z", 0.0065), ("-z", -0.0065)):
        b.decal("harness_perf", perf, (0, pc, z), w - 0.15, panel_h - 0.02, face=face, metallic=0.25)
    b.beveled_box("steel", (0, h - 0.025, 0), (w - 0.06, 0.05, 0.05), 0.004)
    b.beveled_box("worktop", (0, 0.42, 0.12), (w - 0.13, 0.025, 0.24), 0.003)
    # Three ECUs with finned lids and header connectors.
    ecu_y = 1.35
    for i, x in enumerate((-0.36, 0.0, 0.36)):
        ew, eh = 0.2, 0.15
        b.beveled_box("cast_aluminum", (x, ecu_y, 0.03), (ew, eh, 0.04), 0.004)
        for f in range(8):
            b.box("cast_aluminum", (x - ew / 2 + 0.02 + f * 0.023, ecu_y, 0.054), (0.006, eh - 0.02, 0.008))
        for cx in (-0.045, 0.045):
            b.beveled_box(
                "bezel_dark" if cx < 0 else "fakra_blue",
                (x + cx, ecu_y - eh / 2 - 0.012, 0.03),
                (0.07, 0.024, 0.03),
                0.002,
            )
        b.decal(
            f"ecu_label_{i}",
            textures.lab_panel(f"ECU {i + 1}", "12 V · DUT", (), "#ffb347", light=True, aspect=4.0),
            (x, ecu_y + eh / 2 - 0.02, 0.0505),
            0.16,
            0.04,
        )
    # DIN rail with terminal blocks, fuses and a breakout box.
    din_y = 0.85
    b.box("steel", (0, din_y, 0.012), (w - 0.2, 0.035, 0.008))
    term_mats = ("light_grey", "red_terminal", "usb_blue", "light_grey", "yellow_terminal", "green_terminal")
    for i in range(36):
        x = -0.48 + i * 0.0165
        b.box(term_mats[i % len(term_mats)], (x, din_y, 0.035), (0.0155, 0.06, 0.04))
        b.cylinder("chrome", (x, din_y + 0.02, 0.0555), 0.004, 0.002, axis="z", segments=8)
    b.beveled_box("light_grey", (0.0, 1.05, 0.015), (w - 0.2, 0.06, 0.03), 0.002)
    for i in range(30):
        b.box("cavity", (-0.48 + i * 0.033, 1.07, 0.0305), (0.012, 0.025, 0.001))
    b.beveled_box("bezel_dark", (0.38, 0.62, 0.035), (0.26, 0.12, 0.06), 0.004)
    for row in range(2):
        for col in range(8):
            _shrouded_banana_jack(
                b,
                0.29 + col * 0.026,
                0.6 + row * 0.04,
                0.065,
                ("red_terminal", "bezel_dark", "yellow_terminal", "accent")[(row + col) % 4],
            )
    # Harness bundles from the ECU connectors down to the terminal strip.
    colors = ("bezel_dark", "red_terminal", "usb_blue", "yellow_terminal", "segger_green")
    for i, x in enumerate((-0.36, 0.0, 0.36)):
        for j, cx in enumerate((-0.045, 0.045)):
            start = (x + cx, ecu_y - 0.087 - 0.012, 0.03)
            end = (-0.42 + (i * 2 + j) * 0.17, din_y + 0.03, 0.035)
            mid = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2 + 0.02, 0.09)
            b.tube(
                colors[(i * 2 + j) % len(colors)],
                [start, (start[0], start[1] - 0.05, 0.06), mid, (end[0], end[1] + 0.06, 0.06), end],
                0.006,
                segments=10,
            )
    b.beveled_box("light_grey", (-0.36, 0.5, 0.12), (0.26, 0.11, 0.18), 0.004)
    b.decal(
        "harness_psu",
        textures.lab_panel("12 V supply", "40 A", (), "#6ef2c0", aspect=3.0),
        (-0.36, 0.5, 0.2105),
        0.24,
        0.08,
    )
    return b


def battery_test_cabinet() -> Builder:
    """916 × 2075 × 744 mm vented battery test cabinet including the front hardware and beacon: glazed doors, cell fixture shelves and status beacon."""
    b = Builder()
    w, h_body, d = 0.9, 1.85, 0.7
    plinth = 0.06
    b.beveled_box("bezel_dark", (0, plinth / 2, 0), (w - 0.02, plinth, d - 0.02), 0.004)
    _hollow_carcass(b, "light_grey", w, h_body, d, plinth)
    top = plinth + h_body
    shelf_ys = (plinth + 0.35, plinth + 0.8, plinth + 1.25)
    inner_w = w - 0.044
    for y in shelf_ys:
        b.box("steel", (0, y, 0.01), (inner_w, 0.02, d - 0.06))
        # Empty cell fixtures: 3 mm pads with sprung contacts. The cells are what users place on the shelf.
        for col in range(8):
            for row in range(3):
                x = -0.33 + col * 0.094
                z = -0.18 + row * 0.12
                b.box("bezel_dark", (x, y + 0.0115, z), (0.05, 0.003, 0.05))
                if b.detail == "detail":
                    b.cylinder("chrome", (x, y + 0.0132, z), 0.008, 0.0006, segments=8)  # 0.5 mm proud of the pad
        # Bus bar along the back wall, behind the shelf's usable depth (which ends at z = -0.310).
        b.box("copper", (0, y + 0.1, -0.322), (inner_w - 0.1, 0.006, 0.012))
    b.box("light_grey", (0, top - 0.065, d / 2 - 0.005), (w - 0.044, 0.13, 0.01))
    b.decal(
        "cab_header",
        textures.lab_panel("Battery test", "Cells · vented · 2 h fire rated", (), "#ff6f61", aspect=(w - 0.06) / 0.1),
        (0, top - 0.06, d / 2 + 0.0006),
        w - 0.06,
        0.1,
    )
    _fan_grille(b, 0.0, top + 0.002, 0.0, 0.08, face=1)
    b.rounded_box("bezel_dark", (0, top + 0.004, 0.0), (0.2, 0.004, 0.2), 0.01, axis="y")
    beacon_x = w / 2 - 0.08
    b.cylinder("bezel_dark", (beacon_x, top + 0.02, 0.2), 0.02, 0.04, segments=20)
    for i, mat in enumerate(("led_green", "led_amber", "led_red")):
        b.cylinder(mat, (beacon_x, top + 0.058 + i * 0.036, 0.2), 0.024, 0.034, segments=20)
    b.cylinder("bezel_dark", (beacon_x, top + 0.16, 0.2), 0.022, 0.01, segments=20)
    b.decal("cab_placard", textures.tex_safety_placard(), (w / 2 + 0.0006, top - 0.3, 0.0), 0.24, 0.24, face="+x")
    door_w = (w - 0.004) / 2
    door_h = h_body - 0.13
    door_cy = plinth + door_h / 2 + 0.005
    doors = {}
    for name, sign in (("door_left", -1), ("door_right", 1)):
        doors[name] = 110 * sign
        part = b.part(name, (sign * w / 2, door_cy, d / 2 + 0.012))
        cx = -sign * door_w / 2
        # Open the sightline all the way through to the test fixtures.
        for edge in (-1, 1):
            part.box("light_grey", (cx + edge * (door_w / 2 - 0.03), 0, 0), (0.06, door_h, 0.022))
        part.box("light_grey", (cx, -0.53, 0), (door_w - 0.12, 0.66, 0.022))
        part.box("light_grey", (cx, 0.78, 0), (door_w - 0.12, 0.16, 0.022))
        part.box("cabinet_glazing", (cx, 0.25, 0), (door_w - 0.12, 0.90, 0.004))
        if b.detail == "detail":
            part.rounded_collar("rubber", (cx, 0.25, 0), (door_w - 0.12, 0.90, 0.012), 0.009, 0.012)
            _cam_lock(part, -sign * (door_w - 0.033), -0.14, 0.011)
        for i in range(10):
            part.box("cavity", (cx, -0.55 + i * 0.03, 0.0115), (door_w - 0.14, 0.01, 0.002))
        hx = -sign * (door_w - 0.04)
        part.beveled_box("bezel_dark", (hx, 0.0, 0.02), (0.03, 0.2, 0.02), 0.003)
        part.box("aluminum_brushed", (hx, -0.02, 0.031), (0.01, 0.12, 0.002))
        for hy in (-0.8, 0.0, 0.8):
            part.cylinder("chrome", (0, hy, 0), 0.008, 0.06, segments=12)
    b.storage_spec = {
        "schema_version": STORAGE_SPEC_SCHEMA_VERSION,
        "compartments": [
            {
                "id": f"shelf_{index + 1}",
                "label": f"Cell shelf {index + 1}",
                "kind": "shelf",
                "width_mm": round(inner_w * 1000),
                "height_mm": 430,
                "depth_mm": round((d - 0.06) * 1000),
                "attach_to_node": None,
                "surface_origin_m": [0.0, round(y + 0.01, 4), 0.01],
                "door_nodes": list(doors),
            }
            for index, y in enumerate(shelf_ys)
        ],
        "actuators": [
            {
                "node": node,
                "kind": "hinge",
                "axis": "y",
                "open_angle_deg": angle,
                "covers_compartments": [f"shelf_{i + 1}" for i in range(len(shelf_ys))],
            }
            for node, angle in doors.items()
        ],
    }
    return b


_HIL_DESK_SURFACE = 0.743
_HIL_DESK_HEIGHT = 1.32


def hil_operator_workstation() -> Builder:
    """1800 × 1320 × 800 mm HIL operator desk with a 12U bay under the worktop, drawer pedestal and two monitors."""
    b = Builder()
    w, d = 1.8, 0.8
    top_t = 0.03
    worktop_y = _HIL_DESK_SURFACE - 0.003 - top_t / 2
    for sx in (-1, 1):
        x = sx * (w / 2 - 0.04)
        b.beveled_box("steel", (x, 0.02, 0), (0.07, 0.04, d - 0.04), 0.004)
        b.beveled_box(
            "steel", (x, (worktop_y - top_t / 2 + 0.04) / 2, -0.1), (0.07, worktop_y - top_t / 2 - 0.04, 0.07), 0.004
        )
        b.beveled_box("steel", (x, worktop_y - top_t / 2 - 0.03, 0), (0.06, 0.06, d - 0.08), 0.004)
    b.beveled_box("steel", (0, worktop_y - top_t / 2 - 0.05, -d / 2 + 0.06), (w - 0.1, 0.06, 0.04), 0.004)
    b.beveled_box("worktop", (0, worktop_y, 0), (w, top_t, d), 0.004)
    b.box("esd_mat", (0, _HIL_DESK_SURFACE - 0.0015, 0.05), (w - 0.1, 0.003, d - 0.2))
    # 12U bay on the right, under the worktop.
    bay_x = 0.55
    bay_bottom = 0.08
    b.beveled_box("bezel_dark", (bay_x, 0.04, 0), (0.56, 0.08, d - 0.1), 0.004)
    for sx in (-1, 1):
        b.box(
            "bezel_dark",
            (bay_x + sx * 0.27, (worktop_y - top_t / 2 + 0.08) / 2, 0),
            (0.02, worktop_y - top_t / 2 - 0.08, d - 0.1),
        )
    for sx in (-1, 1):
        b.box("rail", (bay_x + sx * 0.2365, bay_bottom + 6 * U_PITCH, d / 2 - 0.08), (0.03, 12 * U_PITCH, 0.012))
    for i, (key, units) in enumerate((("hil-io-chassis", 3), ("programmable-power-shelf", 2))):
        uy = bay_bottom + 0.02 + sum((3, 2)[:i]) * U_PITCH * 1.2 + units * U_PITCH / 2
        b.box("panel", (bay_x, uy, d / 2 - 0.07), (0.483, units * U_PITCH - 0.001, 0.004))
        b.decal(
            f"bay_face_{i}",
            textures.equipment_face(key, units, "vent"),
            (bay_x, uy, d / 2 - 0.0675),
            0.43,
            units * U_PITCH - 0.006,
        )
    # Drawer pedestal on the left.
    ped_x = -0.6
    _pedestal(b, ped_x, 0.35, 0.02, 0.42, 0.56, 0.60)
    # Monitor post, arm and two displays.
    post_z = -d / 2 + 0.08
    b.cylinder("aluminum_brushed", (0, _HIL_DESK_SURFACE + 0.25, post_z), 0.02, 0.5, segments=24)
    b.rounded_box("bezel_dark", (0, _HIL_DESK_SURFACE + 0.004, post_z), (0.12, 0.008, 0.08), 0.01, axis="y")
    b.beveled_box("bezel_dark", (0, _HIL_DESK_SURFACE + 0.4, post_z + 0.04), (0.6, 0.03, 0.03), 0.004)
    screen = textures.lab_screen("HIL run · ECU 3", ("CAN 2  412 msg/s  0 err", "U_BAT 13.8 V  I 4.2 A"), "#7ef2c4")
    mon_w, mon_h = 0.62, 0.37
    mon_cy = _HIL_DESK_HEIGHT - mon_h / 2 - 0.004
    for i, sx in enumerate((-1, 1)):
        mx = sx * 0.33
        b.rounded_box("bezel_dark", (mx, mon_cy, post_z + 0.08), (mon_w, mon_h + 0.008, 0.03), 0.008, axis="z")
        b.decal(
            f"hil_monitor_{i}",
            screen,
            (mx, mon_cy + 0.006, post_z + 0.0955),
            mon_w - 0.03,
            (mon_w - 0.03) * 9 / 16,
            emissive=0.5,
            roughness=0.2,
        )
        b.beveled_box("bezel_dark", (mx, mon_cy, post_z + 0.055), (0.12, 0.12, 0.03), 0.004)
    b.rounded_box("bezel_dark", (-0.05, _HIL_DESK_SURFACE + 0.012, 0.2), (0.44, 0.024, 0.14), 0.006, axis="y")
    for row in range(5):
        for col in range(14):
            b.box(
                "satin_alloy",
                (-0.23 + col * 0.0265, _HIL_DESK_SURFACE + 0.025, 0.15 + row * 0.024),
                (0.022, 0.004, 0.02),
            )
    b.rounded_box("bezel_dark", (0.28, _HIL_DESK_SURFACE + 0.012, 0.22), (0.06, 0.024, 0.1), 0.02, axis="y")
    if b.detail == "detail":
        for sx in (-1, 1):
            _display_back(b, mon_cy, post_z + 0.065, post_z + 0.04, x=sx * 0.33)
    return b


def pegboard_tool_wall() -> Builder:
    """1200 × 1900 × 500 mm freestanding pegboard with hooked hand tools, wire spools and parts bins."""
    b = Builder()
    w, h, d = 1.2, 1.9, 0.5
    for sx in (-1, 1):
        b.beveled_box("steel", (sx * 0.57, 0.02, 0), (0.06, 0.04, d), 0.004)
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * 0.57, 0.003, sz * (d / 2 - 0.03)), 0.02, 0.006, segments=16)
        b.beveled_box("steel", (sx * 0.57, h / 2, 0), (0.05, h - 0.04, 0.05), 0.004)
    b.beveled_box("steel", (0, h - 0.02, 0), (w - 0.04, 0.04, 0.05), 0.004)
    b.decal(
        "tool_wall_sign",
        textures.lab_panel("Tool wall", "return tools after use", (), "#ffd23f", aspect=(w - 0.1) / 0.036),
        (0, h - 0.02, 0.0256),
        w - 0.1,
        0.036,
    )
    y0, y1 = 0.7, 1.85
    pc = (y0 + y1) / 2
    b.box("light_grey", (0, pc, 0), (w - 0.1, y1 - y0, 0.01))
    perf = textures.tex_rack_perforated_door()
    for face, z in (("+z", 0.0055), ("-z", -0.0055)):
        b.decal("pegboard", perf, (0, pc, z), w - 0.12, y1 - y0 - 0.02, face=face, metallic=0.25)
    b.beveled_box("worktop", (0, 0.68, 0.11), (w - 0.1, 0.025, 0.22), 0.003)
    for i, mat in enumerate(("bin_blue", "bin_orange", "bin_blue", "bin_orange", "bin_blue", "bin_orange")):
        x = -0.45 + i * 0.18
        b.beveled_box(mat, (x, 0.6975, 0.09), (0.15, 0.010, 0.16), 0.002)
        for sign in (-1, 1):
            b.box(mat, (x + sign * 0.071, 0.746, 0.09), (0.008, 0.087, 0.16))
        b.box(mat, (x, 0.746, 0.014), (0.134, 0.087, 0.008))
        b.box(mat, (x, 0.731, 0.166), (0.134, 0.057, 0.008))
        _storage_card(b, f"B{i + 1:02d}", x, 0.73, 0.17, 0.08)
    b.storage_spec = {
        "schema_version": 1,
        "compartments": [
            _storage_space(
                f"bin_{i + 1}", f"Parts bin {i + 1}", "tray", (-0.45 + i * 0.18, 0.7025, 0.09), (132, 85, 142)
            )
            for i in range(6)
        ],
        "actuators": [],
    }
    for i in range(7):
        x = -0.48 + i * 0.12
        b.cylinder("chrome", (x, 1.72, 0.04), 0.003, 0.08, axis="z", segments=8)
        b.cylinder(("red_terminal", "yellow_terminal", "accent")[i % 3], (x, 1.62, 0.07), 0.011, 0.1, segments=16)
        b.cylinder("chrome", (x, 1.52, 0.07), 0.0028, 0.1, segments=8)
    for i in range(4):
        x = -0.4 + i * 0.27
        b.cylinder("chrome", (x, 1.38, 0.04), 0.003, 0.08, axis="z", segments=8)
        for side in (-1, 1):
            b.rotated_box("steel", (x + side * 0.012, 1.34, 0.07), (0.01, 0.08, 0.006), rz=side * 0.12)
            b.rotated_box(
                "red_terminal" if i % 2 else "usb_blue",
                (x + side * 0.024, 1.25, 0.07),
                (0.016, 0.11, 0.012),
                rz=side * 0.2,
            )
        b.cylinder("chrome", (x, 1.36, 0.07), 0.006, 0.012, axis="z", segments=12)
    for i, mat in enumerate(("red_terminal", "bezel_dark", "segger_green", "yellow_terminal", "usb_blue")):
        x = -0.44 + i * 0.22
        b.cylinder("chrome", (x, 1.02, 0.04), 0.004, 0.12, axis="z", segments=8)
        for sign in (-1, 1):
            b.cylinder("white_enclosure", (x, 1.02, 0.08 + sign * 0.023), 0.05, 0.006, axis="z", segments=20)
        b.cylinder(mat, (x, 1.02, 0.08), 0.042, 0.04, axis="z", segments=20)
        b.cylinder("white_enclosure", (x, 1.02, 0.08), 0.014, 0.054, axis="z", segments=16)
        if b.detail == "detail":
            for j in range(12):
                angle = j * math.pi / 6
                b.cylinder(
                    "cavity",
                    (x + 0.034 * math.cos(angle), 1.02 + 0.034 * math.sin(angle), 0.1063),
                    0.006,
                    0.0006,
                    "z",
                    segments=10,
                )
    return b


def cable_harness_rack() -> Builder:
    """1000 × 1600 × 550 mm mobile cable rack: hanging coiled test leads and harnesses, reels on the base shelf."""
    b = Builder()
    w, h, d = 1.0, 1.6, 0.55
    for sx in (-1, 1):
        for sz in (-1, 1):
            cx, cz = sx * (w / 2 - 0.06), sz * (d / 2 - 0.06)
            b.cylinder("rubber", (cx, 0.035, cz), 0.035, 0.026, axis="x", segments=18)
            b.box("steel", (cx, 0.075, cz), (0.06, 0.012, 0.06))
    b.beveled_box("steel", (0, 0.1, 0), (w, 0.03, d), 0.004)
    b.beveled_box("worktop", (0, 0.12, 0), (w - 0.04, 0.012, d - 0.04), 0.002)
    for sx in (-1, 1):
        x = sx * (w / 2 - 0.025)
        for sz in (-1, 1):
            b.rotated_box("steel", (x, (h + 0.115) / 2, sz * 0.12), (0.04, h - 0.1, 0.04), rx=-sz * 0.12)
        b.beveled_box("steel", (x, h - 0.02, 0), (0.05, 0.04, 0.1), 0.004)
    b.beveled_box("steel", (0, h - 0.02, 0), (w - 0.04, 0.04, 0.04), 0.004)
    b.decal(
        "cable_rack_sign",
        textures.lab_panel(
            "Test leads & harnesses", "hang coiled · label both ends", (), "#46d39a", aspect=(w - 0.1) / 0.032
        ),
        (0, h - 0.02, 0.0206),
        w - 0.1,
        0.032,
    )
    colors = ("bezel_dark", "red_terminal", "usb_blue", "yellow_terminal", "segger_green", "light_grey")
    for level, y in enumerate((1.5, 1.15, 0.8)):
        b.cylinder("chrome", (0, y, 0), 0.014, w - 0.04, axis="x", segments=20)
        for i in range(7):
            x = -0.39 + i * 0.13
            r = 0.05 + 0.01 * ((i + level) % 3)
            loop = [
                (
                    x + 0.008 * math.sin(k * 0.9),
                    y - r + r * math.cos(k * math.tau / 16),
                    r * math.sin(k * math.tau / 16),
                )
                for k in range(17)
            ]
            for turn in range(2):
                b.tube(
                    colors[(i + level) % len(colors)],
                    [(px + turn * 0.008, py, pz) for px, py, pz in loop],
                    0.0035,
                    segments=8,
                    capped=False,
                )
            b.box("white_enclosure", (x, y - 2 * r - 0.012, 0.0), (0.03, 0.02, 0.002))
    for i in range(3):
        x = -0.3 + i * 0.3
        b.cylinder("light_grey", (x, 0.25, 0), 0.12, 0.012, axis="x", segments=32)
        b.cylinder(colors[i + 1], (x, 0.25, 0), 0.1, 0.1, axis="x", segments=32)
        b.cylinder("light_grey", (x, 0.25, 0), 0.035, 0.114, axis="x", segments=20)
        b.cylinder("light_grey", (x + 0.056, 0.25, 0), 0.12, 0.012, axis="x", segments=32)
    return b


def device_charging_locker() -> Builder:
    """900 × 1800 × 500 mm sixteen-bay DUT charging locker with glazed doors, bay LEDs and a status header."""
    b = Builder()
    w, h_body, d = 0.9, 1.72, 0.5
    plinth = 0.08
    b.beveled_box("bezel_dark", (0, plinth / 2, 0), (w - 0.02, plinth, d - 0.02), 0.004)
    _hollow_carcass(b, "white_enclosure", w, h_body, d, plinth)
    top = plinth + h_body
    header_h = 0.16
    b.beveled_box("bezel_dark", (0, top - header_h / 2, d / 2 + 0.006), (w - 0.02, header_h - 0.01, 0.012), 0.003)
    b.decal(
        "locker_header",
        textures.lab_panel(
            "DUT charging locker", "16 bays · USB-C PD", (), "#4aa3ff", aspect=(w - 0.06) / (header_h - 0.04)
        ),
        (0, top - header_h / 2, d / 2 + 0.0125),
        w - 0.06,
        header_h - 0.04,
    )
    cells = []
    hinges = []
    pitch_x, pitch_y = 0.214, 0.384
    for i in range(1, 4):
        b.box("steel", ((i - 2) * pitch_x, 0.868, 0.008), (0.008, 1.536, 0.476))
    for row in range(4):
        bottom = 0.100 + row * pitch_y
        if row:
            b.box("steel", (0, bottom - 0.005, 0.008), (0.856, 0.010, 0.476))
        for col in range(4):
            number = (3 - row) * 4 + col + 1
            x = (col - 1.5) * pitch_x
            node = f"door_{number:02d}"
            cid = f"bay_{number:02d}"
            cells.append(
                _storage_space(cid, f"Charging bay {number}", "locker", (x, bottom, 0.022), (202, 370, 438), node)
            )
            hinges.append(_storage_hinge(node, -100, cid))
            b.box("bezel_dark", (x, bottom + 0.063, -0.216), (0.132, 0.048, 0.028))
            b.decal("charging_port", textures.storage_card("USB-C PD"), (x, bottom + 0.073, -0.2016), 0.10, 0.022)
            b.box("cavity", (x, bottom + 0.053, -0.201), (0.010, 0.004, 0.002))
            leaf = b.part(node, (x - 0.105, bottom + 0.19, 0.256))
            for sign in (-1, 1):
                leaf.box("light_grey", (0.105 + sign * 0.094, 0, 0), (0.022, 0.379, 0.012))
                leaf.box("light_grey", (0.105, sign * 0.160, 0), (0.166, 0.059, 0.012))
            leaf.box("cabinet_glazing", (0.105, 0, 0), (0.166, 0.261, 0.003))
            leaf.beveled_box("bezel_dark", (0.165, -0.160, 0.008), (0.036, 0.05, 0.004), 0.001)
            leaf.box("led_green" if number % 3 else "led_amber", (0.055, -0.16, 0.007), (0.028, 0.006, 0.002))
            if b.detail == "detail":
                leaf.rounded_collar("rubber", (0.105, 0, 0), (0.165, 0.260, 0.009), 0.004, 0.006, corner_segs=2)
                _storage_card(leaf, f"{number:02d}", 0.105, 0.16, 0.006)
                for y in (-0.128, 0.128):
                    _cabinet_hinge(leaf, y, 1, 0.012)
                for k in range(6):
                    leaf.box(
                        "satin_alloy", (0.159 + k % 2 * 0.012, -0.149 - k // 2 * 0.011, 0.0095), (0.008, 0.007, 0.0014)
                    )
    b.storage_spec = {"schema_version": 1, "compartments": cells, "actuators": hinges}
    return b


def din_rail_test_panel() -> Builder:
    """1000 × 1800 × 450 mm freestanding control test panel: PLC, I/O, breakers, terminals, wire ducts and HMI."""
    b = Builder()
    w, h, d = 1.0, 1.8, 0.45
    for sx in (-1, 1):
        b.beveled_box("steel", (sx * 0.47, 0.02, 0), (0.06, 0.04, d), 0.004)
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * 0.47, 0.003, sz * (d / 2 - 0.03)), 0.02, 0.006, segments=16)
        b.beveled_box("bezel_dark", (sx * 0.47, h / 2, 0), (0.05, h - 0.04, 0.05), 0.004)
    b.beveled_box("bezel_dark", (0, h - 0.02, 0), (w - 0.04, 0.04, 0.05), 0.004)
    py0, py1 = 0.75, 1.75
    plate_c = (py0 + py1) / 2
    b.box("stainless_brushed", (0, plate_c, 0), (w - 0.1, py1 - py0, 0.006))
    b.box("light_grey", (0, plate_c, -0.004), (w - 0.1, py1 - py0, 0.002))
    for y in (py0 + 0.04, plate_c, py1 - 0.04):
        b.beveled_box("light_grey", (0, y, 0.026), (w - 0.14, 0.05, 0.046), 0.002)
        for i in range(24):
            b.box("cavity", (-0.41 + i * 0.0357, y, 0.0495), (0.012, 0.03, 0.001))
    for x in (-0.41, 0.41):
        b.beveled_box("light_grey", (x, plate_c, 0.026), (0.05, py1 - py0 - 0.06, 0.046), 0.002)
    rail_ys = ((py0 + plate_c) / 2, (plate_c + py1) / 2)
    for y in rail_ys:
        b.box("steel", (0, y, 0.008), (w - 0.24, 0.035, 0.008))
    upper = rail_ys[1]
    b.beveled_box("light_grey", (-0.3, upper, 0.05), (0.1, 0.12, 0.08), 0.003)
    b.decal(
        "panel_psu",
        textures.lab_panel("24 V DC", "10 A", (), "#6ef2c0", light=True, aspect=0.8),
        (-0.3, upper + 0.02, 0.0905),
        0.08,
        0.06,
    )
    b.beveled_box("bezel_dark", (-0.18, upper, 0.05), (0.09, 0.12, 0.08), 0.003)
    for i in range(6):
        b.sphere(
            ("led_green", "led_green", "led_amber", "led_green", "led_red", "led_green")[i],
            (-0.205, upper + 0.04 - i * 0.012, 0.0905),
            0.002,
            lat_segs=6,
            lon_segs=10,
        )
    _vector_rj45(b, -0.16, upper + 0.03, 0.0905, face=1, compact=True)
    for i in range(6):
        x = -0.115 + i * 0.024
        b.beveled_box("light_grey", (x, upper, 0.045), (0.022, 0.11, 0.07), 0.002)
        for k in range(8):
            b.box(
                "led_green" if (i + k) % 3 else "led_amber",
                (x, upper + 0.04 - k * 0.008, 0.0805),
                (0.003, 0.003, 0.001),
            )
    for i in range(6):
        x = 0.08 + i * 0.03
        b.beveled_box("white_enclosure", (x, upper, 0.04), (0.018, 0.09, 0.06), 0.002)
        b.box("bezel_dark", (x, upper + (0.008 if i % 2 else -0.008), 0.0715), (0.008, 0.018, 0.004))
    lower = rail_ys[0]
    term_mats = ("light_grey", "light_grey", "usb_blue", "red_terminal", "yellow_terminal", "green_terminal")
    for i in range(44):
        x = -0.36 + i * 0.0165
        b.box(term_mats[(i // 4) % len(term_mats)], (x, lower, 0.035), (0.0155, 0.07, 0.045))
        b.cylinder("chrome", (x, lower + 0.025, 0.058), 0.004, 0.002, axis="z", segments=8)
        b.cylinder("chrome", (x, lower - 0.025, 0.058), 0.004, 0.002, axis="z", segments=8)
    colors = ("usb_blue", "red_terminal", "bezel_dark", "segger_green")
    for i in range(12):
        x0 = -0.36 + i * 0.06
        b.tube(
            colors[i % 4],
            [(x0, lower + 0.035, 0.04), (x0, lower + 0.08, 0.035), (x0 * 0.5, plate_c - 0.02, 0.03)],
            0.002,
            segments=6,
        )
    b.beveled_box("bezel_dark", (0, 0.62, 0.1), (w - 0.1, 0.025, 0.25), 0.003)
    b.rounded_box("bezel_dark", (0.3, 1.2, 0.04), (0.26, 0.17, 0.03), 0.008, axis="z")
    b.decal(
        "panel_hmi",
        textures.lab_screen("Line test", ("STATION 2  READY", "CYCLE 1 284"), "#7ef2c4"),
        (0.3, 1.2, 0.0555),
        0.23,
        0.129,
        emissive=0.5,
        roughness=0.2,
    )
    b.beveled_box("fluke_yellow", (0.3, 0.9, 0.03), (0.08, 0.08, 0.03), 0.004)
    b.cylinder("red_safety", (0.3, 0.9, 0.055), 0.025, 0.02, axis="z", segments=20)
    return b
