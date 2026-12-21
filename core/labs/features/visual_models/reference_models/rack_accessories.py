"""Rack frames and accessories (batch 4)."""

import math
from collections.abc import Callable
from functools import partial

from .. import textures
from ..storage_spec import STORAGE_SPEC_SCHEMA_VERSION
from .builder import Builder, Vec
from .core_models import EIA_HOLE_OFFSETS, RACK_DEVICES, _cage_nut_holes, _locker, rack_zone
from .instrument_parts import _chassis_screws, _iec_inlet
from .parts import U_PITCH

# Batch 4 · Rack accessories


def wall_mount_rack_9u() -> Builder:
    """600 × 500 × 450 mm, typical 9U wall cabinet with a lift-off back bracket and removable skins."""
    b = Builder()
    span = 9 * U_PITCH
    bottom = (0.5 - span) / 2
    b.extras["labmango_rack"] = rack_zone(9, bottom)
    detail = b.detail == "detail"
    # Roof and base include a recessed brush strip at the back. The wall cleat takes the last 8 mm.
    for y in (bottom / 2, 0.5 - bottom / 2):
        b.beveled_box("powder_graphite", (0, y, 0.004), (0.6, bottom, 0.442), 0.003)
    b.decal(
        "identity", textures.rack_accessory_strip("NETWORK CABINET", "9U   /   19 IN"), (0, 0.475, 0.2254), 0.51, 0.032
    )
    b.box("panel", (0, 0.25, -0.215), (0.56, span, 0.004))
    for y in (0.075, 0.425):
        b.beveled_box("steel", (0, y, -0.221), (0.53, 0.042, 0.008))
        for x in (-0.22, 0.22):
            b.cylinder("cavity", (x, y, -0.2251), 0.006, 0.0002, "z", 10)
    b.rounded_box("rubber", (0, 0.5001, -0.148), (0.32, 0.0002, 0.054), 0.005, axis="y")
    b.box("cavity", (0, 0.5003, -0.148), (0.30, 0.0002, 0.007))
    if detail:
        for index in range(100):
            for side in (-1, 1):
                b.box(
                    "plastic_matte_grey",
                    ((index - 49.5) * 0.003, 0.5003, -0.148 + side * 0.012),
                    (0.0016, 0.0002, 0.019),
                )
    for sign, name in ((-1, "panel_left"), (1, "panel_right")):
        # The 9U scale ends at the inner faces of the roof and base, independent of door clearance.
        for z in (-0.174, 0.174):
            b.beveled_box("frame", (sign * 0.273, 0.25, z), (0.026, span, 0.048))
            b.box("rail", (sign * 0.242, 0.25, z), (0.036, span, 0.018))
            b.decal("rail_scale", textures.rack_scale(9), (sign * 0.238, 0.25, z + 0.0094), 0.022, span)
            if detail:
                _cage_nut_holes(b, sign * 0.224, z, bottom, 9, sign)
        panel = b.part(name, (sign * 0.292, 0.25, -0.007))
        panel.beveled_box("panel", (0, 0, 0), (0.012, span - 0.004, 0.402))
        panel.rounded_box("plastic_matte_black", (sign * 0.007, 0.07, 0), (0.002, 0.035, 0.095), 0.006, axis="x")
        panel.box("aluminum_brushed", (sign * 0.008, 0.078, 0), (0.0006, 0.006, 0.07))
        for i in range(18):
            z = (i - 8.5) * 0.018
            for y in (-0.14, 0.14):
                panel.box("cavity", (sign * 0.0062, y, z), (0.0004, 0.063, 0.006))
                if detail:
                    panel.rotated_box("frame", (sign * 0.0068, y, z + 0.002), (0.001, 0.063, 0.004), ry=sign * 0.3)
        if detail:
            for z in (-0.162, 0.162):
                panel.cylinder("chrome", (sign * 0.007, 0.067, z), 0.007, 0.002, "x")
                panel.box("cavity", (sign * 0.0082, 0.067, z), (0.0004, 0.008, 0.0016))
    door = b.part("door_front", (-0.291, 0.25, 0.212))
    door.rounded_collar("powder_graphite", (0.291, 0, 0), (0.58, span - 0.005, 0.017), 0.034, 0.041)
    door.rounded_collar("rubber", (0.291, 0, 0), (0.512, span - 0.073, 0.009), 0.004, 0.007)
    door.rounded_box("smoked_glass", (0.291, 0, 0), (0.504, span - 0.081, 0.005), 0.003)
    door.cylinder("chrome", (0.564, 0, 0.0105), 0.011, 0.004, "z")
    door.box("cavity", (0.564, 0, 0.0127), (0.002, 0.012, 0.0004))
    for y in (-0.135, 0.135):
        door.cylinder("steel", (0, y, 0), 0.003, 0.078)
        for k in (-1, 0, 1):
            owner = door if k == 0 else b
            centre = (0, y, 0) if k == 0 else (-0.291, 0.25 + y + k * 0.025, 0.212)
            owner.cylinder("frame", centre, 0.007, 0.024)
            if k:
                b.box("frame", (-0.288, centre[1], 0.202), (0.013, 0.024, 0.008))
    if detail:
        door.box("stainless_brushed", (0.566, 0, -0.01), (0.034, 0.012, 0.003))
        # Copper bonding strip on the rear wall with a row of clamping studs.
        b.beveled_box("copper", (0, 0.079, -0.21), (0.28, 0.022, 0.006))
        _chassis_screws(b, [(i * 0.021, 0.079, -0.207) for i in range(-6, 7)])
    # The bay is the opening between the rails' inner faces (x = ±0.224 m), not the 19-inch flange width.
    _locker(b, 0.446, span, 0.348, bottom, {"door_front": -110}, {"panel_left": -0.28, "panel_right": 0.28})
    return b


