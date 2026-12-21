"""Racks, rack devices, facilities, computers, benches, storage and instruments: the first library."""

import math
from typing import Any

from .. import textures
from ..storage_spec import STORAGE_SPEC_SCHEMA_VERSION
from .builder import Builder, Vec, _drawer_tray, _hollow_carcass
from .instrument_parts import _chassis_screws, _fan_grille, _rack_ear
from .parts import U_PITCH, _rail_cage_nuts, _usb_receptacle, _vector_rj45

# --- Models ------------------------------------------------------------------------------------------------


# Plinth and roof height of the generated rack shells; with the U span this gives a realistic overall
# height (42U: 2047 mm, 45U: 2180 mm, 48U: 2313 mm).
RACK_SHELL_CAP = 0.09
RACK_ZONE_SCHEMA_VERSION = 1


def rack_zone(units: int, bottom: float) -> dict[str, Any]:
    """``asset.extras.labmango_rack``: where the mounting rails' U span starts and ends, in metres from the floor.

    The dashboard draws mounted units inside this span. Without it, it falls back to 7 %–93 % of the model
    height (the original ``server-rack``).
    """
    return {
        "schema_version": RACK_ZONE_SCHEMA_VERSION,
        "units": units,
        "u_bottom_m": round(bottom, 6),
        "u_top_m": round(bottom + units * U_PITCH, 6),
    }


RACK_SHELLS = {
    f"{'network' if width == 800 else 'server'}-rack-{units}u-{width}x{depth}": (width / 1000, units, depth / 1000)
    for width in (600, 800)
    for units in (42, 45, 48)
    for depth in (1000, 1070, 1200)
}
# Nominal U, depth in metres, faceplate pattern.
_STANDARD_RACK_DEVICES = {
    "rack-server": (2, 0.72, "bays"),
    "gpu-server": (4, 0.92, "vent"),
    "multi-node-chassis": (4, 0.65, "bays"),
    "optical-router": (2, 0.5, "ports"),
    "nvme-shelf": (3, 0.7, "bays"),
    "disk-enclosure": (4, 0.82, "bays"),
    "rectifier-shelf": (2, 0.52, "vent"),
    "rack-battery": (3, 0.68, "vent"),
    "rack-instrument": (5, 0.46, "instrument"),
    "blade-chassis": (6, 0.85, "bays"),
    "tape-library": (3, 0.75, "bays"),
    "spine-switch": (2, 0.55, "ports"),
    "dwdm-shelf": (2, 0.45, "ports"),
    "fiber-patch-panel": (1, 0.25, "ports"),
    "copper-patch-panel": (1, 0.18, "ports"),
    # Embedded test racks: HIL I/O, programmable power, bus gateways and switching.
    "hil-io-chassis": (3, 0.5, "vent"),
    "programmable-power-shelf": (2, 0.55, "vent"),
    "can-gateway": (1, 0.3, "ports"),
    "serial-console-server": (1, 0.3, "ports"),
    "relay-switch-matrix": (2, 0.4, "ports"),
}
RACK_DEVICES = {
    **_STANDARD_RACK_DEVICES,
    "rack-cantilever-shelf-1u": (1, 0.400, "shelf"),
    "rack-lockable-drawer-3u": (3, 0.450, "drawer"),
    "rack-keyboard-drawer-1u": (1, 0.500, "keyboard"),
    "rack-vertical-pdu-0u": (0, 0.060, "vertical"),
    "rack-cable-manager-1u": (1, 0.080, "duct"),
    "rack-fan-tray-1u": (1, 0.350, "fans"),
}
# The 0U PDU hangs in the vertical channel, outside the front flange's U span.
RACK_DEVICE_UNITS = {key: values[0] for key, values in RACK_DEVICES.items() if values[0] > 0}

# Width, height, depth in metres.
FACILITIES = {
    "modular-ups": (0.6, 2.0, 1.0),
    "battery-cabinet": (0.6, 2.0, 0.9),
    "power-distribution-cabinet": (0.8, 2.0, 0.6),
    "in-row-cooler": (0.3, 2.0, 1.2),
    "liquid-cooling-cdu": (0.6, 2.0, 1.2),
    "telecom-rectifier": (0.6, 1.8, 0.6),
    "automatic-transfer-switch": (0.8, 1.8, 0.6),
    "load-bank": (0.8, 1.6, 1.0),
    "fan-wall": (1.2, 2.0, 0.4),
    "heat-exchanger": (0.8, 2.0, 0.45),
    "coolant-manifold": (0.5, 2.0, 0.4),
    "plc-control-cabinet": (0.8, 1.8, 0.5),
    "instrument-stack": (0.6, 1.8, 0.8),
    "timing-reference": (0.6, 2.0, 0.8),
}
DESKTOPS = {
    "laptop-13": (0.30, 0.21, 0.21),
    "workstation-laptop-16": (0.36, 0.25, 0.25),
    "mini-pc": (0.13, 0.05, 0.13),
    "compact-workstation": (0.2, 0.11, 0.2),
    "sff-desktop": (0.18, 0.31, 0.32),
}
BOARDS = {
    "fpga-development-kit": (0.16, 0.025, 0.11),
    "motor-control-development-board": (0.14, 0.035, 0.10),
    "sensor-development-kit": (0.08, 0.016, 0.055),
}


def _locker(
    b: Builder,
    w: float,
    h: float,
    d: float,
    bottom: float,
    doors: dict[str, int],
    panels: dict[str, float] | None = None,
) -> None:
    """One equipment bay behind hinged doors; ``panels`` are side panels that lift off (storage_spec v2)."""
    b.storage_spec = {
        "schema_version": 2 if panels else STORAGE_SPEC_SCHEMA_VERSION,
        "compartments": [
            {
                "id": "rack_bay",
                "label": "Equipment bay",
                "kind": "locker",
                "width_mm": round(w * 1000),
                "height_mm": round(h * 1000),
                "depth_mm": round(d * 1000),
                "attach_to_node": None,
                "surface_origin_m": [0.0, bottom, 0.0],
                "door_nodes": list(doors),
            }
        ],
        "actuators": [
            {"node": node, "kind": "hinge", "axis": "y", "open_angle_deg": angle, "covers_compartments": ["rack_bay"]}
            for node, angle in doors.items()
        ]
        + [
            {"node": node, "kind": "detach", "axis": "x", "travel_m": travel}
            for node, travel in (panels or {}).items()
        ],
    }


def _enclosure_trim(
    b: Builder, key: str, w: float, h: float, d: float, cap: float, *, fixed_sides: bool = True
) -> None:
    """Roof grilles, identification strip and plinth. Reuse one texture on both fixed side covers."""
    b.beveled_box("frame", (0, cap / 2, 0), (w, cap, d), 0.006)
    b.beveled_box("frame", (0, h - cap / 2 - 0.0001, 0), (w, cap - 0.0002, d), 0.006)
    b.decal("roof", textures.service_panel("roof"), (0, h, 0), w - 0.06, d - 0.07, face="+y", metallic=0.32)
    strip = min(cap - 0.012, 0.092)
    b.decal("identity", textures.equipment_face(key, 1, "header"), (0, h - cap / 2, d / 2 + 0.0003), w - 0.046, strip)
    for sign in (-1, 1):
        b.box("bezel_dark", (sign * w * 0.33, 0.022, d / 2 - 0.002), (w * 0.2, 0.023, 0.005))
        b.box("satin_alloy", (sign * w * 0.33, 0.026, d / 2), (w * 0.14, 0.003, 0.001))
        if fixed_sides:
            _service_decal(b, sign, w / 2, h / 2, d, h - 2 * cap)


def _service_decal(b: Builder, sign: int, x: float, y: float, d: float, span: float) -> None:
    b.decal(
        "service",
        textures.service_panel("side"),
        (sign * x, y, 0),
        (d - 0.04) * 0.91,
        span * 0.95,
        face="+x" if sign > 0 else "-x",
        metallic=0.26,
    )


def server_rack(dimensions: tuple[float, int, float] | None = None) -> Builder:
    """Build a full-pitch enclosure from width, U count and depth, or preserve the original asset.

    The overall height is the U span plus a fixed plinth and roof. The U span is recorded in
    ``asset.extras.labmango_rack`` (see ``rack_zone``) so the dashboard places mounted units on the rails.
    """
    if dimensions is None:
        return _legacy_server_rack()
    w, units, d = dimensions
    b = Builder()
    span = units * U_PITCH
    cap = RACK_SHELL_CAP
    h = span + 2 * cap
    b.extras["labmango_rack"] = rack_zone(units, cap)
    # Keep the pinned room layout. In the inspector the service print must lift off with its panel.
    label = f"{'Network' if w == 0.8 else 'Server'} rack    /    {units}U"
    _enclosure_trim(b, label, w, h, d, cap, fixed_sides=b.detail == "room")
    for sign in (-1, 1):
        name = "panel_left" if sign < 0 else "panel_right"
        panel = b.part(name, (sign * (w / 2 - 0.0102), h / 2, 0))
        panel.beveled_box("panel", (0, 0, 0), (0.02, span, d - 0.04), 0.003)
        if b.detail == "detail":
            _service_decal(panel, sign, 0.0103, 0, d, span)
            _side_panel_pulls(panel, sign, span, d)
        for z in (-d / 2 + 0.042, d / 2 - 0.042):
            b.box("frame", (sign * (w / 2 - 0.025), h / 2, z), (0.049, span, 0.044))
        for face in (-1, 1):
            x = sign * 0.254
            z = face * (d / 2 - 0.06)
            b.box("rail", (x, h / 2, z), (0.024, span, 0.03))
            if b.detail == "detail":
                _cage_nut_holes(b, x - sign * 0.012, z, cap, units, sign)
            b.decal(
                "scale",
                textures.rack_scale(units),
                (x, h / 2, z + face * 0.016),
                0.022,
                span,
                face="+z" if face > 0 else "-z",
            )
    doors = {}
    for face in (1, -1):
        split = face < 0 and w == 0.8
        for side in (-1, 1) if split else (-1,):
            name = "door_front" if face > 0 else "door_rear"
            if split:
                name += "_left" if side < 0 else "_right"
            doors[name] = 110 * face * side
            leaf = w / 2 if split else w
            door = b.part(name, (side * w / 2, h / 2, face * (d / 2 - 0.01)))
            door.box("smoked_glass", (-side * leaf / 2, 0, 0), (leaf - 0.004, span, 0.008))
            door.box("frame", (-side * (leaf - 0.009), 0, 0), (0.014, span, 0.02))
            if b.detail == "detail":
                _door_hardware(door, side, face, leaf, span, units)
            else:
                door.box("frame", (-side * 0.009, 0, 0), (0.018, span, 0.02))
            for edge in (-1, 1):
                door.box("frame", (-side * leaf / 2, edge * (span / 2 - 0.009), 0), (leaf, 0.018, 0.019))
                door.cylinder("heatsink", (-side * 0.010, edge * span * 0.4, 0), 0.009, 0.095)
            latch = -side * (leaf - 0.025)
            door.rounded_box("bezel_dark", (latch, 0, face * 0.005), (0.038, 0.26, 0.008), 0.012)
            door.box("aluminum_brushed", (latch, -0.025, face * 0.009), (0.011, 0.15, 0.002))
            door.cylinder("satin_alloy", (latch, 0.084, face * 0.009), 0.009, 0.002, "z")
            if b.detail == "detail":
                # Cylinder lock: chrome plug with its keyway, flush with the escutcheon.
                door.cylinder("chrome", (latch, 0.084, face * 0.0098), 0.0055, 0.0006, "z")
                door.box("cavity", (latch, 0.084, face * 0.0101), (0.0012, 0.0062, 0.0002))
    if b.detail == "detail":
        _roof_cable_entries(b, w, h, d)
        _rack_shell_interior(b, w, d, cap, span, units)
    _locker(b, 0.4826, span, d - 0.12, cap, doors, {"panel_left": -0.35, "panel_right": 0.35})
    return b


