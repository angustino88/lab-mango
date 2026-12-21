"""Embedded lab devices and stations, batch 3 (original designs, no vendor marks)."""

import math

from .. import textures
from .builder import Builder
from .core_models import _case_sides
from .instrument_parts import (
    _bnc_port,
    _fan_grille,
    _iec_inlet,
    _rotary_encoder,
    _shrouded_banana_jack,
    _tubular_handle,
)
from .parts import _usb_receptacle, _vector_rj45
from .vector_interfaces import _vector_binder_port, _vector_db9, _vector_usb_c

# --- Embedded lab devices and stations, batch 3 (original designs, no vendor marks) ------------------------
# Each panel's port legends come from ``textures.lab_panel``; ports sit at ``textures.legend_x`` so the printed
# labels and the modelled connectors line up.


def _instrument_case(
    b: Builder, w: float, h: float, d: float, *, finish: str = "bezel_dark", foot: float = 0.006, radius: float = 0.006
) -> tuple[float, float]:
    """Rounded instrument body on four feet, front bezel ring and rear plate. Returns (centre y, body height)."""
    inset = min(0.03, w * 0.12)
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - inset), foot / 2, sz * (d / 2 - inset)), 0.007, foot, segments=16)
    body_h = h - foot
    cy = foot + body_h / 2
    b.rounded_box(finish, (0, cy, 0), (w, body_h, d - 0.006), radius, axis="z", corner_segs=8)
    b.rounded_collar(
        "bezel_dark",
        (0, cy, d / 2 - 0.004),
        (w + 0.002, body_h + 0.002, 0.008),
        0.006,
        radius,
        axis="z",
        corner_segs=8,
    )
    b.box("frame", (0, cy, -d / 2 + 0.002), (w - 0.012, body_h - 0.012, 0.004))
    return cy, body_h


def _side_vents(b: Builder, w: float, cy: float, d: float, height: float, count: int = 9) -> None:
    """Stamped ventilation slots on both side walls."""
    for sx in (-1, 1):
        for i in range(count):
            z = -d * 0.3 + i * d * 0.6 / max(1, count - 1)
            b.box("cavity", (sx * (w / 2 + 0.0004), cy, z), (0.001, height, 0.004))


def _bail_handle(b: Builder, w: float, cy: float, z_hub: float, z_front: float) -> None:
    """Folded carry bail under the front of a bench instrument, with side hubs."""
    x = w / 2 + 0.008
    for sx in (-1, 1):
        b.cylinder("bezel_dark", (sx * (w / 2 + 0.004), cy, z_hub), 0.012, 0.008, axis="x", segments=20)
    b.tube(
        "bezel_dark",
        [
            (-x, cy, z_hub),
            (-x, 0.03, z_front - 0.01),
            (-x + 0.012, 0.014, z_front),
            (x - 0.012, 0.014, z_front),
            (x, 0.03, z_front - 0.01),
            (x, cy, z_hub),
        ],
        0.0045,
        segments=12,
    )


def _dc_jack(b: Builder, x: float, y: float, z: float, *, face: int = -1) -> None:
    b.cylinder("chrome", (x, y, z + face * 0.003), 0.0042, 0.006, axis="z", segments=16)
    b.cylinder("cavity", (x, y, z + face * 0.006), 0.0026, 0.0012, axis="z", segments=12)
    b.cylinder("gold", (x, y, z + face * 0.0055), 0.0008, 0.002, axis="z", segments=6)


def _status_leds(b: Builder, xs: list[float], y: float, z: float, mats: tuple[str, ...]) -> None:
    for i, x in enumerate(xs):
        b.sphere(mats[i % len(mats)], (x, y, z), 0.0018, lat_segs=6, lon_segs=10)


def _din_rail(b: Builder, length: float, y: float = 0.0, z: float = 0.0) -> float:
    """35 mm top-hat rail lying on the bench along X. Returns the height of its top face."""
    b.box("steel", (0, y + 0.00075, z), (length, 0.0015, 0.027))
    for sz in (-1, 1):
        b.box("steel", (0, y + 0.004, z + sz * 0.0135), (length, 0.008, 0.0012))
        b.box("steel", (0, y + 0.0075, z + sz * 0.016), (length, 0.001, 0.006))
    for i in range(int(length / 0.025)):
        b.box("cavity", (-length / 2 + 0.0125 + i * 0.025, y + 0.0016, z), (0.015, 0.0004, 0.0052))
    return y + 0.008