def two_post_relay_rack_45u() -> Builder:
    """520 × 2134 × 380 mm, typical seven-foot 45U relay frame, 3-inch channels and 12-24 tapped rails."""
    b = Builder()
    span = 45 * U_PITCH
    bottom = 0.066
    b.extras["labmango_rack"] = rack_zone(45, bottom)
    cy = bottom + span / 2
    for side in (-1, 1):
        b.beveled_box("powder_graphite", (side * 0.257, cy, 0), (0.006, span, 0.068))
        for sign in (-1, 1):
            b.box("rail", (side * 0.242, cy, sign * 0.036), (0.036, span, 0.004))
            # Inner hole centre at +/-232.56 mm. Mirror the hole column without reversing the numerals.
            b.decal(
                "scale_right" if sign == side else "scale_left",
                textures.relay_rack_scale(45, sign == side),
                (side * 0.242, cy, sign * 0.0384),
                0.034,
                span,
                face="+z" if sign > 0 else "-z",
            )
        if b.detail == "detail":
            for unit in range(45):
                for offset in EIA_HOLE_OFFSETS:
                    y = bottom + unit * U_PITCH + offset
                    b.cylinder("cavity", (side * 0.23256, y, 0.03865), 0.0028, 0.0005, "z", 8)
        # Floor angles and anchor bores.
        b.beveled_box("powder_graphite", (side * 0.222, 0.004, 0), (0.076, 0.008, 0.38))
        b.beveled_box("frame", (side * 0.254, 0.037, 0), (0.012, 0.058, 0.38))
        for sign in (-1, 1):
            b.cylinder("cavity", (side * 0.213, 0.0082, sign * 0.154), 0.009, 0.0004, "y", 12)
            b.cylinder("chrome", (side * 0.246, 0.036, sign * 0.112), 0.006, 0.004, "x", 8)
        # Twin ladder saddles with upturned tabs.
        b.beveled_box("steel", (side * 0.219, 2.111, 0), (0.082, 0.006, 0.145))
        for sign in (-1, 1):
            b.beveled_box("steel", (side * 0.219, 2.124, sign * 0.0695), (0.082, 0.02, 0.006))
            b.cylinder("cavity", (side * 0.219, 2.124, sign * 0.0727), 0.004, 0.0004, "z", 12)
    b.beveled_box("powder_graphite", (0, 0.037, 0), (0.496, 0.058, 0.076))
    b.beveled_box("powder_graphite", (0, (bottom + span + 2.108) / 2, 0), (0.52, 2.108 - bottom - span, 0.076))
    b.decal("header", textures.rack_accessory_strip("RELAY FRAME", "45U   /   12-24"), (0, 2.087, 0.0384), 0.44, 0.028)
    return b