# --- Close-up hardware ("detail" level only). Every part stays inside the room level's bounds. ---------------

# EIA-310 square holes: three per U, 6.35 mm, 22.25 mm and 38.1 mm above the unit's bottom.
EIA_HOLE_OFFSETS = (0.00635, 0.02225, 0.0381)


def _cage_nut_holes(b: Builder, x_face: float, z: float, bottom: float, units: int, sign: int) -> None:
    """9.5 mm square holes on the inner face of a mounting rail, with a cage nut every fourth unit."""
    for unit in range(units):
        for offset in EIA_HOLE_OFFSETS:
            y = bottom + unit * U_PITCH + offset
            b.box("cavity", (x_face - sign * 0.0002, y, z), (0.0006, 0.0095, 0.0095))
        if unit % 4 == 0:
            y = bottom + unit * U_PITCH + EIA_HOLE_OFFSETS[1]
            b.box("steel", (x_face - sign * 0.0005, y, z), (0.0008, 0.0112, 0.0112))
            b.cylinder("chrome", (x_face - sign * 0.0009, y, z), 0.0028, 0.0004, "x", segments=12)


def _door_hardware(door: Builder, side: int, face: int, leaf: float, span: float, units: int) -> None:
    """Hinge stile with three knuckles, and one ventilation bar per unit across the glass."""
    door.box("frame", (-side * 0.009, 0, 0), (0.018, span, 0.016))
    for y in (-span * 0.42, 0.0, span * 0.42):
        door.cylinder("satin_alloy", (-side * 0.0095, y, 0), 0.0094, 0.07, "y", segments=20)
        door.cylinder("chrome", (-side * 0.0095, y + 0.0365, 0), 0.0035, 0.003, "y", segments=12)
    inner = leaf - 0.034
    grille = textures.rack_vent_strip(round(inner / 0.006))
    for unit in range(1, units):
        y = -span / 2 + unit * U_PITCH
        x = -side * (0.018 + inner / 2)
        door.box("mesh_dark", (x, y, face * 0.0048), (inner, 0.004, 0.0016))
        door.decal("perforations", grille, (x, y, face * 0.0059), inner, 0.004, face="+z" if face > 0 else "-z")


def _side_panel_pulls(panel: Builder, sign: int, span: float, d: float) -> None:
    """Recessed finger pulls and quarter-turn latches near the top and bottom of a side panel."""
    for y in (span * 0.38, -span * 0.38):
        panel.rounded_box("bezel_dark", (sign * 0.0101, y, 0), (0.0006, 0.032, 0.12), 0.006, axis="x")
        panel.box("cavity", (sign * 0.0103, y, 0), (0.0002, 0.012, 0.09))
        for z in (-d / 2 + 0.07, d / 2 - 0.07):
            panel.cylinder("chrome", (sign * 0.0102, y, z), 0.006, 0.0004, "x", segments=16)
            panel.box("cavity", (sign * 0.01045, y, z), (0.0001, 0.0015, 0.008))


def _roof_cable_entries(b: Builder, w: float, h: float, d: float) -> None:
    """Two rear cable entries in the roof, each a frame with a brush strip."""
    for sign in (-1, 1):
        x, z = sign * w * 0.25, -d / 2 + 0.12
        size_x, size_z = min(0.16, w * 0.3), 0.07
        for dz in (-1, 1):
            b.box("bezel_dark", (x, h + 0.0002, z + dz * (size_z / 2 - 0.004)), (size_x, 0.0004, 0.008))
        for dx in (-1, 1):
            b.box("bezel_dark", (x + dx * (size_x / 2 - 0.004), h + 0.0002, z), (0.008, 0.0004, size_z))
        b.box("cavity", (x, h + 0.00005, z), (size_x - 0.016, 0.0001, size_z - 0.016))
        for i in range(24):
            bx = x - (size_x - 0.02) / 2 + i * (size_x - 0.02) / 23
            b.box("rubber", (bx, h + 0.0002, z), (0.0018, 0.0003, size_z - 0.018))


def _rack_shell_interior(b: Builder, w: float, d: float, cap: float, span: float, units: int) -> None:
    """0U PDU channels, an earthing bar and vertical cable-management fingers.

    A 0U PDU is a vertical outlet strip in the rear corner (about 55 mm wide, 1.6-1.8 m long for 42U, C13 outlets;
    typical 0U PDU datasheets). The earthing bar is a drilled copper bar with M6 studs. A narrow cabinet
    takes a single column of cable fingers behind each front rail. A wide cabinet fits a two-sided duct.
    """
    pdu_len = span - 0.12
    y = cap + span / 2
    z = -d / 2 + 0.12
    for sign in (-1, 1):
        x = sign * (0.268 if w < 0.7 else 0.33)
        b.box("bezel_dark", (x, y, z), (0.012, pdu_len, 0.055))
        outlets = max(6, round(pdu_len / 0.075))
        for i in range(outlets):
            oy = y - pdu_len / 2 + 0.06 + i * (pdu_len - 0.12) / (outlets - 1)
            b.rounded_box(
                "socket", (x - sign * 0.0062, oy, z), (0.0006, 0.024, 0.031), 0.0015, axis="x", corner_segs=3
            )
            for dz in (-0.007, 0.0, 0.007):
                slot_y = oy + (0.003 if dz else -0.004)
                b.box("cavity", (x - sign * 0.0066, slot_y, z + dz), (0.0002, 0.008, 0.0024))
        b.box("led_green", (x - sign * 0.0064, y + pdu_len / 2 - 0.02, z), (0.0004, 0.004, 0.012))
    bar_z = -d / 2 + 0.09
    b.box("copper", (0, cap + 0.03, bar_z), (0.3, 0.025, 0.005))
    for i in range(9):
        bx = -0.13 + i * 0.0325
        b.cylinder("chrome", (bx, cap + 0.03, bar_z + 0.004), 0.003, 0.004, "z", segments=10)
    b.box("led_amber", (0.17, cap + 0.03, bar_z), (0.04, 0.025, 0.004))
    if w < 0.7:
        for sign in (-1, 1):
            x = sign * 0.262
            zf = d / 2 - 0.121
            b.box("bezel_dark", (x, y, zf), (0.030, span - 0.04, 0.004))
            for unit in range(units):
                fy = cap + (unit + 0.5) * U_PITCH
                b.box("bezel_dark", (x, fy, zf + 0.020), (0.008, 0.010, 0.036))
                b.box("bezel_dark", (x - sign * 0.006, fy, zf + 0.040), (0.020, 0.010, 0.004))
        return
    for sign in (-1, 1):
        x = sign * 0.31
        zf = d / 2 - 0.08
        b.box("bezel_dark", (x, y, zf - 0.02), (0.08, span - 0.04, 0.004))
        for unit in range(units):
            fy = cap + (unit + 0.5) * U_PITCH
            b.box("bezel_dark", (x - 0.025, fy, zf), (0.012, 0.012, 0.04))
            b.box("bezel_dark", (x + 0.025, fy, zf), (0.012, 0.012, 0.04))


def _rack_device_hardware(b: Builder, h: float, d: float) -> None:
    """Captive thumbscrews in the ears, lid screws and a rear earthing stud."""
    for sign in (-1, 1):
        for y in (h / 2 - h * 0.36, h / 2 + h * 0.36):
            b.knurled_cylinder("satin_alloy", (sign * 0.2313, y, 0.003), 0.0042, 0.005, flutes=12, depth=0.0005)
            b.cylinder("cavity", (sign * 0.2313, y, 0.0056), 0.0016, 0.0002, "z", segments=8)
    for x in (-0.2, 0.2):
        for z in (-0.03, -d + 0.04):
            b.cylinder("chrome", (x, h + 0.0001, z), 0.0024, 0.0004, "y", segments=10)
    b.cylinder("rail", (0.19, h * 0.25, -d + 0.0062), 0.0035, 0.0036, "z", segments=12)
    b.cylinder("chrome", (0.19, h * 0.25, -d + 0.0028), 0.0018, 0.0032, "z", segments=10)


def _facility_module_screws(b: Builder, w: float, y: float, pitch: float, z: float) -> None:
    """Four captive screws holding a front module."""
    for sx in (-1, 1):
        for sy in (-1, 1):
            b.cylinder(
                "chrome", (sx * (w / 2 - 0.055), y + sy * (pitch / 2 - 0.016), z), 0.0035, 0.0012, "z", segments=12
            )
            b.box("cavity", (sx * (w / 2 - 0.055), y + sy * (pitch / 2 - 0.016), z + 0.0007), (0.0045, 0.0008, 0.0002))