def bench_digital_multimeter() -> Builder:
    """260 × 105 × 300 mm 6½-digit bench multimeter with display, soft keys, range dial and shrouded inputs."""
    b = Builder()
    w, h, d = 0.26, 0.105, 0.30
    cy, body_h = _instrument_case(b, w, h, d, finish="light_grey")
    fz = d / 2
    b.box("bezel_dark", (0, cy, fz - 0.0025), (w - 0.014, body_h - 0.012, 0.001))
    b.rounded_box("bezel_dark", (-0.052, cy + 0.014, fz - 0.001), (0.096, 0.056, 0.004), 0.003, axis="z")
    screen = textures.lab_screen("DC voltage", ("+12.034 51 V", "RANGE 100 V  AUTO  NPLC 10"), "#ffcf5a")
    b.decal("dmm_screen", screen, (-0.052, cy + 0.014, fz + 0.0012), 0.084, 0.0473, emissive=0.45, roughness=0.2)
    for i in range(6):
        b.rounded_box(
            "satin_alloy", (-0.1 + i * 0.019, cy - 0.024, fz + 0.001), (0.014, 0.008, 0.004), 0.002, axis="z"
        )
    for i, label_mat in enumerate(("accent", "satin_alloy", "satin_alloy", "satin_alloy")):
        b.rounded_box(label_mat, (-0.1 + i * 0.029, cy - 0.038, fz + 0.001), (0.022, 0.009, 0.004), 0.002, axis="z")
    b.rounded_box("led_green", (-0.115, cy + 0.038, fz + 0.0008), (0.008, 0.004, 0.002), 0.001, axis="z")
    _rotary_encoder(b, 0.07, cy + 0.026, fz - 0.001, radius=0.013, depth=0.010)
    strip_x, strip_w = 0.0695, 0.115
    labels = ("HI", "LO", "I", "S HI", "S LO")
    b.decal(
        "dmm_inputs",
        textures.lab_panel("Inputs", "CAT II 300 V", labels, "#ff6f61", aspect=strip_w / 0.022),
        (strip_x, cy - 0.012, fz + 0.0008),
        strip_w,
        0.022,
    )
    for i, mat in enumerate(("red_terminal", "bezel_dark", "red_terminal", "red_terminal", "bezel_dark")):
        _shrouded_banana_jack(b, strip_x + textures.legend_x(i, 5) * strip_w, cy - 0.034, fz - 0.002, mat)
    _side_vents(b, w, cy, d, body_h * 0.5)
    _bail_handle(b, w, cy, 0.09, fz - 0.002)
    rz = -d / 2
    _iec_inlet(b, -0.07, cy, rz, face=-1)
    _vector_rj45(b, -0.01, cy + 0.02, rz - 0.0008, face=-1, compact=True)
    _usb_receptacle(b, 0.03, cy + 0.02, rz - 0.0008, 0.012, 0.005, face=-1)
    _bnc_port(b, 0.0, cy - 0.022, rz, face=-1, compact=True)
    _bnc_port(b, 0.03, cy - 0.022, rz, face=-1, compact=True)
    _fan_grille(b, 0.09, cy, rz, 0.03, face=-1)
    return b


def usb_oscilloscope_module() -> Builder:
    """190 × 45 × 150 mm four-channel PC oscilloscope with finned aluminium body and rubber end caps."""
    b = Builder()
    w, h, d = 0.19, 0.045, 0.15
    foot = 0.004
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - 0.02), foot / 2, sz * (d / 2 - 0.02)), 0.006, foot, segments=14)
    body_h = h - foot - 0.006
    cy = foot + body_h / 2
    b.rounded_box("aluminum_brushed", (0, cy, 0), (w - 0.008, body_h, d - 0.02), 0.007, axis="z", corner_segs=8)
    for i in range(11):
        x = -w / 2 + 0.02 + i * (w - 0.04) / 10
        b.beveled_box("aluminum_brushed", (x, foot + body_h + 0.003, 0), (0.003, 0.006, d - 0.04), 0.0008)
    for sz in (-1, 1):
        b.rounded_collar(
            "rubber", (0, cy, sz * (d / 2 - 0.006)), (w, body_h + 0.004, 0.012), 0.005, 0.008, axis="z", corner_segs=8
        )
    fz = d / 2
    panel_w, panel_h = w - 0.02, body_h - 0.01
    labels = ("A", "B", "C", "D", "EXT")
    b.decal(
        "scope_face",
        textures.lab_panel("PC oscilloscope", "4 CH · 200 MHz", labels, "#3fb7ff", aspect=panel_w / panel_h),
        (0, cy, fz - 0.0045),
        panel_w,
        panel_h,
    )
    for i, ring in enumerate(("accent", "red_terminal", "segger_green", "yellow_terminal", None)):
        _bnc_port(b, textures.legend_x(i, 5) * panel_w, cy - 0.002, fz - 0.005, ring_mat=ring, compact=True)
    rz = -d / 2
    _vector_usb_c(b, -0.04, cy, rz + 0.005, face=-1)
    _dc_jack(b, 0.0, cy, rz + 0.005)
    b.cylinder("chrome", (0.04, cy, rz + 0.002), 0.003, 0.006, axis="z", segments=8)
    _status_leds(b, [0.06, 0.07], cy + 0.008, rz + 0.003, ("led_green", "led_amber"))
    return b