def _accessory_flange(b: Builder, key: str) -> tuple[float, float]:
    """19-inch rack ears with EIA end slots and pan heads at the mounting plane."""
    units, depth, _ = RACK_DEVICES[key]
    h = units * U_PITCH - 0.0008
    for sign in (-1, 1):
        b.beveled_box("powder_graphite", (sign * 0.23065, h / 2, -0.002), (0.0213, h, 0.004))
        for y in (0.00595, h - 0.00595):
            x = sign * 0.23256
            b.rounded_box("cavity", (x, y, 0.0002), (0.012, 0.007, 0.0004), 0.003, corner_segs=2)
            if b.detail == "detail":
                b.cylinder("steel", (x, y, 0.0014), 0.005, 0.002, "z", 10)
                b.cylinder("chrome", (x, y, 0.0028), 0.004, 0.0008, "z")
                b.cylinder("cavity", (x, y, 0.0033), 0.002, 0.0002, "z", 6)
            else:
                b.cylinder("steel", (x, y, 0.0019), 0.005, 0.003, "z", 10)
    return h, depth


def _accessory_storage(
    b: Builder, kind: str, dimensions_mm: tuple[int, int, int], origin: Vec, travel: float = 0
) -> None:
    """Only the clear area is usable. The keyboard tray has free space behind the keybed."""
    node = {"shelf": None, "drawer": "drawer_01", "tray": "tray_keyboard"}[kind]
    width, height, depth = dimensions_mm
    b.storage_spec = {
        "schema_version": STORAGE_SPEC_SCHEMA_VERSION,
        "compartments": [
            {
                "id": kind,
                "label": {"shelf": "Vented shelf", "drawer": "Lockable drawer", "tray": "Rear utility tray"}[kind],
                "kind": kind,
                "width_mm": width,
                "height_mm": height,
                "depth_mm": depth,
                "surface_origin_m": list(origin),
                "attach_to_node": node,
                "door_nodes": [],
            }
        ],
        "actuators": [{"node": node, "kind": "slide", "axis": "z", "travel_m": travel, "compartment_id": kind}]
        if node
        else [],
    }


def rack_cantilever_shelf() -> Builder:
    """Typical 1U vented cantilever, 482.6 × 43.65 × 400 mm, with folded lips and side braces."""
    b = Builder()
    h, depth = _accessory_flange(b, "rack-cantilever-shelf-1u")
    for side in (-1, 1):
        b.beveled_box("powder_graphite", (side * 0.218, h / 2, -depth / 2), (0.004, h, depth))
        # Tapered side brace from the flange to the deck.
        b.rotated_box("panel", (side * 0.214, 0.022, -0.118), (0.004, 0.006, 0.232), rx=0.14)
        for z in (-0.02, -0.11, -0.205):
            b.cylinder("chrome", (side * 0.2206, 0.039 + z * 0.14, z), 0.003, 0.0012, "x", 10)
    for z in (-0.002, -depth + 0.002):
        b.beveled_box("powder_graphite", (0, 0.009, z), (0.432, 0.018, 0.004))
    b.decal("face", textures.rack_accessory_strip("VENTED SHELF", "400 mm   /   1U"), (0, 0.009, 0.0004), 0.24, 0.015)
    # Through slots, cut in rows; the close-up rounds the rolled edges of the ribs.
    for i in range(5):
        z = -0.024 - i * 0.088
        b.box("powder_graphite", (0, 0.0015, z), (0.432, 0.003, 0.04))
    for row in range(4):
        for i in range(27):
            centre = ((i - 13) * 0.016, 0.0015, -0.068 - row * 0.088)
            if b.detail == "detail":
                b.beveled_box("powder_graphite", centre, (0.012, 0.003, 0.048), 0.00045)
            else:
                b.box("powder_graphite", centre, (0.012, 0.003, 0.048))
    _accessory_storage(b, "shelf", (424, 40, 392), (0, 0.003, -0.2))
    return b