def rack_device(key: str) -> Builder:
    """19-inch chassis with mounting flange at z=0 and body extending toward -Z."""
    b = Builder()
    units, d, style = RACK_DEVICES[key]
    h = units * U_PITCH - 0.0008
    sliding = key in {"nvme-shelf", "disk-enclosure", "tape-library"}
    for sign in (-1, 1):
        _rack_ear(b, sign * 0.2313, h / 2, -0.004, h)
        b.beveled_box("cast_aluminum", (sign * 0.22, h / 2, -d / 2), (0.006, h, d - 0.02))
        for i in range(14):
            b.box("cavity", (sign * 0.223, h * 0.5, -d * (0.62 + i * 0.021)), (0.0006, h * 0.55, d * 0.009))
        b.beveled_box("light_grey", (0, h / 2 + sign * (h / 2 - 0.0022), -d / 2), (0.44, 0.004, d - 0.02))
        b.box("rubber", (sign * 0.16, h / 2, -d + 0.006), (0.08, 0.032, 0.01))
        b.box("rail", (sign * 0.16, h / 2, -d + 0.002), (0.035, 0.018, 0.004))
    b.box("frame", (0, h / 2, -d + 0.012), (0.44, h, 0.008))
    for x in (-0.08, 0, 0.08):
        _fan_grille(b, x, h / 2, -d + 0.0045, min(0.033, h * 0.4), compact=True)
    b.decal("lid", textures.service_panel("chassis"), (0, h, -d / 2), 0.433, d - 0.025, face="+y", metallic=0.25)
    if b.detail == "detail":
        _rack_device_hardware(b, h, d)
    for x in (-0.042, 0.042):
        _vector_rj45(b, x, h / 2, -d + 0.0082, face=-1, compact=True)
    face = b.part("media_tray") if sliding else b
    face.box("panel", (0, h / 2, -0.005), (0.433, h - 0.01, 0.01))
    face.decal("face", textures.equipment_face(key, units, style), (0, h / 2, 0.0005), 0.43, h - 0.012)
    for sign in (-1, 1):
        face.beveled_box("heatsink", (sign * 0.211, h / 2, 0.003), (0.008, h - 0.012, 0.006))
        face.box("led_cyan", (sign * 0.211, h * 0.58, 0.006), (0.003, h * 0.24, 0.001))
    if style == "bays":
        cols, rows = textures.bay_layout(key)
        pixels = units * 210 - 50
        for row in range(rows):
            y = h / 2 + (0.5 - (68 + (row + 1) * (pixels - 80) / rows - 20) / pixels) * (h - 0.012)
            for col in range(cols):
                x = 0.43 * ((col + 0.5) / cols - 0.5) * 1936 / 2048
                width = 0.43 * 1936 / 2048 / cols
                face.beveled_box("heatsink", (x, y, 0.0028), (width - 0.009, 0.004, 0.004))
                face.box("satin_alloy", (x + width * 0.28, y, 0.005), (0.006, 0.003, 0.001))
    elif style == "vent":
        for i in range(4):
            x = (i - 1.5) * 0.1016
            face.box("satin_alloy", (x, h * 0.28, 0.003), (0.078, 0.004, 0.005))
            face.box("led_green", (x - 0.042, h * 0.28, 0.002), (0.004, 0.004, 0.003))
    elif style == "ports":
        for sign in (-1, 1):
            face.cylinder("satin_alloy", (sign * 0.198, h * 0.88, 0.0015), 0.002, 0.002, "z")
    elif style == "instrument":
        face.rounded_box("bezel_dark", (-0.067, h * 0.54, 0.003), (0.258, 0.15, 0.005), 0.009)
        face.decal("scope", textures.telemetry("Mixed signal"), (-0.067, h * 0.54, 0.006), 0.24, 0.13, emissive=0.45)
        for x in (0.097, 0.16):
            for y in (0.065, 0.14):
                face.cylinder("satin_alloy", (x, y, 0.005), 0.021, 0.01, "z")
                face.cylinder("bezel_dark", (x, y, 0.011), 0.017, 0.002, "z")
                face.box("led_white", (x, y + 0.012, 0.012), (0.002, 0.008, 0.001))
        for i in range(4):
            face.cylinder("satin_alloy", (-0.158 + i * 0.063, 0.022, 0.005), 0.009, 0.01, "z")
            face.cylinder("cavity", (-0.158 + i * 0.063, 0.022, 0.01), 0.006, 0.002, "z")
    if sliding:
        face.box("rail", (0, 0.007, -d * 0.45), (0.43, 0.005, d * 0.88))
        b.storage_spec = {
            "schema_version": STORAGE_SPEC_SCHEMA_VERSION,
            "compartments": [
                {
                    "id": "media",
                    "label": "Media tray",
                    "kind": "tray",
                    "width_mm": 425,
                    "height_mm": round(h * 1000) - 16,
                    "depth_mm": round(d * 850),
                    "attach_to_node": "media_tray",
                    "surface_origin_m": [0.0, 0.01, -d * 0.45],
                    "door_nodes": [],
                }
            ],
            "actuators": [
                {"node": "media_tray", "kind": "slide", "axis": "z", "travel_m": d * 0.7, "compartment_id": "media"}
            ],
        }
    return b


def _power_bank(b: Builder, w: float, d: float, battery: bool) -> None:
    """Rear service panel with battery strings or breaker rails and a copper earth bus."""
    z = -d / 2 + 0.02
    b.box("copper", (0, 0.159, z + 0.005), (w - 0.105, 0.028, 0.010))
    for row in range(6):
        y = 0.243 + row * 0.268
        b.box("steel", (0, y, z + 0.076), (w - 0.05, 0.018, 0.152))
        count = 3 if battery else 9
        pitch = (w - 0.12) / count
        for i in range(count):
            x = (i - (count - 1) / 2) * pitch
            if battery:
                b.beveled_box("bezel_dark", (x, y + 0.110, z + 0.077), (pitch - 0.018, 0.202, 0.15), 0.004)
                for side in (-1, 1):
                    b.box(
                        "red_terminal" if side > 0 else "panel",
                        (x + side * 0.04, y + 0.221, z + 0.11),
                        (0.025, 0.02, 0.024),
                    )
                    if b.detail == "detail":
                        b.cylinder("chrome", (x + side * 0.04, y + 0.235, z + 0.11), 0.008, 0.008, segments=6)
                if b.detail == "detail":
                    _storage_card(b, f"{row + 1}.{i + 1}", x, y + 0.12, z + 0.152)
                    if i:
                        b.box("copper", (x - pitch / 2, y + 0.226, z + 0.11), (pitch - 0.104, 0.006, 0.014))
            else:
                b.box("white_enclosure", (x, y + 0.11, z + 0.048), (pitch - 0.004, 0.166, 0.096))
                b.box("bezel_dark", (x, y + 0.12, z + 0.104), (0.045, 0.024, 0.016))
                if b.detail == "detail":
                    for dy in (0.050, 0.168):
                        b.cylinder("chrome", (x, y + dy, z + 0.098), 0.008, 0.004, "z", segments=8)
                        b.box("cavity", (x, y + dy, z + 0.1002), (0.009, 0.002, 0.0004))
                    b.box("start_green", (x, y + 0.085, z + 0.097), (0.014, 0.006, 0.002))
    if b.detail == "detail":
        for i in range(12):
            b.cylinder("steel", ((i - 5.5) * 0.038, 0.159, z + 0.014), 0.009, 0.008, "z", segments=6)
        for sx in (-1, 1):
            for row in range(18):
                b.box("cavity", (sx * (w / 2 - 0.025), 0.23 + 0.015 * row, 0), (0.002, 0.007, 0.22))


def facility(key: str) -> Builder:
    """Freestanding enclosures with metering, controls, fans or paired liquid headers."""
    b = Builder()
    w, h, d = FACILITIES[key]
    finish = {
        "power-distribution-cabinet": "light_grey",
        "heat-exchanger": "light_grey",
        "load-bank": "red_safety",
        "plc-control-cabinet": "light_grey",
        "instrument-stack": "cast_aluminum",
        "automatic-transfer-switch": "cast_aluminum",
    }.get(key, "panel")
    _enclosure_trim(b, key, w, h, d, 0.08)
    for sign in (-1, 1):
        b.beveled_box(finish, (sign * (w / 2 - 0.0122), h / 2, 0), (0.024, h - 0.16, d - 0.04), 0.003)
        b.beveled_box(finish, (sign * (w / 2 - 0.012), h / 2, d / 2 - 0.015), (0.024, h - 0.16, 0.03))
    b.box("cavity", (0, h / 2, -d / 2 + 0.01), (w - 0.04, h - 0.16, 0.02))
    if key in {"battery-cabinet", "power-distribution-cabinet"}:
        door = b.part("door_front", (-w / 2, h / 2, d / 2 - 0.015))
        door.beveled_box(finish, (w / 2, 0, 0), (w - 0.01, h - 0.17, 0.02))
        door.decal("meter", textures.facility_door(key), (w / 2, 0, 0.0105), w - 0.042, h - 0.21)
        door.rounded_box("bezel_dark", (w - 0.052, 0, 0.012), (0.052, 0.31, 0.003), 0.018)
        door.box("satin_alloy", (w - 0.052, -0.025, 0.014), (0.016, 0.2, 0.002))
        door.cylinder("rail", (w - 0.052, 0.109, 0.014), 0.011, 0.002, "z")
        if b.detail == "detail":
            for y in (-(h - 0.17) * 0.4, (h - 0.17) * 0.4):
                door.cylinder("satin_alloy", (0.008, y, 0), 0.0075, 0.08, "y", segments=20)
            door.cylinder("chrome", (w - 0.052, 0.109, 0.0152), 0.0055, 0.0006, "z")
            door.box("cavity", (w - 0.052, 0.109, 0.0155), (0.0012, 0.0062, 0.0002))
        _power_bank(b, w, d, key == "battery-cabinet")
        _locker(b, w - 0.05, h - 0.16, d - 0.22, 0.08, {"door_front": -110})
        assert b.storage_spec is not None
        b.storage_spec["compartments"][0]["surface_origin_m"] = [0, 0.08, 0.070]
    elif key in {"coolant-manifold", "liquid-cooling-cdu"}:
        cdu = key == "liquid-cooling-cdu"
        count = 6 if cdu else 10
        pitch = 0.17
        if cdu:
            b.beveled_box("panel", (0, 1.66, 0), (w - 0.05, 0.51, d - 0.065))
            b.decal("monitor", textures.telemetry("Thermal loop"), (0, 1.68, d / 2 - 0.031), 0.36, 0.19, emissive=0.35)
            b.beveled_box("cast_aluminum", (0, 0.21, 0), (w - 0.05, 0.25, d - 0.065))
        for sign in (-1, 1):
            color = "usb_blue" if sign < 0 else "red_safety"
            x = sign * w * 0.22
            z = d / 2 - 0.16
            b.cylinder("satin_alloy", (x, 0.99, z), 0.042, 1.8)
            for i in range(count):
                y = (0.43 if cdu else 0.2) + i * pitch
                b.cylinder(color, (x, y, z), 0.047, 0.065)
                b.cylinder("satin_alloy", (x, y, z + 0.08), 0.024, 0.15, "z")
                b.cylinder(color, (x, y, d / 2 - 0.033), 0.036, 0.042, "z")
                b.cylinder("satin_alloy", (x, y, d / 2 - 0.011), 0.03, 0.022, "z")
                b.cylinder("cavity", (x, y, d / 2), 0.019, 0.0005, "z")
                b.box(color, (x - sign * 0.041, y + 0.035, z + 0.073), (0.095, 0.014, 0.023))
                if sign < 0:
                    b.box("heatsink", (0, y, z - 0.063), (w - 0.048, 0.034, 0.046))
    elif key in {"fan-wall", "heat-exchanger", "in-row-cooler", "load-bank"}:
        b.box(finish, (0, h / 2, d / 2 - 0.025), (w - 0.05, h - 0.16, 0.02))
        columns = 2 if w > 1 else 1
        rows = {"heat-exchanger": 2, "load-bank": 2, "in-row-cooler": 6, "fan-wall": 3}[key]
        radius = min(w / columns - 0.048, (h - 0.2) / rows) * 0.47
        for col in range(columns):
            for row in range(rows):
                x = w * ((col + 0.5) / columns - 0.5)
                y = 0.1 + (row + 0.5) * (h - 0.2) / rows
                b.decal("rotor", textures.fan_rotor(), (x, y, d / 2 - 0.014), radius * 2, radius * 2)
                b.cylinder("heatsink", (x, y, d / 2 - 0.008), radius * 0.22, 0.013, "z")
                b.cylinder("rail", (x, y, d / 2 - 0.002), radius * 0.12, 0.004, "z")
                for angle in (math.pi / 4, -math.pi / 4):
                    b.rotated_box("rail", (x, y, d / 2 - 0.006), (radius * 2.25, 0.008, 0.004), rz=angle)
                if b.detail == "detail" and key != "fan-wall":
                    # Three wire guard rings and the four retaining bolts on the diagonal struts.
                    for ratio in (0.34, 0.62, 0.91):
                        outer = radius * ratio * 2
                        b.rounded_collar("steel", (x, y, d / 2 - 0.0025), (outer, outer, 0.003), 0.003, outer / 2)
                    for sx in (-1, 1):
                        for sy in (-1, 1):
                            _flush_screw(
                                b, (x + sx * radius * 0.74, y + sy * radius * 0.74, d / 2 - 0.004), radius=0.005
                            )
    else:
        rows = {
            "instrument-stack": 5,
            "modular-ups": 6,
            "telecom-rectifier": 7,
            "automatic-transfer-switch": 2,
            "plc-control-cabinet": 4,
            "timing-reference": 8,
        }[key]
        pitch = (h - 0.18) / rows
        ports = key in {"timing-reference", "plc-control-cabinet"}
        for i in range(rows):
            y = 0.09 + (i + 0.5) * pitch
            b.beveled_box(finish, (0, y, d / 2 - 0.03), (w - 0.05, pitch - 0.008, 0.05), 0.006)
            if b.detail == "detail":
                _facility_module_screws(b, w, y, pitch, d / 2 - 0.0045)
            b.decal(
                "module",
                textures.equipment_face(key, 2 if ports else 3, "ports" if ports else "vent"),
                (0, y, d / 2 - 0.004),
                w - 0.1,
                pitch * 0.85,
            )
            for sign in (-1, 1):
                b.box("rail", (sign * (w / 2 - 0.04), y, d / 2 - 0.003), (0.012, pitch * 0.52, 0.006))
            if key == "automatic-transfer-switch":
                b.cylinder("yellow_safety", (0, y, d / 2 - 0.003), 0.119, 0.003, "z")
                b.rotated_box("red_safety", (0, y, d / 2 - 0.001), (0.05, 0.19, 0.002), rz=0.5)
            elif key == "instrument-stack" or (i == rows - 1 and not ports):
                b.rounded_box("bezel_dark", (-0.09, y - 0.022, d / 2 - 0.003), (0.25, 0.147, 0.004), 0.008)
                b.decal("lcd", textures.telemetry(key), (-0.09, y - 0.022, d / 2 - 0.0005), 0.232, 0.123, emissive=0.4)
                for x in (0.093, 0.155):
                    b.cylinder("satin_alloy", (x, y, d / 2 - 0.002), 0.023, 0.004, "z")
                    b.cylinder("frame", (x, y, d / 2), 0.018, 0.0004, "z")
            elif not ports:
                b.box("satin_alloy", (0, y - 0.038, d / 2 - 0.002), (0.224, 0.012, 0.004))
                b.box("led_green", (-0.18, y - 0.038, d / 2 - 0.002), (0.024, 0.011, 0.004))
    if b.detail == "detail" and key in {
        "heat-exchanger",
        "load-bank",
        "in-row-cooler",
        "automatic-transfer-switch",
        "plc-control-cabinet",
    }:
        for sy in (-1, 1):
            for sx in (-1, 1):
                # Rear service covers exhaust at both ends of the enclosure.
                _vent_bank(b, (sx * w * 0.21, h / 2 + sy * h * 0.32, -d / 2), w * 0.34, 0.124, 17)
                for edge in (-1, 1):
                    _flush_screw(
                        b, (sx * (w / 2 - 0.036), h / 2 + sy * h * 0.32 + edge * 0.081, -d / 2), sign=-1, radius=0.005
                    )
    return b