def multi_channel_can_interface() -> Builder:
    """170 × 42 × 125 mm isolated four-channel CAN FD and LIN interface with D-sub ports and rubber bumpers."""
    b = Builder()
    w, h, d = 0.17, 0.042, 0.125
    cy = h / 2
    b.rounded_box("bezel_dark", (0, cy, 0), (w - 0.02, h - 0.004, d - 0.004), 0.006, axis="z", corner_segs=8)
    for sx in (-1, 1):
        b.rounded_box("rubber", (sx * (w / 2 - 0.011), cy, 0), (0.022, h, d), 0.008, axis="x", corner_segs=8)
        for i in range(5):
            b.box("cavity", (sx * (w / 2 + 0.0004), cy, -0.04 + i * 0.02), (0.001, h * 0.5, 0.006))
    b.decal(
        "can_top",
        textures.lab_panel(
            "Bus interface",
            "Isolated 1 kV",
            ("CAN 1", "CAN 2", "CAN 3", "CAN 4"),
            "#46d39a",
            aspect=(w - 0.03) / (d - 0.02),
        ),
        (0, h - 0.0018, 0),
        w - 0.03,
        d - 0.02,
        face="+y",
    )
    fz = d / 2
    panel_w = w - 0.03
    b.decal(
        "can_front",
        textures.lab_panel(
            "CAN FD", "LIN · sync", ("CH1", "CH2", "CH3", "CH4"), "#46d39a", aspect=panel_w / (h - 0.01)
        ),
        (0, cy, fz - 0.0015),
        panel_w,
        h - 0.01,
    )
    for i in range(4):
        x = textures.legend_x(i, 4) * panel_w
        _vector_db9(b, x, cy - 0.003, fz - 0.002, face=1, compact=True)
        b.sphere(
            "led_green" if i % 2 == 0 else "led_cyan", (x, cy + 0.012, fz - 0.001), 0.0018, lat_segs=6, lon_segs=10
        )
    rz = -d / 2
    _vector_rj45(b, -0.03, cy, rz + 0.001, face=-1, compact=True)
    _vector_usb_c(b, 0.0, cy, rz + 0.003, face=-1)
    _dc_jack(b, 0.025, cy, rz + 0.002)
    _vector_binder_port(b, 0.05, cy, rz + 0.002, face=-1)
    return b


def automotive_ethernet_converter() -> Builder:
    """105 × 32 × 90 mm two-wire automotive Ethernet to RJ45 media converter with cast finned housing."""
    b = Builder()
    w, h, d = 0.105, 0.032, 0.09
    foot = 0.003
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - 0.012), foot / 2, sz * (d / 2 - 0.012)), 0.005, foot, segments=12)
    body_h = h - foot - 0.005
    cy = foot + body_h / 2
    b.rounded_box("cast_aluminum", (0, cy, 0), (w, body_h, d), 0.005, axis="z", corner_segs=8)
    for i in range(9):
        b.beveled_box(
            "cast_aluminum",
            (0, foot + body_h + 0.0025, -d / 2 + 0.01 + i * (d - 0.02) / 8),
            (w - 0.016, 0.005, 0.0025),
            0.0006,
        )
    fz = d / 2
    panel_w, panel_h = w - 0.012, body_h - 0.006
    b.decal(
        "t1_face",
        textures.lab_panel(
            "Media converter", "T1 ↔ BASE-T", ("T1 A", "T1 B", "RJ45"), "#ffb347", aspect=panel_w / panel_h
        ),
        (0, cy, fz + 0.0006),
        panel_w,
        panel_h,
    )
    for i in range(2):
        x = textures.legend_x(i, 3) * panel_w
        b.rounded_box(
            "fakra_blue" if i == 0 else "bezel_dark",
            (x, cy - 0.001, fz + 0.004),
            (0.014, 0.009, 0.008),
            0.002,
            axis="z",
        )
        b.box("cavity", (x, cy - 0.001, fz + 0.0082), (0.010, 0.006, 0.0006))
        for px in (-0.0025, 0.0025):
            b.box("gold", (x + px, cy - 0.001, fz + 0.0078), (0.0012, 0.0012, 0.002))
        b.sphere("led_amber", (x, cy + 0.0085, fz + 0.001), 0.0014, lat_segs=6, lon_segs=10)
    _vector_rj45(b, textures.legend_x(2, 3) * panel_w, cy - 0.001, fz + 0.0008, face=1, compact=True)
    rz = -d / 2
    _vector_usb_c(b, -0.025, cy, rz, face=-1)
    for i in range(4):
        b.box("white_enclosure", (0.012 + i * 0.006, cy, rz - 0.0012), (0.005, 0.009, 0.0024))
        b.box("bezel_dark", (0.012 + i * 0.006, cy + (0.002 if i % 2 else -0.002), rz - 0.0026), (0.003, 0.003, 0.001))
    if b.detail == "detail":
        _case_sides(b, w, cy, 0, 0.062)
    return b