def _rack_drawer(*, keyboard: bool) -> Builder:
    """Typical telescoping runner drawers, 482.6 mm flange, 1U × 500 mm or 3U × 450 mm."""
    b = Builder()
    h, d = _accessory_flange(b, "rack-keyboard-drawer-1u" if keyboard else "rack-lockable-drawer-3u")
    detail = b.detail == "detail"
    drawer = b.part("tray_keyboard" if keyboard else "drawer_01")
    # Fixed sleeve and rear stop.
    for y in (0.001, h - 0.001):
        b.beveled_box("powder_graphite", (0, y, -d / 2), (0.44, 0.002, d))
    b.box("panel", (0, h / 2, -d + 0.001), (0.432, h - 0.004, 0.002))
    for side in (-1, 1):
        b.box("powder_graphite", (side * 0.218, h / 2, -d / 2), (0.004, h - 0.004, d))
        b.beveled_box("rail", (side * 0.214, h / 2, -d / 2), (0.004, 0.025, d - 0.022))
        drawer.box("stainless_brushed", (side * 0.206, h / 2, -d / 2), (0.004, 0.023, d - 0.034))
        for edge in (-1, 1):
            drawer.box("steel", (side * 0.21, h / 2 + edge * 0.009, -d / 2), (0.004, 0.004, d - 0.036))
        if detail:
            for n in range(20):
                for edge in (-1, 1):
                    drawer.sphere(
                        "chrome", (side * 0.21, h / 2 + edge * 0.005, -0.04 - n * 0.019), 0.002, lat_segs=4, lon_segs=8
                    )
        drawer.beveled_box("panel", (side * 0.203, h / 2, -d / 2), (0.002, h - 0.012, d - 0.018))
    drawer.box("powder_graphite", (0, 0.005, -d / 2), (0.408, 0.002, d - 0.018))
    drawer.box("panel", (0, h / 2, -d + 0.01), (0.404, h - 0.012, 0.002))
    drawer.beveled_box("powder_graphite", (0, h / 2, -0.0045), (0.43, h - 0.006, 0.009))
    for side in (-1, 1):
        x = side * 0.16
        for edge in (-1, 1):
            drawer.cylinder("steel", (x + edge * 0.035, h / 2, 0.004), 0.004, 0.008, "z", 10)
        drawer.rounded_box("aluminum_brushed", (x, h / 2, 0.0095), (0.08, 0.008, 0.006), 0.003, axis="x")
    if keyboard:
        drawer.decal(
            "face", textures.rack_accessory_strip("KEYBOARD", "PULL TO OPEN"), (0, h / 2, 0.0004), 0.21, 0.013
        )
        drawer.rounded_box("plastic_matte_black", (-0.048, 0.01, -0.091), (0.305, 0.008, 0.143), 0.009, axis="y")
        drawer.decal("keys", textures.notebook_keys(), (-0.048, 0.0144, -0.091), 0.296, 0.128, face="+y")
        drawer.rounded_box("plastic_matte_grey", (0.153, 0.008, -0.10), (0.082, 0.004, 0.074), 0.005, axis="y")
        for x in (0.132, 0.174):
            drawer.beveled_box("plastic_matte_black", (x, 0.0085, -0.05), (0.04, 0.005, 0.018))
        drawer.box("panel", (0, 0.019, -0.173), (0.404, 0.026, 0.002))
        _accessory_storage(b, "tray", (404, 33, 315), (0, 0.006, -0.3315), 0.45)
    else:
        drawer.decal(
            "face", textures.rack_accessory_strip("SECURE DRAWER", "3U   /   450 mm"), (0, 0.031, 0.0004), 0.31, 0.019
        )
        drawer.cylinder("chrome", (0, 0.086, 0.002), 0.012, 0.004, "z")
        drawer.cylinder("aluminum_brushed", (0, 0.086, 0.0045), 0.008, 0.001, "z")
        drawer.box("cavity", (0, 0.086, 0.0052), (0.002, 0.011, 0.0004))
        drawer.box("steel", (0, 0.108, -0.011), (0.012, 0.044, 0.004))
        _accessory_storage(b, "drawer", (404, 120, 426), (0, 0.006, -0.226), 0.40)
    return b