def _flush_screw(b: Builder, centre: Vec, *, axis: str = "z", sign: int = 1, radius: float = 0.0025) -> None:
    """Countersunk fastener with black washer and hex drive, rising 0.36 mm above a panel."""

    def point(depth: float) -> Vec:
        x, y, z = centre
        if axis == "x":
            return (x + sign * depth, y, z)
        if axis == "y":
            return (x, y + sign * depth, z)
        return (x, y, z + sign * depth)

    b.cylinder("cavity", point(0.00006), radius * 1.24, 0.00012, axis, segments=16)
    b.cylinder("satin_alloy", point(0.00020), radius, 0.00016, axis, segments=16)
    b.cylinder("cavity", point(0.00032), radius * 0.39, 0.00008, axis, segments=6)


def _vent_bank(
    b: Builder, centre: Vec, span: float, height: float, count: int, *, axis: str = "z", sign: int = -1
) -> None:
    """Stamped parallel slots with radiused ends along the back or side wall."""
    x, y, z = centre
    pitch = span / count
    for i in range(count):
        offset = (i - (count - 1) / 2) * pitch
        if axis == "x":
            pos = (x + sign * 0.00012, y, z + offset)
            size = (0.00024, height, pitch * 0.47)
        else:
            pos = (x + offset, y, z + sign * 0.00012)
            size = (pitch * 0.47, height, 0.00024)
        b.rounded_box("cavity", pos, size, pitch * 0.21, axis=axis, corner_segs=3)


def _display_back(b: Builder, y: float, rear: float, pad: float, *, x: float = 0.0) -> None:
    """VESA MIS-D 100 mm pattern and paired convection banks around the mounting pad."""
    for sign in (-1, 1):
        for dy in (-0.05, 0.05):
            _flush_screw(b, (x + sign * 0.05, y + dy, pad), sign=-1, radius=0.0037)
        _vent_bank(b, (x + sign * 0.115, y + 0.093, rear), 0.168, 0.018, 21)
        for dy in (-0.087, 0.087):
            _flush_screw(b, (x + sign * 0.216, y + dy, rear), sign=-1)


def computer_model(key: str) -> Builder:
    """Typical 300/360 mm notebooks and 130/180/200 mm PCs, matching the DESKTOPS equipment envelopes."""
    b = Builder()
    w, h, d = DESKTOPS[key]
    if "laptop" in key:
        finish = "light_grey" if key == "laptop-13" else "cast_aluminum"
        b.rounded_box(finish, (0, 0.008, 0), (w, 0.016, d), 0.011, axis="y")
        # Rest upright as on a working bench. Positive X folds the glass toward the keyboard.
        hinge_y, hinge_z = 0.023, -d / 2 + 0.005
        lid = b.part("lid", (0, hinge_y, hinge_z))
        panel_h = h - hinge_y
        lid.rounded_box("bezel_dark", (0, panel_h / 2, 0), (w, panel_h, 0.008), 0.01)
        lid.decal(
            "desktop", textures.desktop_display(), (0, panel_h / 2, 0.00435), w - 0.014, panel_h - 0.019, emissive=0.4
        )
        lid.cylinder("glass", (0, panel_h - 0.005, 0.0045), 0.0019, 0.001, "z")
        b.storage_spec = {
            "schema_version": 2,
            "compartments": [],
            "actuators": [
                {"node": "lid", "kind": "hinge", "axis": "x", "open_angle_deg": 90, "covers_compartments": []}
            ],
        }
        b.rounded_box("rubber", (0, 0.0165, -0.018), (w * 0.87, 0.001, d * 0.47), 0.005, axis="y")
        b.decal("keyboard", textures.notebook_keys(), (0, 0.0171, -0.018), w * 0.86, d * 0.46, face="+y")
        b.rounded_box("heatsink", (0, 0.0162, d * 0.3), (0.117, 0.0004, d * 0.31), 0.005, axis="y")
        b.rounded_box(finish, (0, 0.0165, d * 0.3), (0.115, 0.0004, d * 0.30), 0.004, axis="y")
        for sign in (-1, 1):
            hx = sign * w * 0.32
            b.box("heatsink", (hx, 0.0195, hinge_z), (0.058, 0.007, 0.008))
            b.cylinder("heatsink", (hx, hinge_y, hinge_z), 0.005, 0.06, "x")
            if b.detail == "detail":
                for side in (-1, 1):
                    lid.cylinder("aluminum_brushed", (hx + side * 0.034, 0, 0), 0.0049, 0.008, "x")
                    lid.cylinder("chrome", (hx + side * 0.038, 0, 0), 0.0022, 0.001, "x")
                for z in (-0.06, -0.038):
                    b.rounded_box(
                        "steel", (sign * (w / 2 + 0.00032), 0.008, z), (0.00014, 0.0012, 0.009), 0.00045, axis="x"
                    )
                _vent_bank(b, (sign * w / 2, 0.008, 0.025), 0.061, 0.006, 18, axis="x", sign=sign)
                lid.cylinder("cavity", (0.008 * sign, panel_h - 0.005, 0.0041), 0.0006, 0.0002, "z")
            for i in range(23):
                b.box("bezel_dark", (sign * w * 0.46, 0.0161, -0.055 + i * 0.0035), (0.009, 0.0002, 0.001))
            for z in (-0.06, -0.038):
                b.rounded_box("cavity", (sign * w / 2, 0.008, z), (0.0005, 0.005, 0.013), 0.002, axis="x")
    else:
        tower = key == "sff-desktop"
        finish = "frame" if tower else "light_grey"
        b.rounded_box("rubber", (0, 0.002, 0), (w - 0.012, 0.004, d - 0.012), 0.009, axis="y")
        b.rounded_box(finish, (0, h / 2, -0.0015), (w, h - 0.007, d - 0.004), 0.012, axis="y")
        b.rounded_box("heatsink", (0, h - 0.004, 0), (w - 0.001, 0.002, d - 0.003), 0.011, axis="y")
        b.rounded_box(finish, (0, h - 0.0015, 0), (w, 0.003, d - 0.003), 0.011, axis="y")
        y = h * (0.82 if tower else 0.5)
        b.rounded_box("bezel_dark", (0, y, d / 2 - 0.0025), (w - 0.022, 0.027, 0.003), 0.006)
        for x in (-0.011, 0.011):
            _usb_receptacle(b, x, y, d / 2 - 0.0026, 0.015, 0.007)
        b.cylinder("rail", (-w * 0.29, y, d / 2 - 0.001), 0.007, 0.002, "z")
        b.cylinder("led_cyan", (-w * 0.29, y, d / 2), 0.004, 0.0005, "z")
        b.cylinder("cavity", (w * 0.29, y, d / 2 - 0.0005), 0.004, 0.001, "z")
        if tower:
            b.decal("intake", textures.service_panel("roof"), (0, h * 0.39, d / 2 - 0.0032), w * 0.82, h * 0.62)
        else:
            b.decal(
                "lid",
                textures.service_panel("chassis"),
                (0, h + 0.0002, 0),
                w * 0.83,
                d * 0.86,
                face="+y",
                metallic=0.38,
            )
        _vector_rj45(b, 0, y, -d / 2 + 0.0082, face=-1)
        for sign in (-1, 1):
            _usb_receptacle(b, sign * 0.03, y, -d / 2 + 0.0026, 0.015, 0.007, face=-1)
            for i in range(15):
                b.box("cavity", (sign * w / 2, h * 0.48, (i - 7) * d * 0.041), (0.0004, h * 0.53, d * 0.015))
        if b.detail == "detail":
            # Unobstructed rear exhaust on the tower; the mini chassis vents below its I/O strip.
            rear = -d / 2 + 0.0005
            _vent_bank(b, (0, h * (0.38 if tower else 0.22), rear), w * 0.71, h * 0.19, 30)
            for sx in (-1, 1):
                for sy in (-1, 1):
                    _flush_screw(b, (sx * (w / 2 - 0.014), h * (0.5 + 0.32 * sy), rear), sign=-1)
    return b