def din_relay_module() -> Builder:
    """220 × 50 × 90 mm eight-channel relay board on a DIN rail carrier with screw terminals and status LEDs."""
    b = Builder()
    rail_top = _din_rail(b, 0.22)
    base_h = 0.014
    b.rounded_box("light_grey", (0, rail_top + base_h / 2, 0), (0.205, base_h, 0.09), 0.003, axis="y")
    pcb_y = rail_top + base_h + 0.0008
    b.box("pcb_green", (0, pcb_y, 0), (0.198, 0.0016, 0.084))
    b.decal(
        "relay_pcb",
        textures.lab_pcb("8 ch relay · 10 A", "#0d5a2b"),
        (0, pcb_y + 0.0009, 0),
        0.196,
        0.082,
        face="+y",
        metallic=0.15,
    )
    top = pcb_y + 0.0008
    for i in range(8):
        x = -0.0875 + i * 0.025
        b.beveled_box("usb_blue", (x, top + 0.0095, -0.006), (0.019, 0.019, 0.024), 0.0012)
        b.box("white_enclosure", (x, top + 0.0191, -0.006), (0.012, 0.0004, 0.010))
        b.sphere("led_red" if i % 3 else "led_green", (x, top + 0.0015, 0.016), 0.0016, lat_segs=6, lon_segs=10)
        for row, z in ((0, 0.033), (1, -0.033)):
            b.box("green_terminal", (x, top + 0.006, z), (0.0225, 0.012, 0.012))
            for px in (-0.006, 0.0, 0.006):
                b.cylinder(
                    "chrome", (x + px, top + 0.0125, z - (0.002 if row == 0 else -0.002)), 0.0018, 0.001, segments=10
                )
                b.box("cavity", (x + px, top + 0.006, z + (0.0061 if row == 0 else -0.0061)), (0.004, 0.004, 0.0004))
        b.box("chip_black", (x, top + 0.002, 0.022), (0.004, 0.004, 0.006))
    b.beveled_box("chip_black", (0.0, top + 0.0015, 0.021), (0.012, 0.003, 0.008), 0.0005)
    return b


def switched_bench_power_strip() -> Builder:
    """480 × 58 × 110 mm metered eight-outlet bench power strip with per-outlet switches and status LEDs."""
    b = Builder()
    w, h, d = 0.48, 0.058, 0.11
    cy, body_h = _instrument_case(b, w, h, d, foot=0.005, radius=0.01)
    outlet_w = w - 0.03
    for i in range(8):
        x = textures.legend_x(i, 8) * outlet_w
        top = h
        b.rounded_box("socket", (x, top + 0.0015, -0.008), (0.04, 0.003, 0.04), 0.006, axis="y")
        b.cylinder("cavity", (x, top + 0.0022, -0.008), 0.0155, 0.0012, segments=24)
        for px in (-0.0095, 0.0095):
            b.cylinder("bezel_dark", (x + px, top + 0.0025, -0.008), 0.0024, 0.001, segments=10)
        b.box("steel", (x, top + 0.0024, -0.023), (0.012, 0.0008, 0.004))
        b.rounded_box("bezel_dark", (x, top + 0.002, 0.028), (0.016, 0.004, 0.012), 0.002, axis="y")
        b.box("led_green" if i < 5 else "led_red", (x, top + 0.0045, 0.028), (0.008, 0.001, 0.003))
    fz = d / 2
    panel_h = body_h - 0.016
    b.decal(
        "strip_face",
        textures.lab_panel(
            "Switched outlets",
            "8 × 10 A · metered",
            tuple(str(i + 1) for i in range(8)),
            "#ffb14a",
            aspect=outlet_w / panel_h,
        ),
        (0, cy, fz + 0.0006),
        outlet_w,
        panel_h,
    )
    b.rounded_box("bezel_dark", (-w / 2 + 0.06, cy + 0.006, fz + 0.001), (0.05, 0.018, 0.003), 0.002, axis="z")
    b.decal(
        "strip_lcd",
        textures.lab_screen("Load", ("1 286 W", "5.6 A  230 V"), "#7ef2c4"),
        (-w / 2 + 0.06, cy + 0.006, fz + 0.0028),
        0.044,
        0.0148,
        emissive=0.5,
    )
    rz = -d / 2
    cord = [
        (w / 2 - 0.04, cy, rz),
        (w / 2 - 0.04, cy, rz - 0.02),
        (w / 2 - 0.06, 0.012, rz - 0.04),
        (0.12, 0.008, rz - 0.05),
        (-0.12, 0.008, rz - 0.05),
    ]
    b.tube("bezel_dark", cord, 0.0045, segments=12)
    b.frustum("bezel_dark", (w / 2 - 0.04, cy, rz - 0.006), 0.009, 0.006, 0.012, axis="z", segments=16)
    _vector_rj45(b, -0.1, cy, rz - 0.0008, face=-1, compact=True)
    return b