def rack_vertical_pdu() -> Builder:
    """Typical 55 × 1800 × 60 mm toolless 0U strip, four protected banks of six C13 and one C19."""
    b = Builder()
    detail = b.detail == "detail"
    b.beveled_box("powder_graphite", (0, 0.9, -0.001), (0.055, 1.8, 0.048))
    for y in (0.125, 1.675):
        b.cylinder("steel", (0, y, -0.0265), 0.004, 0.003, "z", 12)
        b.cylinder("chrome", (0, y, -0.029), 0.008, 0.002, "z", 12)
    for bank in range(4):
        base = 0.038 + bank * 0.406
        for i in range(7):
            y = base + i * 0.05
            large = i == 6
            w, h = (0.036, 0.029) if large else (0.031, 0.024)
            material = "plastic_matte_grey" if large else "plastic_matte_black"
            if detail:
                b.rounded_box(material, (0, y, 0.025), (w, h, 0.004), 0.002, corner_segs=2)
                b.rounded_collar("bezel_dark", (0, y, 0.028), (w, h, 0.002), 0.002, 0.003, corner_segs=2)
            else:
                b.box(material, (0, y, 0.025), (w, h, 0.004))
            # C19 slots are turned 90 degrees relative to C13.
            for x, dy in ((-0.007, -0.003), (0, 0.004), (0.007, -0.003)):
                size = (0.005, 0.002, 0.0004) if large else (0.002, 0.005, 0.0004)
                b.box("cavity", (x, y + dy, 0.0272), size)
            b.box("led_green", (0.022, y, 0.0235), (0.002, 0.004, 0.001))
        b.beveled_box("plastic_matte_grey", (0, base + 0.355, 0.025), (0.033, 0.033, 0.004))
        b.beveled_box("red_safety", (0, base + 0.355, 0.0285), (0.022, 0.019, 0.003))
    b.rounded_box("plastic_matte_black", (0, 1.72, 0.0255), (0.051, 0.081, 0.005), 0.004)
    b.decal(
        "meter",
        textures.lab_screen("LOAD", ("231 V   50 Hz", "12.4 A", "2.86 kW"), "#7fffb5"),
        (0, 1.729, 0.0284),
        0.046,
        0.032,
        emissive=0.45,
    )
    for x in (-0.014, 0, 0.014):
        b.cylinder("plastic_matte_grey", (x, 1.695, 0.029), 0.004, 0.002, "z", 10)
    return b


def rack_cable_manager() -> Builder:
    """Typical 1U horizontal finger duct, 482.6 × 43.65 × 80 mm, with bottom-hinged dust cover."""
    b = Builder()
    h, d = _accessory_flange(b, "rack-cable-manager-1u")
    b.beveled_box("powder_graphite", (0, h / 2, -d + 0.002), (0.44, h, 0.004))
    for i in range(16):
        x = (i - 7.5) * 0.027
        for y in (0.002, h - 0.002):
            b.beveled_box("plastic_matte_black", (x, y, -0.041), (0.012, 0.004, 0.07))
            b.box("plastic_matte_black", (x, y, -0.009), (0.022, 0.004, 0.006))
    for i in range(5):
        # Open D rings along the wire path. The gap at the top admits a patch lead.
        x = (i - 2) * 0.089
        b.tube(
            "steel",
            [
                (x, 0.034, -0.045),
                (x, 0.034, -0.073),
                (x, 0.009, -0.073),
                (x, 0.009, -0.025),
                (x, 0.012, -0.02),
                (x, 0.028, -0.02),
                (x, 0.034, -0.025),
            ],
            0.0025,
            segments=8,
        )
    cover = b.part("cover", (0, 0.003, 0))
    cover.beveled_box("powder_graphite", (0, h / 2 - 0.003, 0), (0.436, h - 0.007, 0.004))
    cover.decal(
        "face", textures.rack_accessory_strip("CABLE ROUTING", "1U   /   80 mm"), (0, 0.019, 0.0024), 0.406, 0.025
    )
    for side in (-1, 1):
        x = side * 0.175
        cover.cylinder("steel", (x, 0, 0), 0.0029, 0.024, "x", 12)
        for offset in (-0.019, 0.019):
            b.cylinder("frame", (x + offset, 0.003, 0), 0.003, 0.013, "x", 10)
        cover.box("plastic_matte_grey", (x, 0.033, 0.003), (0.024, 0.005, 0.002))
    b.storage_spec = {
        "schema_version": 2,
        "compartments": [],
        "actuators": [{"node": "cover", "kind": "hinge", "axis": "x", "open_angle_deg": 105}],
    }
    return b