def development_board(key: str) -> Builder:
    """Routed PCBs with raised ICs, gold contacts, passives and kit-specific connectors."""
    b = Builder()
    w, h, d = BOARDS[key]
    scale = w / 0.16
    mask = {
        "fpga-development-kit": "logic_mask",
        "motor-control-development-board": "motor_mask",
        "sensor-development-kit": "sensor_mask",
    }[key]
    b.beveled_box(mask, (0, 0.0009, 0), (w, 0.0018, d), 0.0003)
    b.decal("silk", textures.board_silkscreen(key), (0, 0.00185, 0), w - 0.0007, d - 0.0007, face="+y", roughness=0.52)
    for sign in (-1, 1):
        z = sign * d * 0.46
        b.box("chip_black", (0, 0.003, z), (w * 0.87, 0.002, d * 0.046))
        for i in range(28):
            b.box("header_pin", ((i - 13.5) * w / 32, 0.005, z), (0.001 * scale, 0.009, 0.001 * scale))
        for side in (-1, 1):
            x = side * w * 0.465
            b.cylinder("header_pin", (x, 0.00195, z), w * 0.021, 0.0002)
            b.cylinder("cavity", (x, 0.0021, z), w * 0.013, 0.0002)
        for i in range(16):
            pos = (i - 7.5) * w * 0.014
            b.box("satin_alloy", (pos, 0.0024, sign * w * 0.127), (w * 0.006, 0.0009, w * 0.022))
            b.box("satin_alloy", (sign * w * 0.127, 0.0024, pos), (w * 0.022, 0.0009, w * 0.006))
    b.beveled_box("chip_black", (0, 0.004, 0), (w * 0.24, 0.004, w * 0.24), 0.0006)
    b.cylinder("rail", (-0.09 * w, 0.0061, -0.09 * w), 0.006 * w, 0.0002)
    b.decal("chip", textures.chip_marking(key), (0, 0.0062, 0), w * 0.18, w * 0.10, face="+y")
    for i in range(10):
        z = d * (i - 4.5) * 0.069
        b.box("satin_alloy", (0.38 * w, 0.0024, z), (w * 0.048, 0.001, d * 0.029))
        b.box("rubber", (0.38 * w, 0.0027, z), (w * 0.028, 0.0014, d * 0.03))
    b.beveled_box("satin_alloy", (0, 0.005, d / 2 - 0.006), (0.016, 0.006, 0.012))
    _usb_receptacle(b, 0, 0.005, d / 2 - 0.0024, 0.014, 0.006)
    if key.startswith("motor"):
        for i in range(3):
            z = (i - 1) * 0.024
            b.cylinder("bezel_dark", (-0.043, (h + 0.001) / 2, z), 0.01, h - 0.003)
            b.cylinder("satin_alloy", (-0.043, h - 0.001, z), 0.009, 0.002)
            for a in (0.0, math.pi / 2):
                b.rotated_box("heatsink", (-0.043, h, z), (0.014, 0.0001, 0.0007), ry=a)
            b.beveled_box("green_terminal", (0.036, 0.011, z), (0.022, 0.019, 0.023))
            for offset in (-0.005, 0.005):
                b.cylinder("satin_alloy", (0.036, 0.0205, z + offset), 0.004, 0.001)
                b.box("cavity", (0.036, 0.0211, z + offset), (0.006, 0.0002, 0.001))
    elif key.startswith("fpga"):
        b.beveled_box("heatsink", (-0.044, 0.005, 0), (0.033, 0.006, 0.047))
        for i in range(10):
            b.box("cast_aluminum", (-0.058 + i * 0.0031, 0.016, 0), (0.0015, 0.018, 0.046))
        for i in range(8):
            z = (i - 3.5) * 0.008
            b.box("led_green" if i % 3 else "led_amber", (0.031, 0.003, z), (0.005, 0.002, 0.003))
            b.box("bezel_dark", (0.044, 0.004, z), (0.012, 0.004, 0.007))
            b.box("white_enclosure", (0.044 + (i % 2 - 0.5) * 0.005, 0.007, z), (0.004, 0.002, 0.004))
    else:
        b.cylinder("satin_alloy", (0.019, 0.008, 0), 0.006, 0.016)
        b.cylinder("cavity", (0.019, 0.016, 0), 0.0015, 0.0001)
        b.beveled_box("heatsink", (-0.021, 0.004, 0), (0.012, 0.005, 0.012))
        for i in (-1, 1):
            b.box("rail", (-0.022, 0.003, i * 0.015), (0.007, 0.002, 0.007))
            b.cylinder("red_safety" if i > 0 else "accent", (-0.022, 0.005, i * 0.015), 0.0025, 0.003)
    return b


def _legacy_server_rack() -> Builder:
    """42U, 600 × 2000 × 1070 mm. Open front so mounted equipment shows; the dashboard draws the rails and
    units (7 % to 93 % of the height)."""
    b = Builder()
    w, h, d = 0.6, 2.0, 1.07
    b.box("frame", (0, 0.05, 0), (w, 0.1, d))  # plinth
    b.box("frame", (0, h - 0.05, 0), (w, 0.1, d))  # roof
    for x in (-1, 1):
        for z in (-1, 1):
            b.box("frame", (x * (w / 2 - 0.025), h / 2, z * (d / 2 - 0.025)), (0.05, h - 0.2, 0.05))
            b.cylinder("rubber", (x * (w / 2 - 0.06), 0.012, z * (d / 2 - 0.08)), 0.03, 0.024)
        b.box("panel", (x * (w / 2 - 0.008), h / 2, 0), (0.016, h - 0.2, d - 0.1))  # side panels
        b.box("rail", (x * (w / 2 - 0.0005), h / 2, d / 2 - 0.2), (0.002, 0.5, 0.012))  # side latch
    b.box("cavity", (0, h / 2, -d / 2 + 0.2), (w - 0.06, h - 0.2, 0.01))  # dark interior
    # Rear perforated door.
    b.box("panel", (0, h / 2, -d / 2 + 0.008), (w - 0.06, h - 0.24, 0.016))
    for i in range(14):
        b.box("cavity", (-0.21 + i * 0.0323, h / 2, -d / 2 - 0.001), (0.012, h - 0.4, 0.004))
    # Front: door frame stiles and a top status bar.
    b.box("frame", (0, h - 0.13, d / 2 - 0.02), (w, 0.06, 0.04))
    b.box("frame", (0, 0.13, d / 2 - 0.02), (w, 0.06, 0.04))
    b.box("led_white", (0, h - 0.13, d / 2 + 0.001), (w * 0.6, 0.012, 0.004))
    # Roof fans and cable entry.
    for fan_x in (-0.13, 0.13):
        b.cylinder("cavity", (fan_x, h + 0.003, -0.15), 0.1, 0.006)
        b.cylinder("rail", (fan_x, h + 0.007, -0.15), 0.03, 0.004)
    b.box("rubber", (0, h + 0.002, 0.3), (0.3, 0.006, 0.08))
    if b.detail == "detail":
        _legacy_rack_hardware(b, w, h, d)
    return b


def _legacy_rack_hardware(b: Builder, w: float, h: float, d: float) -> None:
    """Close-up hardware for the original rack, all inside its room outline and clear of the open front.

    The original has no rack zone. Match the dashboard's 7–93% fallback scale rather than imposing a
    full 42U pitch on the shorter opening. The room file and its mounting layout stay frozen.
    """
    units = 42
    bottom, span = h * 0.07, h * 0.86
    front = d / 2 - 0.060
    for side in (-1, 1):
        x = side * 0.237
        b.box("rail", (x, h / 2, front), (0.022, span, 0.018))
        b.decal("rack_scale", textures.rack_scale(units), (x, h / 2, front + 0.0095), 0.022, span)
        _rail_cage_nuts(b, x - 0.0055, front + 0.0096, bottom, units, 1, step=3, pitch=span / units)
    rz = -d / 2 - 0.0005
    b.rounded_box("bezel_dark", (0.24, h / 2, rz + 0.0001), (0.034, 0.22, 0.0008), 0.01, axis="z")
    b.box("aluminum_brushed", (0.24, h / 2 - 0.02, rz - 0.0004), (0.01, 0.13, 0.0006))
    b.cylinder("chrome", (0.24, h / 2 + 0.08, rz - 0.0003), 0.0055, 0.0005, "z", segments=16)
    b.box("cavity", (0.24, h / 2 + 0.08, rz - 0.0006), (0.0012, 0.006, 0.0002))
    for y in (0.3, h / 2, h - 0.3):
        b.cylinder("satin_alloy", (-0.27, y, rz + 0.0003), 0.0022, 0.06, "y", segments=12)
    for x in (-1, 1):
        for y in (0.4, h - 0.4):
            b.cylinder("chrome", (x * (w / 2 - 0.0002), y, d / 2 - 0.2), 0.008, 0.0004, "x", segments=16)
            b.box("cavity", (x * (w / 2 + 0.00005), y, d / 2 - 0.2), (0.0002, 0.0018, 0.011))
    for fan_x in (-0.13, 0.13):
        for i in range(7):
            angle = math.radians(i * 360 / 7)
            bx, bz = fan_x + 0.06 * math.cos(angle), -0.15 + 0.06 * math.sin(angle)
            b.box("bezel_dark", (bx, h + 0.0045, bz), (0.05, 0.002, 0.018))
        for r in (0.05, 0.075, 0.098):
            for i in range(24):
                a = math.radians(i * 15)
                b.box("chrome", (fan_x + r * math.cos(a), h + 0.0085, -0.15 + r * math.sin(a)), (0.004, 0.001, 0.004))
    for i in range(30):
        b.box("bezel_dark", (-0.145 + i * 0.01, h + 0.0052, 0.3), (0.002, 0.0003, 0.07))
    for x in (-1, 1):
        for z in (-1, 1):
            for y in (0.1 + 0.0001, h - 0.0001):
                b.cylinder("chrome", (x * (w / 2 - 0.09), y, z * (d / 2 - 0.12)), 0.004, 0.0004, "y", segments=10)