def usb_serial_console_hub() -> Builder:
    """210 × 34 × 100 mm eight-port RJ45 serial console hub with mounting flanges."""
    b = Builder()
    w, h, d = 0.21, 0.034, 0.10
    cy = h / 2
    b.rounded_box("satin_alloy", (0, cy, 0), (w - 0.04, h, d), 0.004, axis="z", corner_segs=8)
    for sx in (-1, 1):
        b.beveled_box("satin_alloy", (sx * (w / 2 - 0.01), 0.0012, 0), (0.02, 0.0024, d * 0.7), 0.0006)
        for sz in (-1, 1):
            b.rounded_box(
                "cavity", (sx * (w / 2 - 0.009), 0.0026, sz * 0.022), (0.006, 0.0004, 0.01), 0.0028, axis="y"
            )
    fz = d / 2
    panel_w = w - 0.05
    b.decal(
        "console_face",
        textures.lab_panel(
            "Console hub",
            "RS-232 · 8 ports",
            tuple(str(i + 1) for i in range(8)),
            "#8fb7ff",
            aspect=panel_w / (h - 0.006),
        ),
        (0, cy, fz + 0.0006),
        panel_w,
        h - 0.006,
    )
    for i in range(8):
        x = textures.legend_x(i, 8) * panel_w
        _vector_rj45(b, x, cy - 0.002, fz + 0.0008, face=1, compact=True)
        b.sphere("led_green" if i < 6 else "led_amber", (x, cy + 0.009, fz + 0.001), 0.0013, lat_segs=6, lon_segs=10)
    rz = -d / 2
    _usb_receptacle(b, -0.04, cy, rz - 0.0008, 0.012, 0.011, face=-1)
    _dc_jack(b, 0.0, cy, rz)
    b.cylinder("chrome", (0.04, cy, rz - 0.003), 0.004, 0.006, axis="z", segments=6)
    return b


def vehicle_battery_emulator() -> Builder:
    """340 × 155 × 420 mm 0–60 V / 120 A vehicle battery emulator with crank profiles and stud outputs."""
    b = Builder()
    w, h, d = 0.34, 0.155, 0.42
    cy, body_h = _instrument_case(b, w, h, d, finish="light_grey", foot=0.008)
    fz = d / 2
    b.box("bezel_dark", (0, cy, fz - 0.0025), (w - 0.06, body_h - 0.014, 0.001))
    b.rounded_box("bezel_dark", (-0.07, cy + 0.024, fz - 0.001), (0.15, 0.086, 0.004), 0.004, axis="z")
    screen = textures.lab_screen(
        "Battery emulation", ("13.80 V   42.1 A", "PROFILE CRANK 6 V", "OVP 18.0 V  OCP 120 A"), "#6ef2c0"
    )
    b.decal("bat_screen", screen, (-0.07, cy + 0.024, fz + 0.0012), 0.138, 0.0776, emissive=0.45, roughness=0.2)
    for row in range(2):
        for col in range(4):
            b.rounded_box(
                "satin_alloy",
                (-0.125 + col * 0.037, cy - 0.032 - row * 0.014, fz + 0.001),
                (0.028, 0.009, 0.004),
                0.002,
                axis="z",
            )
    _rotary_encoder(b, 0.045, cy + 0.03, fz - 0.001, radius=0.016, depth=0.012)
    b.rounded_box("led_green", (0.045, cy - 0.01, fz + 0.001), (0.03, 0.01, 0.004), 0.002, axis="z")
    labels = ("+ OUT", "− OUT", "S+", "S−")
    strip_w = 0.11
    b.decal(
        "bat_outputs",
        textures.lab_panel("Outputs", "60 V · 120 A", labels, "#ff6f61", aspect=strip_w / 0.03),
        (0.105, cy + 0.035, fz - 0.0015),
        strip_w,
        0.03,
    )
    for i, mat in enumerate(("red_terminal", "bezel_dark")):
        x = 0.105 + textures.legend_x(i, 4) * strip_w
        b.cylinder(mat, (x, cy - 0.015, fz + 0.004), 0.016, 0.012, axis="z", segments=24)
        b.cylinder("copper", (x, cy - 0.015, fz + 0.013), 0.005, 0.012, axis="z", segments=16)
        b.cylinder("chrome", (x, cy - 0.015, fz + 0.016), 0.009, 0.005, axis="z", segments=6)
    for i, mat in enumerate(("red_terminal", "bezel_dark")):
        _shrouded_banana_jack(b, 0.105 + textures.legend_x(i + 2, 4) * strip_w, cy - 0.015, fz - 0.002, mat)
    for sx in (-1, 1):
        _tubular_handle(b, sx * (w / 2 - 0.014), cy - 0.05, cy + 0.05, fz, radius=0.005, reach=0.026)
    _side_vents(b, w, cy, d, body_h * 0.6, count=12)
    rz = -d / 2
    _fan_grille(b, -0.08, cy, rz, 0.045, face=-1)
    _fan_grille(b, 0.04, cy, rz, 0.045, face=-1)
    _iec_inlet(b, 0.125, cy + 0.03, rz, face=-1)
    for i, mat in enumerate(("red_terminal", "bezel_dark")):
        b.box("copper", (0.11 + i * 0.03, cy - 0.03, rz - 0.012), (0.012, 0.03, 0.024))
        b.box(mat, (0.11 + i * 0.03, cy - 0.03, rz - 0.002), (0.022, 0.04, 0.004))
    _vector_rj45(b, -0.14, cy + 0.04, rz - 0.0008, face=-1, compact=True)
    return b