def rack_fan_tray() -> Builder:
    """Typical 482.6 × 43.65 × 350 mm thermostatic fan shelf, four 92 mm axial fans."""
    b = Builder()
    h, d = _accessory_flange(b, "rack-fan-tray-1u")
    b.beveled_box("powder_graphite", (0, h / 2, -0.004), (0.44, h, 0.008))
    b.decal(
        "face", textures.rack_accessory_strip("FAN TRAY", "4 × 92 mm   /   °C"), (-0.034, h / 2, 0.0004), 0.34, 0.021
    )
    b.knurled_cylinder("plastic_matte_grey", (0.177, h / 2, 0.006), 0.013, 0.012)
    b.box("led_white", (0.177, h / 2 + 0.008, 0.0122), (0.0015, 0.007, 0.0004))
    b.cylinder("led_green", (0.15, h / 2, 0.001), 0.002, 0.002, "z")
    b.box("panel", (0, h / 2, -d + 0.0094), (0.436, h, 0.004))
    _iec_inlet(b, -0.155, h / 2, -d + 0.0074)
    for side in (-1, 1):
        b.box("panel", (side * 0.219, h / 2, -0.179), (0.002, h, 0.342))
    for z in (-0.068, -0.2853):
        b.beveled_box("powder_graphite", (0, h - 0.004, z), (0.436, 0.002, 0.12 if z > -0.1 else 0.1066))
    for n in range(4):
        x, z = (n - 1.5) * 0.107, -0.18
        b.beveled_box("plastic_matte_black", (x, 0.019, z), (0.107, 0.034, 0.104))
        b.cylinder("cavity", (x, 0.0364, z), 0.046, 0.0008, "y", 16)
        b.cylinder("plastic_matte_grey", (x, 0.038, z), 0.012, 0.003, "y", 12)
        for i in range(7):
            theta = 2 * math.pi * i / 7
            b.rotated_box(
                "bezel_dark",
                (x + 0.027 * math.cos(theta), 0.0375, z - 0.027 * math.sin(theta)),
                (0.033, 0.0014, 0.013),
                ry=theta + 0.32,
            )
        if b.detail == "detail":
            for r in (0.014, 0.021, 0.028, 0.035, 0.042):
                b.rounded_collar("chrome", (x, 0.0405, z), (2 * r, 0.0014, 2 * r), 0.0014, r, axis="y")
            for angle in (-math.pi / 4, math.pi / 4):
                b.rotated_box("chrome", (x, 0.042, z), (0.116, 0.0016, 0.002), ry=angle)
            _chassis_screws(
                b, [(x + sx * 0.04125, 0.036, z + sz * 0.04125) for sx in (-1, 1) for sz in (-1, 1)], face="+y"
            )
        else:
            for i in range(-3, 4):
                b.box("steel", (x, 0.041, z + i * 0.012), (0.09, 0.0015, 0.002))
    return b


RACK_ACCESSORIES_BATCH_4: tuple[tuple[str, str, Callable[[], Builder]], ...] = (
    ("wall-mount-rack-9u", "Wall-mount network cabinet 9U", wall_mount_rack_9u),
    ("two-post-relay-rack-45u", "Two-post relay rack 45U", two_post_relay_rack_45u),
    ("rack-cantilever-shelf-1u", "Rack cantilever shelf 1U", rack_cantilever_shelf),
    ("rack-lockable-drawer-3u", "Rack lockable drawer 3U", partial(_rack_drawer, keyboard=False)),
    ("rack-keyboard-drawer-1u", "Rack keyboard drawer 1U", partial(_rack_drawer, keyboard=True)),
    ("rack-vertical-pdu-0u", "Vertical rack PDU 0U", rack_vertical_pdu),
    ("rack-cable-manager-1u", "Rack horizontal cable manager 1U", rack_cable_manager),
    ("rack-fan-tray-1u", "Rack fan tray 1U", rack_fan_tray),
)