def _pedestal(b: Builder, x: float, front: float, bottom: float, width: float, height: float, depth: float) -> None:
    """Three front-opening instrument drawers. Tray and compartment coordinates share a local floor."""
    wall = 0.012
    for sign in (-1, 1):
        b.box(
            "light_grey",
            (x + sign * (width - wall) / 2, bottom + height / 2, front - depth / 2),
            (wall, height, depth),
        )
        b.box(
            "light_grey",
            (x, bottom + height / 2 + sign * (height - wall) / 2, front - depth / 2),
            (width - 2 * wall, wall, depth),
        )
    b.box("steel", (x, bottom + height / 2, front - depth + wall / 2), (width - 2 * wall, height - 2 * wall, wall))
    compartments = []
    actuators = []
    pitch = (height - 2 * wall) / 3
    tray_w, tray_d = width - 0.050, depth - 0.030
    for i in range(3):
        cid = f"drawer_{i + 1}"
        drawer = b.part(cid, (x, bottom + wall + i * pitch + 0.006, front))
        floor = _drawer_tray(drawer, tray_w=tray_w, tray_d=tray_d, tray_z=-tray_d / 2, side_h=pitch - 0.036)
        drawer.beveled_box("panel", (0, pitch / 2 - 0.006, 0.006), (width - 0.028, pitch - 0.004, 0.012), 0.002)
        drawer.rounded_box(
            "aluminum_brushed", (0, pitch * 0.68, 0.030), (0.170, 0.013, 0.012), 0.004, axis="x", corner_segs=2
        )
        for sx in (-1, 1):
            drawer.box("steel", (sx * 0.078, pitch * 0.68, 0.018), (0.012, 0.012, 0.012))
            if b.detail == "detail":
                _flush_screw(drawer, (sx * 0.078, pitch * 0.68, 0.036))
                for dz in (0.15, 0.50, 0.85):
                    _flush_screw(drawer, (sx * (tray_w / 2 + 0.009), 0.038, -tray_d * dz), axis="x", sign=sx)
        compartments.append(
            {
                "id": cid,
                "kind": "drawer",
                "label": f"Drawer {i + 1}",
                "width_mm": round((tray_w - 0.024) * 1000),
                "depth_mm": round((tray_d - 0.014) * 1000),
                "height_mm": round((pitch - 0.040) * 1000),
                "door_nodes": [],
                "attach_to_node": cid,
                "surface_origin_m": [0.0, floor, -tray_d / 2 + 0.005],
            }
        )
        actuators.append(
            {"node": cid, "kind": "slide", "axis": "z", "compartment_id": cid, "travel_m": round(tray_d * 0.82, 3)}
        )
    b.storage_spec = {"schema_version": 2, "compartments": compartments, "actuators": actuators}


def _bench_outlets(b: Builder, y: float, z: float) -> None:
    """Recesses and contacts in an eight-position grounded socket strip."""
    for i in range(8):
        x = -0.7 + 0.2 * i
        b.cylinder("bezel_dark", (x, y, z + 0.0005), 0.0175, 0.001, "z")
        for sign in (-1, 1):
            b.cylinder("cavity", (x + sign * 0.0095, y, z + 0.0012), 0.0026, 0.0004, "z")
            b.box("chrome", (x, y + sign * 0.014, z + 0.0015), (0.005, 0.006, 0.001))
            _flush_screw(b, (x + sign * 0.021, y, z), radius=0.0018)


def _equipment_plate(b: Builder, label: str, centre: Vec, width: float = 0.118) -> None:
    """Riveted aluminium nameplate on the front edge of a grounded chassis."""
    x, y, z = centre
    b.decal("ground_tag", textures.station_plate(label), (x, y, z + 0.00035), width, width / 5)
    for sign in (-1, 1):
        _flush_screw(b, (x + sign * (width / 2 + 0.007), y, z), radius=0.002)


def lab_workbench() -> Builder:
    """1800 × 1750 × 850 mm, worktop at 900 mm, with an upper shelf, power rail and task light."""
    b = Builder()
    w, d, top = 1.8, 0.85, 0.9
    for x in (-1, 1):
        for z in (-1, 1):
            b.box("light_grey", (x * (w / 2 - 0.05), (top - 0.04) / 2, z * (d / 2 - 0.05)), (0.05, top - 0.04, 0.05))
            b.cylinder("rubber", (x * (w / 2 - 0.05), 0.01, z * (d / 2 - 0.05)), 0.03, 0.02)
        b.box("light_grey", (x * (w / 2 - 0.05), 0.15, 0), (0.04, 0.04, d - 0.1))  # side stretchers
    b.box("light_grey", (0, 0.15, -(d / 2 - 0.05)), (w - 0.1, 0.04, 0.04))
    b.box("steel", (-0.231, 0.18, 0), (1.188, 0.02, d - 0.15))  # lower shelf
    b.box("worktop", (0, top - 0.02, 0), (w, 0.04, d))
    b.box("rubber", (0, top - 0.02, d / 2 + 0.002), (w, 0.04, 0.004))  # edge band
    b.box("esd_mat", (0, top + 0.002, 0.02), (w - 0.1, 0.004, d - 0.16))
    b.box("led_green", (w / 2 - 0.1, top + 0.006, d / 2 - 0.1), (0.03, 0.006, 0.02))  # ESD ground point
    # Drawer pedestal.
    _pedestal(b, 0.59, 0.374, 0.06, 0.45, 0.80, 0.710)
    # Uprights, upper shelf, power rail and task light.
    for x in (-1, 1):
        b.box("light_grey", (x * (w / 2 - 0.05), top + 0.42, -(d / 2 - 0.04)), (0.05, 0.84, 0.05))
    b.box("light_grey", (0, top + 0.82, -(d / 2 - 0.04)), (w, 0.04, 0.05))
    b.box("steel", (0, top + 0.55, -(d / 2 - 0.18)), (w - 0.06, 0.025, 0.3))
    b.box("led_white", (0, top + 0.53, -(d / 2 - 0.25)), (w - 0.3, 0.015, 0.03))
    b.box("panel", (0, top + 0.12, -(d / 2 - 0.05)), (w - 0.2, 0.07, 0.05))
    for i in range(8):
        b.box("socket", (-0.7 + i * 0.2, top + 0.12, -(d / 2 - 0.077)), (0.06, 0.045, 0.004))
    if b.detail == "detail":
        _bench_outlets(b, top + 0.12, -d / 2 + 0.079)
        _equipment_plate(b, "ESD WORKSTATION", (-0.66, top - 0.02, d / 2 + 0.004))
    return b


def _storage_space(
    cid: str, label: str, kind: str, origin: Vec, size_mm: tuple[int, int, int], *doors: str
) -> dict[str, Any]:
    width, height, depth = size_mm
    return {
        "id": cid,
        "label": label,
        "kind": kind,
        "width_mm": width,
        "depth_mm": depth,
        "height_mm": height,
        "attach_to_node": None,
        "surface_origin_m": list(origin),
        "door_nodes": list(doors),
    }


def _storage_hinge(node: str, angle: int, cid: str, axis: str = "y") -> dict[str, Any]:
    return {"node": node, "kind": "hinge", "axis": axis, "open_angle_deg": angle, "covers_compartments": [cid]}


def _cabinet_hinge(door: Builder, y: float, direction: int, thickness: float) -> None:
    """Three knuckles around the door node's vertical pivot, with a bolted leaf."""
    door.cylinder("chrome", (0, y, 0), 0.003, 0.077, segments=10)
    for i in (-1, 0, 1):
        door.cylinder("frame" if i else "steel", (0, y + i * 0.025, 0), 0.007, 0.024, segments=12)
    door.box("frame", (direction * 0.012, y, thickness / 2 + 0.001), (0.024, 0.050, 0.002))
    _chassis_screws(door, [(direction * 0.015, y + dy, thickness / 2 + 0.002) for dy in (-0.014, 0.014)])


def _cam_lock(part: Builder, x: float, y: float, z: float) -> None:
    part.cylinder("rubber", (x, y, z + 0.001), 0.013, 0.002, "z")
    part.cylinder("chrome", (x, y, z + 0.004), 0.010, 0.004, "z")
    part.box("cavity", (x, y, z + 0.0063), (0.002, 0.012, 0.0006))
    part.box("steel", (x, y + 0.012, -z - 0.002), (0.012, 0.042, 0.004))


def _storage_card(part: Builder, label: str, x: float, y: float, z: float, width: float = 0.09) -> None:
    height = width * 112 / 512
    part.box("frame", (x, y, z + 0.001), (width + 0.008, height + 0.006, 0.002))
    part.decal(f"card_{label}", textures.storage_card(label), (x, y, z + 0.0024), width, height)
    if part.detail == "detail":
        for sign in (-1, 1):
            part.box("chrome", (x, y + sign * (height / 2 + 0.001), z + 0.0022), (width + 0.006, 0.002, 0.0008))


def _drawer_fittings(
    part: Builder, number: int, width: float, depth: float, z: float, floor: float, face: float
) -> None:
    """Low removable dividers leave the middle clear. The inner race travels with the drawer."""
    _storage_card(part, f"D{number:02d}", -width * 0.32, 0.027, face, 0.084)
    if part.detail != "detail":
        return
    for side in (-1, 1):
        part.box("panel", (side * (width / 2 - 0.09), floor + 0.016, z), (0.002, 0.032, depth - 0.024))
        for dz in (-0.10, 0.0, 0.10):
            part.box("panel", (side * (width / 2 - 0.05), floor + 0.016, z + dz), (0.078, 0.032, 0.002))
        x = side * (width / 2 + 0.0095)
        part.box("cavity", (x, 0.034, z - 0.01), (0.001, 0.008, depth - 0.05))
        for edge in (-1, 1):
            part.box("chrome", (x, 0.034 + edge * 0.005, z - 0.01), (0.003, 0.002, depth - 0.05))
        for i in range(12):
            part.cylinder("chrome", (x, 0.034, z + (i - 5.5) * 0.03), 0.003, 0.003, "x", segments=8)