def wireless_test_router() -> Builder:
    """230 × 205 × 155 mm four-antenna Wi-Fi test access point for wireless DUT bring-up."""
    b = Builder()
    w, h0, d = 0.23, 0.034, 0.155
    foot = 0.004
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - 0.025), foot / 2, sz * (d / 2 - 0.025)), 0.008, foot, segments=14)
    body_h = h0 - foot
    cy = foot + body_h / 2
    b.rounded_box("light_grey", (0, cy, 0), (w, body_h, d), 0.012, axis="y", corner_segs=8)
    b.rounded_box("bezel_dark", (0, foot + 0.003, 0), (w - 0.006, 0.006, d - 0.006), 0.01, axis="y", corner_segs=8)
    b.decal(
        "router_top",
        textures.lab_panel(
            "Test access point", "Wi-Fi 6E · 4×4", (), "#4aa3ff", light=True, aspect=(w - 0.03) / (d - 0.03)
        ),
        (0, h0 + 0.0004, 0),
        w - 0.03,
        d - 0.03,
        face="+y",
        metallic=0.1,
    )
    for i in range(6):
        b.sphere(
            "led_white" if i else "led_green",
            (-0.05 + i * 0.02, cy + 0.004, d / 2 - 0.0005),
            0.0018,
            lat_segs=6,
            lon_segs=10,
        )
    rz = -d / 2
    for i, x in enumerate((-0.095, -0.032, 0.032, 0.095)):
        b.cylinder("bezel_dark", (x, cy + 0.004, rz - 0.006), 0.006, 0.014, axis="x", segments=16)
        tilt = (-0.12, -0.04, 0.04, 0.12)[i]
        b.rotated_box(
            "bezel_dark",
            (x + 0.09 * math.sin(tilt), cy + 0.004 + 0.09 * math.cos(tilt), rz - 0.008),
            (0.013, 0.17, 0.007),
            rz=-tilt,
        )
    for i in range(4):
        _vector_rj45(b, -0.06 + i * 0.022, cy - 0.002, rz - 0.0008, face=-1, compact=True)
    _vector_usb_c(b, 0.045, cy - 0.002, rz, face=-1)
    _dc_jack(b, 0.065, cy - 0.002, rz)
    return b


def din_remote_io_module() -> Builder:
    """112 × 108 × 100 mm fieldbus coupler with four I/O slices and end cap on a DIN rail."""
    b = Builder()
    rail_top = _din_rail(b, 0.16)
    slices = [
        ("coupler", 0.05, "light_grey"),
        ("di", 0.0124, "white_enclosure"),
        ("do", 0.0124, "white_enclosure"),
        ("ai", 0.0124, "white_enclosure"),
        ("ao", 0.0124, "white_enclosure"),
        ("end", 0.012, "light_grey"),
    ]
    total = sum(width for _, width, _ in slices)
    x = -total / 2
    height, depth = 0.1, 0.1
    top = rail_top + height
    for index, (kind, width, mat) in enumerate(slices):
        cx = x + width / 2
        b.beveled_box(mat, (cx, rail_top + height / 2, 0), (width - 0.0004, height, depth), 0.0012)
        if kind == "coupler":
            for z in (-0.025, 0.0):
                b.box("bezel_dark", (cx - 0.008, top + 0.0005, z), (0.018, 0.001, 0.02))
                _vector_rj45(b, cx - 0.008, top + 0.001, z, face=1, compact=True)
            for i in range(4):
                b.sphere(
                    ("led_green", "led_green", "led_red", "led_amber")[i],
                    (cx + 0.014, top + 0.0008, 0.024 - i * 0.008),
                    0.0016,
                    lat_segs=6,
                    lon_segs=10,
                )
            for z in (-0.042, -0.034):
                b.box("green_terminal", (cx, top + 0.003, z), (width - 0.006, 0.006, 0.006))
        elif kind != "end":
            b.box("bezel_dark", (cx, top + 0.0004, 0.03), (width - 0.003, 0.0008, 0.03))
            for i in range(4):
                b.sphere(
                    "led_green" if (index + i) % 3 else "led_amber",
                    (cx, top + 0.0009, 0.04 - i * 0.007),
                    0.0013,
                    lat_segs=6,
                    lon_segs=10,
                )
            for i in range(4):
                z = -0.04 + i * 0.012
                b.box(
                    "rubber" if kind in {"di", "do"} else "accent",
                    (cx, top + 0.0025, z),
                    (width - 0.004, 0.005, 0.009),
                )
                b.box("cavity", (cx, top + 0.0051, z - 0.002), (width - 0.007, 0.0004, 0.003))
                b.box("satin_alloy", (cx, top + 0.0051, z + 0.0025), (0.004, 0.0004, 0.002))
        x += width
    label_w = total - 0.004
    b.decal(
        "io_label",
        textures.lab_panel(
            "Remote I/O",
            "fieldbus node",
            ("BUS", "DI 8", "DO 8", "AI 4", "AO 2"),
            "#53d0ff",
            light=True,
            aspect=label_w / 0.022,
        ),
        (0, rail_top + height * 0.82, depth / 2 + 0.0006),
        label_w,
        0.022,
    )
    return b


def sbc_cluster_tray() -> Builder:
    """300 × 135 × 220 mm six-node single-board computer cluster: two stacks, switch, fan and acrylic lid."""
    b = Builder()
    w, d = 0.30, 0.22
    foot = 0.005
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - 0.02), foot / 2, sz * (d / 2 - 0.02)), 0.007, foot, segments=14)
    base_top = foot + 0.006
    b.beveled_box("aluminum_brushed", (0, foot + 0.003, 0), (w, 0.006, d), 0.0015)
    board_w, board_d = 0.085, 0.056
    levels = (0.022, 0.05, 0.078)
    for stack, sx in enumerate((-0.07, 0.07)):
        for level, y in enumerate(levels):
            py = base_top + y
            b.box("pcb_green", (sx, py, 0.03), (board_w, 0.0016, board_d))
            b.decal(
                "sbc_pcb",
                textures.lab_pcb("Compute node", "#0b5a2a"),
                (sx, py + 0.0009, 0.03),
                board_w - 0.002,
                board_d - 0.002,
                face="+y",
                metallic=0.15,
            )
            b.box("chip_black", (sx - 0.01, py + 0.0016, 0.03), (0.016, 0.0016, 0.016))
            for f in range(6):
                b.box("heatsink", (sx - 0.017 + f * 0.0028, py + 0.006, 0.03), (0.0012, 0.008, 0.018))
            b.box("chrome", (sx + board_w / 2 - 0.009, py + 0.008, 0.042), (0.016, 0.014, 0.016))
            b.box("chrome", (sx + board_w / 2 - 0.008, py + 0.008, 0.017), (0.018, 0.0135, 0.0155))
            for pin in range(20):
                b.box("header_pin", (sx - 0.034 + pin * 0.00254, py + 0.0045, 0.0045), (0.0008, 0.006, 0.0008))
                b.box("header_pin", (sx - 0.034 + pin * 0.00254, py + 0.0045, 0.002), (0.0008, 0.006, 0.0008))
            b.sphere(
                "led_green" if (stack + level) % 2 else "led_red",
                (sx + 0.03, py + 0.0016, 0.055),
                0.0012,
                lat_segs=6,
                lon_segs=10,
            )
            cable = [
                (sx + board_w / 2, py + 0.008, 0.017),
                (sx + board_w / 2 + 0.012, py + 0.008, 0.0),
                (sx * 0.5, base_top + 0.03, -0.05),
            ]
            b.tube("usb_blue" if stack else "yellow_terminal", cable, 0.0022, segments=8)
        for sz in (0.003, 0.057):
            for dx in (-1, 1):
                b.cylinder("gold", (sx + dx * (board_w / 2 - 0.0035), base_top + 0.05, sz), 0.0025, 0.1, segments=6)
    b.beveled_box("bezel_dark", (0, base_top + 0.02, -0.07), (0.16, 0.04, 0.05), 0.002)
    for i in range(6):
        _vector_rj45(b, -0.055 + i * 0.022, base_top + 0.02, -0.0448, face=1, compact=True)
    _fan_grille(b, 0.11, base_top + 0.035, -0.09, 0.03, face=1)
    b.beveled_box("bezel_dark", (0.11, base_top + 0.035, -0.095), (0.068, 0.068, 0.01), 0.002)
    lid_y = base_top + 0.112
    b.beveled_box("smoked_glass", (0, lid_y, 0.0), (w - 0.02, 0.004, d - 0.02), 0.001)
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("gold", (sx * (w / 2 - 0.02), base_top + 0.056, sz * (d / 2 - 0.02)), 0.003, 0.11, segments=6)
            b.cylinder("chrome", (sx * (w / 2 - 0.02), lid_y + 0.003, sz * (d / 2 - 0.02)), 0.004, 0.002, segments=8)
    return b