def storage_cabinet() -> Builder:
    """1000 × 1950 × 500 mm hollow two-tier cabinet with 4 hinged doors (glazed upper) and 5 interior shelves."""
    b = Builder()
    w, h, d = 1.0, 1.95, 0.50
    plinth_h = 0.06
    wall, back, bottom, top = 0.024, 0.020, 0.022, 0.024
    b.beveled_box("frame", (0, 0.037, 0), (w - 0.04, 0.046, d - 0.04), 0.003)
    for sx in (-1, 1):
        for sz in (-1, 1):
            x, z = sx * 0.445, sz * 0.192
            b.cylinder("rubber", (x, 0.005, z), 0.027, 0.010, segments=12)
            b.cylinder("steel", (x, 0.012, z), 0.012, 0.004, segments=6)
    _hollow_carcass(b, "light_grey", w, h - plinth_h, d, plinth_h, wall=wall, back=back, bottom=bottom, top=top)

    inner_w = w - 2 * wall  # 0.952 m
    shelf_d = 0.440
    shelf_z = 0.005
    # Horizontal mid-deck separating lower opaque bay from upper glazed bay.
    mid_y = 1.030
    b.box("light_grey", (0.0, mid_y, 0.008), (inner_w, 0.024, d - back - 0.012))
    # Interior steel shelves.
    for sy in (0.550, 1.340, 1.636):
        b.box("steel", (0.0, sy, shelf_z), (inner_w - 0.006, 0.016, shelf_d))

        if b.detail == "detail":
            for sx in (-1, 1):
                for sz in (-1, 1):
                    b.cylinder("chrome", (sx * 0.467, sy - 0.012, sz * 0.175), 0.004, 0.018, "x")
    if b.detail == "detail":
        for sx in (-1, 1):
            for sz in (-1, 1):
                for i in range(54):
                    b.cylinder("cavity", (sx * 0.4758, 0.10 + 0.032 * i, sz * 0.175), 0.003, 0.0004, "x", segments=8)

    # 4 hinged doors pivoted at outer vertical edges so left swings -108 deg and right swings +108 deg outward (+Z).
    door_w = w / 2 - 0.014  # 0.486 m
    door_t = 0.020
    hinge_z = d / 2 + door_t / 2
    lower_cy, lower_h = 0.545, 0.946
    upper_cy, upper_h = 1.490, 0.880
    for side, prefix, angle in ((-1, "left", -108.0), (1, "right", 108.0)):
        hinge_x = side * (w / 2 - 0.012)
        sign = -side  # +1 for left door (extends +X from hinge), -1 for right door (extends -X)
        # Lower solid door.
        ld = b.part(f"door_lower_{prefix}", pivot=(hinge_x, lower_cy, hinge_z))
        ld.beveled_box("light_grey", (sign * door_w / 2, 0.0, 0.0), (door_w, lower_h, door_t), 0.003)
        ld.box("chrome", (sign * (door_w - 0.036), 0.30, door_t / 2 + 0.012), (0.014, 0.18, 0.014))
        _storage_card(ld, prefix.upper(), sign * door_w / 2, 0.28, door_t / 2, 0.12)
        # Upper glazed door (4 frame stiles/rails around translucent glazing pane).
        ud = b.part(f"door_upper_{prefix}", pivot=(hinge_x, upper_cy, hinge_z))
        stile = 0.048
        ud.box("light_grey", (sign * stile / 2, 0.0, 0.0), (stile, upper_h, door_t))
        ud.box("light_grey", (sign * (door_w - stile / 2), 0.0, 0.0), (stile, upper_h, door_t))
        ud.box("light_grey", (sign * door_w / 2, upper_h / 2 - stile / 2, 0.0), (door_w - 2 * stile, stile, door_t))
        ud.box("light_grey", (sign * door_w / 2, -upper_h / 2 + stile / 2, 0.0), (door_w - 2 * stile, stile, door_t))
        ud.box("cabinet_glazing", (sign * door_w / 2, 0.0, 0.0), (door_w - 2 * stile, upper_h - 2 * stile, 0.004))
        ud.box("chrome", (sign * (door_w - 0.026), -0.26, door_t / 2 + 0.012), (0.014, 0.18, 0.014))

        ud.rounded_collar(
            "rubber", (sign * door_w / 2, 0, 0.003), (door_w - 2 * stile, upper_h - 2 * stile, 0.010), 0.007, 0.008
        )
        if b.detail == "detail":
            ld.beveled_box(
                "powder_light_grey", (sign * door_w / 2, 0, -0.012), (door_w - 0.032, lower_h - 0.032, 0.004), 0.001
            )
            ud.rounded_collar(
                "powder_light_grey",
                (sign * door_w / 2, 0, -0.012),
                (door_w - 0.016, upper_h - 0.016, 0.004),
                0.036,
                0.012,
            )
            for leaf, handle_y, inset in ((ld, 0.30, 0.036), (ud, -0.26, 0.026)):
                for edge in (-1, 1):
                    _cabinet_hinge(leaf, edge * 0.345, sign, door_t)
                    leaf.cylinder(
                        "chrome", (sign * (door_w - inset), handle_y + edge * 0.082, 0.0125), 0.007, 0.005, "z"
                    )
                if side == 1:
                    _cam_lock(leaf, sign * (door_w - 0.026), 0.0, door_t / 2)

    lower_doors = ["door_lower_left", "door_lower_right"]
    upper_doors = ["door_upper_left", "door_upper_right"]
    shelf_defs = (
        ("shelf_1", "Lower bay — Shelf 1 (Bottom)", 0.082, 450, lower_doors),
        ("shelf_2", "Lower bay — Shelf 2", 0.558, 450, lower_doors),
        ("shelf_3", "Upper bay — Shelf 3", 1.042, 285, upper_doors),
        ("shelf_4", "Upper bay — Shelf 4", 1.348, 275, upper_doors),
        ("shelf_5", "Upper bay — Shelf 5 (Top)", 1.644, 275, upper_doors),
    )
    b.storage_spec = {
        "schema_version": STORAGE_SPEC_SCHEMA_VERSION,
        "compartments": [
            {
                "id": cid,
                "label": label,
                "kind": "shelf",
                "width_mm": 930,
                "depth_mm": 430,
                "height_mm": clear_h,
                "attach_to_node": None,
                "surface_origin_m": [0.0, surface_y, shelf_z],
                "door_nodes": doors,
            }
            for cid, label, surface_y, clear_h, doors in shelf_defs
        ],
        "actuators": [
            {
                "node": "door_lower_left",
                "kind": "hinge",
                "axis": "y",
                "open_angle_deg": -108.0,
                "covers_compartments": ["shelf_1", "shelf_2"],
            },
            {
                "node": "door_lower_right",
                "kind": "hinge",
                "axis": "y",
                "open_angle_deg": 108.0,
                "covers_compartments": ["shelf_1", "shelf_2"],
            },
            {
                "node": "door_upper_left",
                "kind": "hinge",
                "axis": "y",
                "open_angle_deg": -108.0,
                "covers_compartments": ["shelf_3", "shelf_4", "shelf_5"],
            },
            {
                "node": "door_upper_right",
                "kind": "hinge",
                "axis": "y",
                "open_angle_deg": 108.0,
                "covers_compartments": ["shelf_3", "shelf_4", "shelf_5"],
            },
        ],
    }
    return b


def storage_shelving() -> Builder:
    """1200 × 1800 × 500 mm open five-tier steel shelving unit ready for direct equipment placement."""
    b = Builder()
    w, d = 1.20, 0.50
    for x in (-1, 1):
        for z in (-1, 1):
            ux, uz = x * 0.578, z * 0.228
            b.beveled_box("frame", (ux, 0.008, uz), (0.044, 0.016, 0.044), 0.002)
            b.box("steel", (ux, 0.908, uz + z * 0.016), (0.04, 1.784, 0.004))
            b.box("steel", (ux + x * 0.018, 0.908, uz - z * 0.004), (0.004, 1.784, 0.036))
            if b.detail == "detail":
                for i in range(44):
                    ky = 0.05 + 0.040 * i
                    b.cylinder("cavity", (ux, ky, z * 0.2463), 0.006, 0.0006, "z", segments=10)
                    b.box("cavity", (ux, ky - 0.008, z * 0.2463), (0.006, 0.009, 0.0006))
    # Rear and side stability rails.
    for y in (0.30, 1.12):
        b.box("steel", (0.0, y, -d / 2 + 0.014), (w - 0.06, 0.018, 0.012))
    levels = (0.08, 0.49, 0.90, 1.31, 1.72)
    compartments = []
    for idx, y in enumerate(levels):
        b.beveled_box("wood_top", (0, y, 0), (1.114, 0.020, 0.48), 0.001)
        for side in (-1, 1):
            b.box("steel", (0, y - 0.009, side * 0.242), (1.116, 0.038, 0.004))
            b.box("steel", (0, y - 0.012, side * 0.222), (1.116, 0.004, 0.036))
        _storage_card(b, f"S{idx + 1:02d}", -0.426, y - 0.009, 0.244, 0.105)
        if b.detail == "detail":
            b.decal(
                "particle_board",
                textures.particle_board(),
                (0, y + 0.0003 + 0.010, 0),
                1.11,
                0.477,
                face="+y",
                roughness=0.82,
            )
            for side in (-1, 1):
                b.box("steel", (side * 0.571, y - 0.009, 0), (0.026, 0.038, 0.45))
        compartments.append(
            {
                "id": f"shelf_{idx + 1}",
                "label": f"Shelf {idx + 1}" + (" (Bottom)" if idx == 0 else " (Top)" if idx == 4 else ""),
                "kind": "shelf",
                "width_mm": 1110,
                "depth_mm": 450,
                "height_mm": 380 if idx < 4 else 420,
                "attach_to_node": None,
                "surface_origin_m": [0.0, round(y + 0.010, 4), 0.0],
                "door_nodes": [],
            }
        )
    b.storage_spec = {
        "schema_version": STORAGE_SPEC_SCHEMA_VERSION,
        "compartments": compartments,
        "actuators": [],
    }
    return b


def _instrument_rear(b: Builder, w: float, h: float, d: float, cy: float, *, cx: float = 0.0, cz: float = 0.0) -> None:
    """Fasteners around a folded cover and a rear bank of radiused air inlets above the I/O bay."""
    back = cz - d / 2
    for sx in (-1, 1):
        for sy in (-1, 1):
            _flush_screw(b, (cx + sx * (w / 2 - 0.014), cy + sy * (h / 2 - 0.016), back), sign=-1)
            _flush_screw(b, (cx + sx * (w / 2 - 0.013), cy + h / 2, cz + sy * d * 0.34), axis="y")
    _vent_bank(b, (cx, cy + h * 0.29, back), w * 0.62, h * 0.135, 26)


def _case_sides(b: Builder, width: float, y: float, z: float, pitch: float, *, grip: bool = False) -> None:
    """Pairs of countersunk case screws flanking either a ribbed grip or a short vent bank."""
    for side in (-1, 1):
        x = side * width / 2
        for end in (-1, 1):
            _flush_screw(b, (x, y, z + end * pitch / 2), axis="x", sign=side, radius=0.00165)
        if grip:
            for i in range(9):
                b.rounded_box(
                    "rubber",
                    (x + side * 0.00018, y, z + (i - 4) * pitch * 0.07),
                    (0.00036, 0.010, 0.0018),
                    0.0008,
                    axis="x",
                    corner_segs=3,
                )
        else:
            _vent_bank(b, (x, y, z), pitch * 0.64, 0.007, 12, axis="x", sign=side)