def thermocouple_data_logger() -> Builder:
    """250 × 90 × 190 mm ten-channel thermocouple logger with sloped display and miniature sockets."""
    b = Builder()
    w, h, d = 0.25, 0.09, 0.19
    cy, body_h = _instrument_case(b, w, h, d, finish="light_grey")
    fz = d / 2
    b.box("bezel_dark", (0, cy, fz - 0.0025), (w - 0.014, body_h - 0.012, 0.001))
    b.rounded_box("bezel_dark", (-0.045, cy + 0.016, fz - 0.001), (0.11, 0.04, 0.004), 0.003, axis="z")
    b.decal(
        "tc_screen",
        textures.lab_screen("Thermocouple K", ("CH03  86.4 °C", "MAX 112.8  LOG 1 s"), "#ff9b54"),
        (-0.045, cy + 0.016, fz + 0.0012),
        0.0656,
        0.0369,
        emissive=0.45,
        roughness=0.2,
    )
    for i in range(5):
        b.rounded_box(
            "satin_alloy",
            (0.035 + (i % 3) * 0.022, cy + 0.024 - (i // 3) * 0.016, fz + 0.001),
            (0.016, 0.009, 0.004),
            0.002,
            axis="z",
        )
    _rotary_encoder(b, 0.1, cy + 0.016, fz - 0.001, radius=0.011, depth=0.009)
    strip_w = w - 0.03
    b.decal(
        "tc_inputs",
        textures.lab_panel(
            "Type K inputs", "−200 … 1370 °C", tuple(str(i + 1) for i in range(10)), "#ffd23f", aspect=strip_w / 0.028
        ),
        (0, cy - 0.024, fz + 0.0008),
        strip_w,
        0.028,
    )
    for i in range(10):
        x = textures.legend_x(i, 10) * strip_w
        b.beveled_box("yellow_terminal", (x, cy - 0.028, fz + 0.004), (0.016, 0.011, 0.007), 0.001)
        for px in (-0.0035, 0.0035):
            b.box("cavity", (x + px, cy - 0.028, fz + 0.0076), (0.0016, 0.0055, 0.0006))
    _side_vents(b, w, cy, d, body_h * 0.45)
    _bail_handle(b, w, cy, 0.04, fz - 0.002)
    rz = -d / 2
    _usb_receptacle(b, -0.05, cy, rz - 0.0008, 0.012, 0.005, face=-1)
    _vector_rj45(b, -0.015, cy, rz - 0.0008, face=-1, compact=True)
    _dc_jack(b, 0.03, cy, rz)
    return b


def inspection_camera_arm() -> Builder:
    """220 × 470 × 240 mm bench inspection camera on a focus column with LED ring light."""
    b = Builder()
    base_h = 0.018
    b.rounded_box("bezel_dark", (0, base_h / 2, 0), (0.22, base_h, 0.24), 0.012, axis="y", corner_segs=8)
    b.rounded_box("esd_mat", (0, base_h + 0.0008, 0.02), (0.18, 0.0016, 0.16), 0.008, axis="y", corner_segs=8)
    b.decal(
        "camera_base",
        textures.lab_panel(
            "Inspection camera", "4K · 0.7–4.5×", ("FOCUS", "LIGHT", "USB"), "#4aa3ff", aspect=0.2 / 0.012
        ),
        (0, base_h / 2, 0.1206),
        0.2,
        0.012,
    )
    pole_z = -0.085
    pole_h = 0.44
    b.cylinder("aluminum_brushed", (0, base_h + pole_h / 2, pole_z), 0.012, pole_h, segments=24)
    b.cylinder("chrome", (0, base_h + pole_h + 0.004, pole_z), 0.013, 0.008, segments=24)
    arm_y = 0.36
    b.beveled_box("bezel_dark", (0, arm_y, pole_z), (0.04, 0.05, 0.04), 0.003)
    b.knurled_cylinder("bezel_dark", (0.028, arm_y, pole_z), 0.012, 0.016, axis="x", flutes=16)
    b.beveled_box("bezel_dark", (0, arm_y + 0.006, (pole_z + 0.06) / 2), (0.028, 0.022, 0.06 - pole_z), 0.003)
    b.beveled_box("satin_alloy", (0, arm_y - 0.03, 0.06), (0.036, 0.08, 0.03), 0.003)
    for i in range(10):
        b.box("steel", (0, arm_y - 0.065 + i * 0.007, 0.0445), (0.02, 0.002, 0.003))
    b.knurled_cylinder("bezel_dark", (-0.026, arm_y - 0.03, 0.06), 0.014, 0.016, axis="x", flutes=18)
    cam_y = 0.255
    b.cylinder("bezel_dark", (0, cam_y, 0.06), 0.022, 0.07, segments=28)
    b.frustum("bezel_dark", (0, cam_y - 0.045, 0.06), 0.017, 0.022, 0.02, segments=28)
    b.cylinder("glass", (0, cam_y - 0.0556, 0.06), 0.014, 0.0012, segments=24)
    b.rounded_collar(
        "bezel_dark", (0, cam_y - 0.052, 0.06), (0.08, 0.012, 0.08), 0.014, 0.04, axis="y", corner_segs=10
    )
    for i in range(24):
        a = i * math.tau / 24
        b.sphere(
            "led_white",
            (0.033 * math.cos(a), cam_y - 0.0585, 0.06 + 0.033 * math.sin(a)),
            0.0022,
            lat_segs=6,
            lon_segs=8,
        )
    cable = [
        (0, cam_y + 0.035, 0.06),
        (0, cam_y + 0.06, 0.04),
        (0.02, 0.33, -0.03),
        (0.02, 0.2, pole_z + 0.02),
        (0.04, 0.05, pole_z + 0.04),
        (0.08, base_h + 0.004, pole_z + 0.06),
    ]
    b.tube("bezel_dark", cable, 0.0028, segments=10)
    return b