def _decoupling_caps(b: Builder, x: float, y: float, z: float, count: int) -> None:
    """A row of 0805 ceramics (2 × 1.25 mm), with tin end caps and exposed solder pads."""
    for i in range(count):
        cx = x + (i - (count - 1) / 2) * 0.00254
        b.box("copper", (cx, y + 0.0001, z), (0.0015, 0.0002, 0.0027))
        b.beveled_box("panel", (cx, y + 0.00063, z), (0.00125, 0.00086, 0.0013), 0.0001)
        for sign in (-1, 1):
            b.box("satin_alloy", (cx, y + 0.00063, z + sign * 0.000825), (0.00125, 0.00086, 0.00035))


def benchtop_instrument() -> Builder:
    """261 × 104 × 304 mm 6.5-digit benchtop digital multimeter (Keysight 34461A / Fluke 8846A style)."""
    b = Builder()
    w, h, d = 0.261, 0.104, 0.304
    for x in (-1, 1):
        for z in (-1, 1):
            b.rounded_box(
                "rubber", (x * (w / 2 - 0.025), 0.005, z * (d / 2 - 0.032)), (0.026, 0.010, 0.030), 0.004, axis="y"
            )
    body_h = h - 0.010
    body_cy = 0.010 + body_h / 2
    b.rounded_box("light_grey", (0, body_cy, -0.003), (w, body_h, d - 0.006), 0.009, axis="z", corner_segs=6)
    b.rounded_collar(
        "panel", (0, body_cy, d / 2 - 0.003), (w + 0.006, body_h + 0.006, 0.020), 0.007, 0.011, axis="z", corner_segs=6
    )
    b.rounded_box("bezel_dark", (0, body_cy, d / 2 - 0.001), (w - 0.006, body_h - 0.006, 0.010), 0.007, axis="z")
    fz = d / 2 + 0.0045
    b.decal(
        "dmm_front",
        textures.tex_dmm_front(),
        (0, body_cy, fz),
        w - 0.010,
        body_h - 0.010,
        face="+z",
        metallic=0.08,
        roughness=0.40,
        emissive=0.42,
    )
    # 5 recessed 4mm safety banana input jacks (4W Sense HI/LO, Input HI/LO, 10A Fused).
    jacks = (
        (0.044, body_cy + 0.014, "red_terminal"),
        (0.076, body_cy + 0.014, "red_terminal"),
        (0.044, body_cy - 0.018, "bezel_dark"),
        (0.076, body_cy - 0.018, "bezel_dark"),
        (0.106, body_cy - 0.018, "red_terminal"),
    )
    for jx, jy, mat in jacks:
        b.cylinder(mat, (jx, jy, fz + 0.0045), 0.0068, 0.009, axis="z", segments=14)
        b.cylinder("cavity", (jx, jy, fz + 0.0092), 0.0040, 0.0015, axis="z", segments=12)
        b.cylinder("gold", (jx, jy, fz + 0.0085), 0.0018, 0.0025, axis="z", segments=10)
    # Side cooling slots & rear IEC/LAN/GPIB bay.
    for side in (-1, 1):
        for i in range(4):
            b.box("cavity", (side * (w / 2 + 0.0005), 0.032 + i * 0.014, -0.02), (0.002, 0.005, 0.14))
    b.box("bezel_dark", (-0.06, body_cy, -d / 2 - 0.002), (0.032, 0.024, 0.004))
    b.box("chrome", (0.055, body_cy, -d / 2 - 0.003), (0.050, 0.022, 0.006))
    if b.detail == "detail":
        _instrument_rear(b, w, body_h, d, body_cy)
    return b


def computer_tower() -> Builder:
    """200 × 450 × 450 mm engineering workstation tower with mesh intake bezel & brushed aluminum trim."""
    b = Builder()
    w, h, d = 0.20, 0.45, 0.45
    for x in (-1, 1):
        for z in (-1, 1):
            b.cylinder("rubber", (x * (w / 2 - 0.028), 0.006, z * (d / 2 - 0.042)), 0.015, 0.012)
    # Beveled matte-black anodized workstation chassis.
    b.beveled_box("bezel_dark", (0, h / 2 + 0.006, 0), (w, h - 0.012, d), bevel=0.006)
    # Brushed aluminum front frame rim & textured ventilation/IO bezel.
    b.rounded_box(
        "aluminum_brushed", (0, h / 2 + 0.006, d / 2 + 0.004), (w - 0.008, h - 0.022, 0.009), 0.010, axis="z"
    )
    b.decal(
        "ws_front",
        textures.tex_workstation_front(),
        (0, h / 2 + 0.006, d / 2 + 0.009),
        w - 0.016,
        h - 0.030,
        face="+z",
        metallic=0.25,
        roughness=0.52,
    )
    # Recessed dark tinted side panel with aluminum trim & internal heatsink/GPU silhouette.
    b.box("cavity", (w / 2 - 0.004, h / 2 + 0.012, -0.01), (0.008, h - 0.09, d - 0.09))
    b.box("aluminum_brushed", (w / 2 + 0.0005, h / 2 + 0.012, -0.01), (0.002, h - 0.082, d - 0.082))
    b.box("glass", (w / 2 + 0.0018, h / 2 + 0.012, -0.01), (0.002, h - 0.096, d - 0.096))
    # Rear exhaust fan grille & PSU bay.
    b.cylinder("cavity", (0, h - 0.11, -d / 2 - 0.001), 0.052, 0.004, axis="z")
    b.box("panel", (0, 0.065, -d / 2 - 0.002), (w - 0.04, 0.085, 0.004))
    if b.detail == "detail":
        for sx in (-1, 1):
            for sy in (-1, 1):
                _flush_screw(b, (w / 2 + 0.0028, 0.237 + sy * 0.158, -0.01 + sx * 0.158), axis="x", radius=0.004)
        for i in range(5):
            y = 0.132 + i * 0.019
            b.beveled_box("satin_alloy", (0, y, -0.226), (0.135, 0.016, 0.002), 0.0006)
            _vent_bank(b, (0, y, -0.227), 0.109, 0.008, 15)
            _flush_screw(b, (-0.061, y, -0.227), sign=-1)
        _vent_bank(b, (0.02, 0.065, -0.229), 0.088, 0.049, 19)
        for i in range(11):
            b.box("rail", (0, 0.34 + (i - 5) * 0.009, -0.2284), (0.103, 0.002, 0.0008))
    return b


def monitor() -> Builder:
    """610 × 455 × 200 mm 27-inch engineering display with sculpted aluminum stand & dark IDE screen."""
    b = Builder()
    # Sculpted brushed-aluminum pedestal base resting flush on y = 0.
    b.rounded_box("aluminum_brushed", (0, 0.007, 0.005), (0.27, 0.014, 0.19), 0.016, axis="y")
    b.box("rubber", (0, 0.0015, 0.005), (0.25, 0.003, 0.17))
    # Tapered aluminum vertical stand column with cable-routing cutout detail.
    b.rotated_box("aluminum_brushed", (0, 0.155, -0.058), (0.056, 0.29, 0.018), rx=-0.08)
    b.box("cavity", (0, 0.085, -0.052), (0.022, 0.055, 0.022))  # cable pass-through hole
    # The close-up plate has room for the real 100 mm mounting pattern.
    hub_size = (0.116, 0.116, 0.028) if b.detail == "detail" else (0.11, 0.10, 0.028)
    b.box("bezel_dark", (0, 0.295, -0.036), hub_size)
    # Ultra-slim rounded-corner display housing with micro-bezel & silver bottom chin.
    pw, ph = 0.61, 0.355
    b.rounded_box("bezel_dark", (0, 0.295, -0.012), (pw, ph, 0.020), 0.008, axis="z")
    b.box("aluminum_brushed", (0, 0.295 - ph / 2 + 0.006, -0.001), (pw - 0.014, 0.010, 0.003))
    b.decal(
        "mon_screen",
        textures.tex_monitor_screen(),
        (0, 0.299, -0.0015),
        pw - 0.018,
        ph - 0.024,
        face="+z",
        metallic=0.05,
        roughness=0.22,
        emissive=0.45,
    )
    b.box("led_white", (pw / 2 - 0.032, 0.295 - ph / 2 + 0.006, 0.001), (0.008, 0.0025, 0.001))
    if b.detail == "detail":
        _display_back(b, 0.295, -0.022, -0.05)
        for i in range(5):
            b.cylinder("rubber", (0.19 + i * 0.013, 0.132, -0.023), 0.0038, 0.002, "z")
        # Neoprene grommet around the cable route in the angled stand.
        b.rounded_collar("rubber", (0, 0.085, -0.063), (0.031, 0.064, 0.005), 0.0045, 0.009)
    return b


def vesa_monitor() -> Builder:
    """560 × 380 × 60 mm flat panel with no stand, for a VESA 100 mount (a rack's monitor carriage or a wall arm).

    The size of the slim panels in the embedded test rack's original model. Screen faces +z; the back carries a
    flat 120 mm VESA pad with four M4 holes 100 mm apart, the middle of the panel.
    """
    b = Builder()
    w, h = 0.56, 0.38
    # Slim front frame with the screen, over a shallower rear housing that leaves the edges thin.
    b.rounded_box("bezel_dark", (0.0, h / 2, 0.018), (w, h, 0.024), 0.006, axis="z")
    b.rounded_box("bezel_dark", (0.0, h / 2 - 0.005, -0.012), (w - 0.08, h - 0.08, 0.036), 0.03, axis="z")
    b.box("aluminum_brushed", (0.0, 0.012, 0.0302), (w - 0.016, 0.010, 0.0006))  # silver chin strip
    b.decal(
        "vesa_mon_screen",
        textures.tex_monitor_screen(),
        (0.0, 0.026 + (h - 0.038) / 2, 0.0303),
        w - 0.024,
        h - 0.038,
        face="+z",
        metallic=0.05,
        roughness=0.22,
        emissive=0.45,
    )
    b.box("led_white", (w / 2 - 0.032, 0.012, 0.0306), (0.008, 0.0025, 0.0006))
    b.box("rubber", (0.0, h / 2, -0.031), (0.12, 0.12, 0.002))  # VESA pad
    if b.detail == "detail":
        _display_back(b, h / 2, -0.030, -0.032)
        b.box("cavity", (0.12, 0.075, -0.0301), (0.10, 0.018, 0.0004))
        for i in range(4):
            b.box("steel", (0.085 + i * 0.022, 0.075, -0.0302), (0.012, 0.006, 0.0004))
    return b
