"""Precision test, EMC compliance, thermal and prototyping lab equipment."""

import math

from .. import textures
from .builder import Builder, Vec
from .instrument_parts import (
    _bnc_port,
    _chassis_screws,
    _fan_grille,
    _iec_inlet,
    _n_type_port,
    _rotary_encoder,
    _shrouded_banana_jack,
    _tubular_handle,
)
from .parts import _usb_receptacle, _vector_rj45
from .vector_interfaces import _vector_db9, _vector_usb_b

# --- Precision test, EMC compliance, thermal & prototyping lab equipment (10 real-world models) ------------


def lcr_impedance_meter() -> Builder:
    """370 × 150 × 380 mm Keysight E4980A / Hioki IM3536 style 4-terminal Kelvin precision LCR & impedance meter."""
    b = Builder()
    w, h, d = 0.370, 0.150, 0.380
    # 4 molded anti-slip rubber bench feet + front flip-out tilt bail feet standing cleanly on y = 0.
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.rounded_box(
                "rubber", (sx * (w / 2 - 0.036), 0.005, sz * (d / 2 - 0.042)), (0.034, 0.010, 0.038), 0.005, axis="y"
            )
        b.box("bezel_dark", (sx * (w / 2 - 0.036), 0.006, d / 2 - 0.072), (0.014, 0.008, 0.028))  # stowed tilt latch
    body_h = h - 0.010
    body_cy = 0.010 + body_h / 2
    b.rounded_box("light_grey", (0, body_cy, -0.004), (w, body_h, d - 0.008), 0.010, axis="z", corner_segs=7)
    # Protective charcoal front & rear elastomer bumper collars.
    for sz in (-1, 1):
        b.rounded_collar(
            "bezel_dark",
            (0, body_cy, sz * (d / 2 - 0.010)),
            (w + 0.008, body_h + 0.004, 0.018),
            0.005,
            0.012,
            axis="z",
            corner_segs=7,
        )
    # Recessed matte-dark front bezel + full front operator silkscreen fascia.
    b.rounded_box("bezel_dark", (0, body_cy, d / 2 - 0.001), (w - 0.012, body_h - 0.012, 0.010), 0.007, axis="z")
    fz = d / 2 + 0.0045
    b.decal(
        "lcr_fascia",
        textures.tex_lcr_front_fascia(),
        (0, body_cy, fz + 0.0004),
        w - 0.024,
        body_h - 0.018,
        face="+z",
        metallic=0.10,
        roughness=0.42,
    )
    # Crisp high-DPI Cp / D / |Z| color TFT display (top-left).
    b.box("cavity", (-0.056, body_cy + 0.012, fz + 0.0012), (0.208, 0.082, 0.003))
    b.decal(
        "lcr_screen",
        textures.tex_lcr_meter_screen(),
        (-0.056, body_cy + 0.012, fz + 0.0032),
        0.200,
        0.076,
        face="+z",
        metallic=0.05,
        roughness=0.20,
        emissive=0.52,
    )
    # Silkscreened 4-terminal Kelvin UNKNOWN bulkhead strip + 4 color-coded BNC jacks + Guard terminal.
    b.decal(
        "lcr_panel",
        textures.tex_lcr_meter_panel(),
        (-0.056, 0.030, fz + 0.0016),
        0.198,
        0.030,
        face="+z",
        metallic=0.14,
        roughness=0.40,
    )
    kelvin_specs = (
        (-0.130, "red_terminal"),
        (-0.092, "yellow_terminal"),
        (-0.054, "led_cyan"),
        (-0.016, "green_terminal"),
    )
    for kx, ring in kelvin_specs:
        _bnc_port(b, kx, 0.030, fz + 0.0018, face=1, ring_mat=ring)
    _shrouded_banana_jack(b, 0.022, 0.030, fz + 0.0018, "bezel_dark", face=1)  # GUARD jack
    # Right operator deck: 5 illuminated softkeys, 3x4 keypad, knurled rotary knob & front USB-A port.
    for i in range(5):
        b.beveled_box(
            "aluminum_brushed", (0.058, 0.064 + i * 0.0135, fz + 0.0024), (0.011, 0.0072, 0.004), bevel=0.001
        )
    for r in range(4):
        for c in range(3):
            b.beveled_box(
                "socket", (0.088 + c * 0.0155, 0.068 + r * 0.0135, fz + 0.0024), (0.010, 0.0085, 0.004), bevel=0.001
            )
    _rotary_encoder(b, 0.152, 0.090, fz + 0.0012, radius=0.0145, depth=0.014)
    _usb_receptacle(b, 0.118, 0.030, fz + 0.0012, 0.015, 0.0065)
    b.cylinder("aluminum_brushed", (-0.162, 0.034, fz + 0.0020), 0.0072, 0.003, axis="z", segments=16)
    b.cylinder("led_green", (-0.162, 0.034, fz + 0.0038), 0.0046, 0.002, axis="z", segments=14)
    # Smooth curved tubular brushed-stainless side carrying handles & side cooling louvers.
    for side in (-1, 1):
        _tubular_handle(b, side * (w / 2 - 0.010), 0.036, h - 0.026, d / 2 + 0.004, radius=0.0052, reach=0.026)
        for i in range(5):
            b.box("cavity", (side * (w / 2 + 0.0006), 0.044 + i * 0.018, -0.01), (0.002, 0.006, 0.17))
    # Rear panel (-Z): compliance & calibration plate, cooling fan grille, IEC C14 inlet, GPIB, LAN & USB-B.
    rz = -d / 2
    b.decal(
        "lcr_rear_plate",
        textures.tex_rear_compliance_plate(
            "LCR-2M", "20 Hz – 2 MHz", "100-240V~ 50/60Hz 150VA", "GPIB · 1GbE LAN · USB-B"
        ),
        (0.036, 0.116, rz - 0.0010),
        0.132,
        0.046,
        face="-z",
        metallic=0.14,
        roughness=0.40,
    )
    _fan_grille(b, -0.098, body_cy, rz, 0.044, face=-1)
    _iec_inlet(b, 0.122, 0.046, rz, face=-1)
    b.rounded_box("aluminum_brushed", (0.024, 0.076, rz - 0.005), (0.056, 0.016, 0.010), 0.003, axis="z")  # GPIB
    b.box("cavity", (0.024, 0.076, rz - 0.0095), (0.042, 0.009, 0.002))
    _vector_rj45(b, 0.008, 0.044, rz, face=-1)
    _vector_usb_b(b, 0.044, 0.044, rz, face=-1)
    _chassis_screws(
        b,
        [(-0.166, 0.024, rz), (0.166, 0.024, rz), (-0.166, h - 0.020, rz), (0.166, h - 0.020, rz)],
        face="-z",
    )
    return b


def power_quality_analyzer() -> Builder:
    """426 × 177 × 440 mm Yokogawa WT1800E / WT5000 style 4U 4-element precision power analyzer."""
    b = Builder()
    w, h, d = 0.426, 0.177, 0.440
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.rounded_box(
                "rubber", (sx * (w / 2 - 0.040), 0.006, sz * (d / 2 - 0.048)), (0.036, 0.012, 0.040), 0.005, axis="y"
            )
    body_h = h - 0.012
    body_cy = 0.012 + body_h / 2
    b.rounded_box("white_enclosure", (0, body_cy, -0.004), (w, body_h, d - 0.008), 0.010, axis="z", corner_segs=7)
    b.rounded_box("bezel_dark", (0, body_cy, d / 2 - 0.001), (w - 0.014, body_h - 0.014, 0.012), 0.008, axis="z")
    fz = d / 2 + 0.0055
    # Full front silkscreen fascia framing TFT, Element 1..4 keys & analysis deck.
    b.decal(
        "power_analyzer_fascia",
        textures.tex_power_analyzer_front_fascia(),
        (0, body_cy, fz + 0.0004),
        w - 0.026,
        body_h - 0.020,
        face="+z",
        metallic=0.10,
        roughness=0.42,
    )
    # Wide high-DPI landscape TFT showing 3-phase harmonics, waveforms & efficiency telemetry.
    b.box("cavity", (-0.062, body_cy + 0.006, fz + 0.0012), (0.252, 0.118, 0.003))
    b.decal(
        "power_analyzer_screen",
        textures.tex_power_analyzer_screen(),
        (-0.062, body_cy + 0.006, fz + 0.0032),
        0.244,
        0.112,
        face="+z",
        metallic=0.05,
        roughness=0.20,
        emissive=0.52,
    )
    # 4 illuminated Element 1..4 selector buttons with cyan/amber LEDs below screen.
    for i in range(4):
        ex = -0.154 + i * 0.056
        b.beveled_box("panel", (ex, 0.024, fz + 0.0024), (0.040, 0.011, 0.004), bevel=0.001)
        b.box("led_cyan" if i < 3 else "led_amber", (ex - 0.012, 0.024, fz + 0.0048), (0.007, 0.004, 0.0015))
    # Right control deck: fluted rotary encoder, 4x3 analysis keypad, start/hold keys & USB port.
    _rotary_encoder(b, 0.114, 0.122, fz + 0.0012, radius=0.019, depth=0.016)
    for r in range(3):
        for c in range(4):
            b.beveled_box(
                "socket", (0.088 + c * 0.020, 0.048 + r * 0.0165, fz + 0.0024), (0.013, 0.0095, 0.004), bevel=0.001
            )
    b.beveled_box("led_green", (0.168, 0.126, fz + 0.0032), (0.018, 0.013, 0.005), bevel=0.001)  # INTEGRATE START
    b.beveled_box("led_amber", (0.168, 0.104, fz + 0.0032), (0.018, 0.013, 0.005), bevel=0.001)  # HOLD
    _usb_receptacle(b, 0.148, 0.026, fz + 0.0012, 0.016, 0.007)
    b.cylinder("aluminum_brushed", (-0.194, 0.036, fz + 0.0020), 0.007, 0.003, axis="z", segments=14)
    b.cylinder("led_green", (-0.194, 0.036, fz + 0.0038), 0.0045, 0.002, axis="z", segments=12)
    # Curved tubular brushed-stainless front carrying handles & side ventilation slots.
    for side in (-1, 1):
        _tubular_handle(b, side * (w / 2 - 0.011), 0.040, h - 0.030, d / 2 + 0.004, radius=0.0056, reach=0.030)
        for i in range(6):
            b.box("cavity", (side * (w / 2 + 0.0006), 0.042 + i * 0.020, -0.02), (0.002, 0.007, 0.22))
    # Rear (-Z): full 4-element silkscreen bulkhead + 4 modular plug-in Power Input Elements + polycarbonate safety guard.
    rz = -d / 2
    b.decal(
        "power_analyzer_rear",
        textures.tex_power_analyzer_rear_plate(),
        (0, body_cy, rz - 0.0010),
        w - 0.018,
        body_h - 0.014,
        face="-z",
        metallic=0.14,
        roughness=0.40,
    )
    for el in range(4):
        mx = -0.142 + el * 0.070
        b.beveled_box(
            "aluminum_brushed", (mx, body_cy - 0.004, rz - 0.0035), (0.060, body_h - 0.040, 0.005), bevel=0.0012
        )
        _shrouded_banana_jack(b, mx - 0.014, 0.124, rz - 0.0058, "red_terminal", face=-1)
        _shrouded_banana_jack(b, mx + 0.014, 0.124, rz - 0.0058, "bezel_dark", face=-1)
        # Heavy 30A high-current binding clamp posts with knurled insulated caps.
        for cx, cmat in ((mx - 0.014, "red_safety"), (mx + 0.014, "bezel_dark")):
            b.knurled_cylinder(cmat, (cx, 0.064, rz - 0.014), 0.010, 0.018, axis="z", flutes=14, depth=0.0008)
            b.cylinder("chrome", (cx, 0.064, rz - 0.023), 0.0055, 0.004, axis="z", segments=12)
        b.box("led_green", (mx, 0.146, rz - 0.0065), (0.008, 0.004, 0.002))
    # Translucent smoked polycarbonate hinged safety cover shielding the 4 rear 30A high-current terminal rows.
    b.box("smoked_glass", (-0.037, 0.064, rz - 0.028), (0.278, 0.046, 0.004))
    # Rear right utility bay: cooling fan grille, IEC inlet & Ethernet LAN.
    _fan_grille(b, 0.154, 0.122, rz - 0.0015, 0.034, face=-1)
    _iec_inlet(b, 0.154, 0.044, rz - 0.0015, face=-1)
    _vector_rj45(b, 0.154, 0.074, rz - 0.0015, face=-1)
    _chassis_screws(
        b,
        [
            (-0.198, 0.024, rz - 0.001),
            (0.198, 0.024, rz - 0.001),
            (-0.198, h - 0.018, rz - 0.001),
            (0.198, h - 0.018, rz - 0.001),
        ],
        face="-z",
    )
    return b


def data_acquisition_mainframe() -> Builder:
    """262 × 112 × 368 mm Keysight DAQ970A style 3-slot modular data acquisition & switch unit."""
    b = Builder()
    w, h, d = 0.262, 0.112, 0.368
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.rounded_box(
                "rubber", (sx * (w / 2 - 0.030), 0.0045, sz * (d / 2 - 0.038)), (0.030, 0.009, 0.036), 0.004, axis="y"
            )
    body_h = h - 0.009
    body_cy = 0.009 + body_h / 2
    # Two-tone half-rack 2U chassis with molded elastomer protective collars.
    b.rounded_box("light_grey", (0, body_cy, -0.002), (w, body_h, d - 0.008), 0.009, axis="z", corner_segs=6)
    for sz in (-1, 1):
        b.rounded_collar(
            "bezel_dark",
            (0, body_cy, sz * (d / 2 - 0.010)),
            (w + 0.008, body_h + 0.004, 0.018),
            0.0048,
            0.011,
            axis="z",
            corner_segs=6,
        )
    b.rounded_box("bezel_dark", (0, body_cy, d / 2 - 0.001), (w - 0.012, body_h - 0.012, 0.010), 0.006, axis="z")
    fz = d / 2 + 0.0045
    # Full front silkscreen fascia framing TFT, softkeys, knob & USB stick.
    b.decal(
        "daq_fascia",
        textures.tex_daq_front_fascia(),
        (0, body_cy, fz + 0.0004),
        w - 0.020,
        body_h - 0.016,
        face="+z",
        metallic=0.10,
        roughness=0.42,
    )
    # Crisp color scan-table & trend TFT display.
    b.box("cavity", (-0.028, body_cy + 0.004, fz + 0.0012), (0.168, 0.062, 0.003))
    b.decal(
        "daq_screen",
        textures.tex_daq_mainframe_screen(),
        (-0.028, body_cy + 0.004, fz + 0.0032),
        0.162,
        0.057,
        face="+z",
        metallic=0.05,
        roughness=0.20,
        emissive=0.52,
    )
    # Bottom softkey row + knurled rotary encoder + SCAN/MONITOR keys + plugged-in USB logging stick!
    for i in range(6):
        b.beveled_box(
            "aluminum_brushed", (-0.096 + i * 0.027, 0.021, fz + 0.0024), (0.017, 0.0065, 0.004), bevel=0.001
        )
    _rotary_encoder(b, 0.092, 0.072, fz + 0.0012, radius=0.014, depth=0.013)
    b.beveled_box("led_green", (0.076, 0.044, fz + 0.0028), (0.015, 0.009, 0.004), bevel=0.001)  # SCAN
    b.beveled_box("led_cyan", (0.104, 0.044, fz + 0.0028), (0.015, 0.009, 0.004), bevel=0.001)  # MONITOR
    _usb_receptacle(b, 0.090, 0.024, fz + 0.0012, 0.015, 0.0065)
    # Compact brushed-metal USB data-logging flash drive plugged into front port with glowing activity LED.
    b.rounded_box("aluminum_brushed", (0.090, 0.024, fz + 0.016), (0.013, 0.0055, 0.022), 0.0018, axis="z")
    b.box("led_cyan", (0.090, 0.0272, fz + 0.023), (0.004, 0.0012, 0.003))
    b.cylinder("led_green", (-0.116, 0.026, fz + 0.0024), 0.0042, 0.003, axis="z", segments=12)
    # Rear (-Z): full slot silkscreen plate + 3 stacked plug-in Multiplexer / Matrix Card Bays (flush with rear face rz + 0.002).
    rz = -d / 2
    b.decal(
        "daq_rear_slots",
        textures.tex_daq_rear_slots(),
        (0, body_cy, rz + 0.0010),
        w - 0.016,
        body_h - 0.014,
        face="-z",
        metallic=0.14,
        roughness=0.40,
    )
    for slot in range(3):
        sy = 0.027 + slot * 0.027
        b.beveled_box("aluminum_brushed", (-0.032, sy, rz - 0.0015), (0.154, 0.021, 0.005), bevel=0.001)
        for tx in (-0.102, 0.038):
            b.knurled_cylinder("chrome", (tx, sy, rz - 0.006), 0.0042, 0.008, axis="z", flutes=10, depth=0.0005)
        if slot < 2:
            for bx in (-0.068, -0.004):
                b.beveled_box("phoenix_green", (bx, sy, rz - 0.008), (0.052, 0.014, 0.012), bevel=0.001)
                for p in range(6):
                    b.cylinder(
                        "chrome", (bx - 0.020 + p * 0.008, sy, rz - 0.0142), 0.0016, 0.0014, axis="z", segments=8
                    )
        else:
            b.rounded_box("chrome", (-0.036, sy, rz - 0.007), (0.066, 0.013, 0.009), 0.0025, axis="z")
            b.box("cavity", (-0.036, sy, rz - 0.0112), (0.054, 0.008, 0.0016))
        b.box("led_green", (0.028, sy, rz - 0.0045), (0.004, 0.004, 0.002))
    _fan_grille(b, 0.090, 0.082, rz + 0.0008, 0.021, face=-1)
    _iec_inlet(b, 0.090, 0.032, rz + 0.0008, face=-1)
    _vector_rj45(b, 0.090, 0.056, rz + 0.0008, face=-1, compact=True)
    return b


def esd_simulator_gun() -> Builder:
    """250 × 218 × 260 mm IEC 61000-4-2 ESD immunity simulator base station, coiled HV umbilical & discharge gun."""
    b = Builder()
    w, base_h, d = 0.246, 0.094, 0.232
    # 4 rubber feet resting strictly on y = 0.
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - 0.024), 0.004, sz * (d / 2 - 0.024)), 0.011, 0.008, segments=14)
    # Base station: charcoal enclosure + iconic high-visibility yellow EMC safety side bumpers + grip ribs.
    body_h = base_h - 0.008
    body_cy = 0.008 + body_h / 2
    b.rounded_box("bezel_dark", (0, body_cy, 0), (w, body_h, d), 0.012, axis="z", corner_segs=7)
    for sx in (-1, 1):
        b.rounded_box(
            "yellow_safety",
            (sx * (w / 2 - 0.004), body_cy, 0),
            (0.016, body_h + 0.004, d - 0.012),
            0.006,
            axis="x",
            corner_segs=6,
        )
        for rz_rib in (-0.068, 0.0, 0.068):
            b.box("bezel_dark", (sx * (w / 2 + 0.0042), body_cy, rz_rib), (0.0025, body_h - 0.020, 0.010))
    # Slanted front control fascia with high-DPI IEC 61000-4-2 HV readout.
    b.rotated_box("panel", (0, body_cy + 0.006, d / 2 + 0.001), (w - 0.028, body_h - 0.018, 0.010), rx=-0.14)
    b.decal(
        "esd_base_front",
        textures.tex_esd_simulator_front(),
        (0, body_cy + 0.006, d / 2 + 0.0072),
        w - 0.036,
        body_h - 0.024,
        face="+z",
        rx=-0.14,
        metallic=0.06,
        roughness=0.30,
        emissive=0.44,
    )
    # Front ground-return terminal & high-voltage umbilical connector turret on base shoulder.
    _shrouded_banana_jack(b, -0.094, 0.017, d / 2 + 0.004, "green_terminal", face=1)
    # Top cradle dock saddle supporting the ergonomic HV ESD discharge pistol.
    deck_y = base_h
    b.beveled_box("panel", (-0.018, deck_y + 0.008, -0.012), (0.096, 0.016, 0.160), bevel=0.003)
    for cx in (-0.044, 0.008):
        b.beveled_box("bezel_dark", (cx, deck_y + 0.026, -0.046), (0.014, 0.028, 0.042), bevel=0.002)
        b.beveled_box("bezel_dark", (cx, deck_y + 0.036, 0.042), (0.014, 0.042, 0.030), bevel=0.002)
    # Ergonomic HV ESD discharge pistol seated in cradle, pointing forward (+Z) and slightly upward.
    gx = -0.018
    # Contoured rubberized pistol grip + strain-relief boot + trigger guard + red HV discharge trigger.
    b.rotated_box("rubber", (gx, deck_y + 0.048, -0.034), (0.030, 0.084, 0.036), rx=-0.30)
    b.rotated_frustum("bezel_dark", (gx, deck_y + 0.010, -0.046), 0.011, 0.007, 0.018, rx=-0.30, segments=14)
    b.rotated_box("bezel_dark", (gx, deck_y + 0.064, -0.002), (0.012, 0.034, 0.032), rx=-0.12)
    b.rotated_box("red_safety", (gx, deck_y + 0.070, -0.006), (0.010, 0.022, 0.012), rx=0.20)
    # Upper HV generator barrel housing (yellow safety + dark rubberized top rib + chrome RC cartridge lock ring).
    b.rotated_box("yellow_safety", (gx, deck_y + 0.096, -0.006), (0.046, 0.052, 0.146), rx=-0.10)
    b.rotated_box("bezel_dark", (gx, deck_y + 0.120, -0.008), (0.036, 0.012, 0.132), rx=-0.10)
    b.rotated_cylinder(
        "aluminum_brushed", (gx, deck_y + 0.101, 0.064), 0.022, 0.010, rx=math.pi / 2 - 0.10, segments=22
    )
    # Rear trigger-counter LCD decal facing -Z on the gun's back plate.
    b.decal(
        "esd_gun_rear",
        textures.tex_esd_gun_rear(),
        (gx, deck_y + 0.090, -0.081),
        0.040,
        0.026,
        face="-z",
        rx=-0.10,
        metallic=0.05,
        roughness=0.24,
        emissive=0.46,
    )
    # Forward tapered high-voltage nose cone + precision stainless conical contact-discharge tip.
    b.rotated_frustum(
        "bezel_dark", (gx, deck_y + 0.105, 0.080), 0.020, 0.011, 0.034, rx=math.pi / 2 - 0.10, segments=24
    )
    b.rotated_frustum("chrome", (gx, deck_y + 0.109, 0.108), 0.0085, 0.0012, 0.028, rx=math.pi / 2 - 0.10, segments=20)
    # Swept coiled HV umbilical cable curving smoothly from base HV turret into the bottom of the pistol grip!
    b.cylinder("chrome", (-0.088, deck_y + 0.009, 0.044), 0.011, 0.018, segments=16)
    b.cylinder("bezel_dark", (-0.088, deck_y + 0.022, 0.044), 0.008, 0.012, segments=14)
    umbilical: list[Vec] = []
    for k in range(36):
        t = k / 35.0
        # Smooth S-arc from base turret (-0.088, deck_y+0.026, 0.044) around rear-left into grip boot (-0.018, deck_y+0.012, -0.048).
        bx = -0.088 * (1 - t) + gx * t - 0.018 * math.sin(math.pi * t)
        by = deck_y + 0.026 * (1 - t) + 0.014 * t + 0.026 * math.sin(math.pi * t)
        bz = 0.044 * (1 - t) - 0.048 * t
        coil_env = math.sin(math.pi * t)
        ang = t * 5.0 * 2.0 * math.pi
        umbilical.append((bx + 0.007 * coil_env * math.cos(ang), by + 0.007 * coil_env * math.sin(ang), bz))
    b.tube("rubber", umbilical, 0.0038, segments=8)
    # Spare 8 mm spherical air-discharge electrode tip docked in brass holder on right top deck.
    b.cylinder("bezel_dark", (0.076, deck_y + 0.008, 0.040), 0.018, 0.016, segments=20)
    b.cylinder("gold", (0.076, deck_y + 0.022, 0.040), 0.007, 0.016, segments=16)
    b.sphere("chrome", (0.076, deck_y + 0.036, 0.040), 0.0085, lat_segs=10, lon_segs=18)
    # Spare RC network plug-in module docked next to air tip (330 pF / 2 kOhm automotive ISO 10605 module).
    b.beveled_box("yellow_safety", (0.076, deck_y + 0.016, -0.034), (0.044, 0.032, 0.054), bevel=0.003)
    b.box("bezel_dark", (0.076, deck_y + 0.033, -0.034), (0.034, 0.003, 0.040))
    # Rear power bay & compliance rating plate.
    rz = -d / 2
    b.decal(
        "esd_rear_plate",
        textures.tex_rear_compliance_plate(
            "ESD-30KV PRO", "IEC 61000-4-2 / ISO 10605", "100-240V~ 50/60Hz 60VA", "INTERLOCK · GND · AC"
        ),
        (0.0, 0.074, rz - 0.0008),
        0.132,
        0.030,
        face="-z",
        metallic=0.14,
        roughness=0.40,
    )
    _iec_inlet(b, -0.068, 0.036, rz, face=-1)
    _fan_grille(b, 0.068, 0.038, rz, 0.022, face=-1)
    return b


def hipot_safety_tester() -> Builder:
    """428 × 140 × 410 mm Chroma 19032 / Hioki ST5520 style 3U AC/DC Hipot & insulation resistance analyzer."""
    b = Builder()
    w, h, d = 0.428, 0.140, 0.410
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.rounded_box(
                "rubber", (sx * (w / 2 - 0.038), 0.005, sz * (d / 2 - 0.044)), (0.034, 0.010, 0.038), 0.005, axis="y"
            )
    body_h = h - 0.010
    body_cy = 0.010 + body_h / 2
    b.rounded_box("light_grey", (0, body_cy, -0.004), (w, body_h, d - 0.008), 0.009, axis="z", corner_segs=6)
    b.rounded_box("bezel_dark", (0, body_cy, d / 2 - 0.001), (w - 0.012, body_h - 0.010, 0.012), 0.007, axis="z")
    fz = d / 2 + 0.0055
    # Glowing crimson HV WARNING status strobe beacon bar integrated along the top front bezel.
    b.beveled_box("bezel_dark", (0, h - 0.012, fz + 0.002), (0.180, 0.013, 0.006), bevel=0.0015)
    b.rounded_box("led_red", (0, h - 0.012, fz + 0.005), (0.164, 0.008, 0.006), 0.003, axis="x")
    # Full front silkscreen + live ACW/IR compliance LCD decal.
    b.decal(
        "hipot_front",
        textures.tex_hipot_front(),
        (0, body_cy - 0.003, fz + 0.0012),
        w - 0.022,
        body_h - 0.022,
        face="+z",
        metallic=0.08,
        roughness=0.30,
        emissive=0.42,
    )
    # Center recessed yellow/black High-Voltage Output bay with deeply shrouded knurled 5 kV terminals.
    b.beveled_box("yellow_safety", (0.028, 0.056, fz + 0.002), (0.126, 0.056, 0.004), bevel=0.0015)
    b.box("bezel_dark", (0.028, 0.056, fz + 0.0042), (0.116, 0.046, 0.002))
    for tx, tmat in ((-0.012, "red_safety"), (0.028, "bezel_dark"), (0.068, "green_terminal")):
        b.knurled_cylinder(tmat, (tx, 0.056, fz + 0.011), 0.0125, 0.014, axis="z", flutes=16, depth=0.0007)
        b.cylinder("white_enclosure", (tx, 0.056, fz + 0.0185), 0.0085, 0.002, axis="z", segments=16)
        b.cylinder("cavity", (tx, 0.056, fz + 0.0196), 0.0058, 0.0015, axis="z", segments=14)
        b.cylinder("chrome", (tx, 0.056, fz + 0.0165), 0.0026, 0.006, axis="z", segments=10)
    # Right safety control zone: tactile green TEST push-button, domed red mushroom STOP button, interlock key + lanyard!
    b.cylinder("aluminum_brushed", (0.130, 0.054, fz + 0.004), 0.0155, 0.006, axis="z", segments=20)
    b.cylinder("led_green", (0.130, 0.054, fz + 0.010), 0.0125, 0.009, axis="z", segments=20)
    b.cylinder("yellow_safety", (0.174, 0.054, fz + 0.004), 0.0175, 0.006, axis="z", segments=20)
    b.cylinder("red_safety", (0.174, 0.054, fz + 0.012), 0.0110, 0.012, axis="z", segments=18)
    b.sphere("red_safety", (0.174, 0.054, fz + 0.018), 0.0155, lat_segs=10, lon_segs=18)  # mushroom E-stop cap
    # Interlock key switch with inserted key & red safety lanyard loop.
    b.cylinder("chrome", (0.152, 0.092, fz + 0.006), 0.0095, 0.010, axis="z", segments=16)
    b.beveled_box("bezel_dark", (0.152, 0.092, fz + 0.015), (0.004, 0.014, 0.012), bevel=0.001)
    lanyard = [
        (0.152, 0.090, fz + 0.020),
        (0.156, 0.082, fz + 0.025),
        (0.152, 0.072, fz + 0.023),
        (0.148, 0.082, fz + 0.024),
        (0.152, 0.090, fz + 0.020),
    ]
    b.tube("red_safety", lanyard, 0.0018, segments=8, capped=False)
    # Smooth curved tubular brushed-stainless front carrying handles.
    for side in (-1, 1):
        _tubular_handle(b, side * (w / 2 - 0.010), 0.032, h - 0.022, d / 2 + 0.004, radius=0.0052, reach=0.026)
    # Rear (-Z): compliance nameplate, fan grille, safety interlock DB9, IEC mains inlet, LAN & brass chassis earth stud.
    rz = -d / 2
    b.decal(
        "hipot_rear_plate",
        textures.tex_rear_compliance_plate(
            "HIPOT-5000", "5 kV ACW / 6 kV DCW / IR", "100-240V~ 50/60Hz 500VA", "INTERLOCK DB9 · LAN · EARTH"
        ),
        (0.028, 0.112, rz - 0.0010),
        0.144,
        0.044,
        face="-z",
        metallic=0.14,
        roughness=0.40,
    )
    _fan_grille(b, -0.124, body_cy, rz, 0.044, face=-1)
    _vector_db9(b, 0.004, 0.052, rz, face=-1)
    _vector_rj45(b, 0.066, 0.052, rz, face=-1)
    _iec_inlet(b, 0.144, 0.048, rz, face=-1)
    b.cylinder("gold", (0.144, 0.098, rz - 0.008), 0.0065, 0.014, axis="z", segments=14)
    _chassis_screws(
        b,
        [(-0.198, 0.024, rz), (0.198, 0.024, rz), (-0.198, h - 0.018, rz), (0.198, h - 0.018, rz)],
        face="-z",
    )
    return b


def rf_signal_generator() -> Builder:
    """344 × 158 × 390 mm Rohde & Schwarz SMBV100B / Keysight MXG style RF & microwave vector signal generator."""
    b = Builder()
    w, h, d = 0.344, 0.158, 0.390
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.rounded_box(
                "rubber", (sx * (w / 2 - 0.034), 0.0055, sz * (d / 2 - 0.042)), (0.032, 0.011, 0.036), 0.005, axis="y"
            )
    body_h = h - 0.011
    body_cy = 0.011 + body_h / 2
    b.rounded_box("light_grey", (0, body_cy, -0.004), (w, body_h, d - 0.008), 0.011, axis="z", corner_segs=7)
    b.rounded_box("bezel_dark", (0, body_cy, d / 2 - 0.001), (w - 0.012, body_h - 0.012, 0.012), 0.008, axis="z")
    fz = d / 2 + 0.0055
    # Full front silkscreen fascia framing touchscreen, I/Q outputs, RF OUT & precision keypad.
    b.decal(
        "rf_siggen_fascia",
        textures.tex_rf_siggen_front_fascia(),
        (0, body_cy, fz + 0.0004),
        w - 0.022,
        body_h - 0.018,
        face="+z",
        metallic=0.10,
        roughness=0.42,
    )
    # Wide high-DPI RF frequency + level + QAM constellation touchscreen.
    b.box("cavity", (-0.054, body_cy + 0.010, fz + 0.0012), (0.204, 0.106, 0.003))
    b.decal(
        "rf_siggen_screen",
        textures.tex_rf_siggen_screen(),
        (-0.054, body_cy + 0.010, fz + 0.0032),
        0.196,
        0.100,
        face="+z",
        metallic=0.05,
        roughness=0.20,
        emissive=0.52,
    )
    # Precision RF OUTPUT 50-ohm N-type jack (lower-right) + paired I/Q baseband BNC ports (lower-left).
    _n_type_port(b, 0.128, 0.036, fz + 0.0016, face=1)
    _bnc_port(b, -0.118, 0.025, fz + 0.0016, face=1, ring_mat="led_cyan")
    _bnc_port(b, -0.080, 0.025, fz + 0.0016, face=1, ring_mat="yellow_terminal")
    _usb_receptacle(b, -0.032, 0.025, fz + 0.0016, 0.015, 0.0065)
    # Right precision RF control deck: heavy machined knurled rotary dial, backlit RF ON / MOD ON keys & 3x4 keypad.
    _rotary_encoder(
        b, 0.086, 0.114, fz + 0.0014, radius=0.020, depth=0.016, accent_mat="stainless_brushed", halo_mat="led_cyan"
    )
    b.beveled_box("led_green", (0.072, 0.036, fz + 0.0032), (0.020, 0.012, 0.005), bevel=0.001)  # RF ON
    b.beveled_box("led_cyan", (0.098, 0.036, fz + 0.0032), (0.020, 0.012, 0.005), bevel=0.001)  # MOD ON
    for r in range(4):
        for c in range(3):
            b.beveled_box(
                "socket", (0.116 + c * 0.0145, 0.068 + r * 0.016, fz + 0.0024), (0.0095, 0.009, 0.004), bevel=0.001
            )
    b.cylinder("aluminum_brushed", (-0.152, 0.028, fz + 0.0020), 0.0065, 0.003, axis="z", segments=14)
    b.cylinder("led_green", (-0.152, 0.028, fz + 0.0038), 0.0042, 0.002, axis="z", segments=12)
    # Curved tubular brushed-stainless corner handles & side ventilation vents.
    for side in (-1, 1):
        _tubular_handle(b, side * (w / 2 - 0.010), 0.038, h - 0.028, d / 2 + 0.004, radius=0.0052, reach=0.026)
        for i in range(5):
            b.box("cavity", (side * (w / 2 + 0.0006), 0.046 + i * 0.018, -0.02), (0.002, 0.006, 0.18))
    # Rear (-Z): compliance rating plate, 10 MHz REF IN/OUT BNCs, LAN, USB-B, fan grille & IEC inlet.
    rz = -d / 2
    b.decal(
        "rf_siggen_rear_plate",
        textures.tex_rear_compliance_plate(
            "VSG-6G", "8 kHz – 6 GHz VSG", "100-240V~ 50/60Hz 180VA", "10MHz REF · 1GbE LAN · USB-B"
        ),
        (0.052, 0.128, rz - 0.0010),
        0.150,
        0.042,
        face="-z",
        metallic=0.14,
        roughness=0.40,
    )
    _fan_grille(b, -0.092, body_cy, rz, 0.044, face=-1)
    _bnc_port(b, -0.010, 0.088, rz, face=-1)
    _bnc_port(b, 0.026, 0.088, rz, face=-1)
    _vector_rj45(b, -0.010, 0.044, rz, face=-1)
    _vector_usb_b(b, 0.026, 0.044, rz, face=-1)
    _iec_inlet(b, 0.106, 0.048, rz, face=-1)
    _chassis_screws(
        b,
        [(-0.156, 0.024, rz), (0.156, 0.024, rz), (-0.156, h - 0.018, rz), (0.156, h - 0.018, rz)],
        face="-z",
    )
    return b


def benchtop_ultrasonic_cleaner() -> Builder:
    """330 × 278 × 244 mm Elma Elmasonic P / Branson CPX style digital ultrasonic PCB cleaner with smoked lid."""
    b = Builder()
    w, tank_h, d = 0.330, 0.228, 0.244
    # 4 rubber feet strictly on y = 0.
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - 0.034), 0.005, sz * (d / 2 - 0.034)), 0.013, 0.010, segments=16)
    # Brushed 304 stainless-steel deep-drawn lower bath enclosure (hollow top tank cavity).
    base_y0 = 0.010
    lower_h = 0.120
    b.rounded_box("stainless_brushed", (0, base_y0 + lower_h / 2, 0), (w, lower_h, d), 0.018, axis="y", corner_segs=7)
    # Upper 4 stainless bath walls forming the open recessed cavitation tank (y = 0.130..0.224).
    wall_h = 0.094
    wall_cy = base_y0 + lower_h + wall_h / 2
    wt = 0.022
    b.box("stainless_brushed", (0, wall_cy, d / 2 - wt / 2), (w - 0.010, wall_h, wt))
    b.box("stainless_brushed", (0, wall_cy, -d / 2 + wt / 2), (w - 0.010, wall_h, wt))
    b.box("stainless_brushed", (-w / 2 + wt / 2, wall_cy, 0), (wt, wall_h, d - 0.010))
    b.box("stainless_brushed", (w / 2 - wt / 2, wall_cy, 0), (wt, wall_h, d - 0.010))
    # Rolled brushed stainless upper rim collar + interior cavitation bath floor.
    b.rounded_collar(
        "stainless_brushed", (0, tank_h - 0.002, 0), (w + 0.008, 0.012, d + 0.008), 0.022, 0.020, axis="y"
    )
    b.box("steel", (0, base_y0 + lower_h + 0.004, 0), (w - 2 * wt, 0.006, d - 2 * wt))
    # Perforated stainless wire PCB cleaning basket resting inside tank with curved bail handles & populated PCB.
    bw, bd, by = w - 2 * wt - 0.018, d - 2 * wt - 0.018, base_y0 + lower_h + 0.036
    for rx_bar in (-bw / 2, bw / 2):
        b.box("chrome", (rx_bar, by, 0), (0.004, 0.004, bd))
        b.box("chrome", (rx_bar, tank_h - 0.010, 0), (0.004, 0.004, bd))
        # Smooth curved stainless wire bail handles arching neatly over tank rim.
        sgn = 1.0 if rx_bar > 0 else -1.0
        bail_pts: list[Vec] = [
            (rx_bar, tank_h - 0.010, -0.034),
            (rx_bar, tank_h + 0.005, -0.034),
            (rx_bar + sgn * 0.018, tank_h + 0.007, -0.032),
            (rx_bar + sgn * 0.022, tank_h + 0.007, 0.0),
            (rx_bar + sgn * 0.018, tank_h + 0.007, 0.032),
            (rx_bar, tank_h + 0.005, 0.034),
            (rx_bar, tank_h - 0.010, 0.034),
        ]
        b.tube("chrome", bail_pts, 0.0022, segments=8, capped=False)
    for rz_bar in (-bd / 2, bd / 2):
        b.box("chrome", (0, by, rz_bar), (bw, 0.004, 0.004))
        b.box("chrome", (0, tank_h - 0.010, rz_bar), (bw, 0.004, 0.004))
    for i in range(7):
        b.box("chrome", (-bw / 2 + (i + 0.5) * bw / 7, by, 0), (0.0024, 0.0024, bd))
    for j in range(4):
        b.box("chrome", (0, by, -bd / 2 + (j + 0.5) * bd / 4), (bw, 0.0022, 0.0022))
    # Multi-IC prototype PCB submerged in the cleaning basket.
    b.beveled_box("pcb_green", (0, by + 0.006, 0), (0.156, 0.004, 0.102), bevel=0.0005)
    b.box("chip_black", (-0.022, by + 0.010, 0.006), (0.030, 0.004, 0.030))
    b.box("gold", (-0.022, by + 0.0085, 0.006), (0.035, 0.0012, 0.035))
    b.box("chip_black", (-0.056, by + 0.010, -0.024), (0.018, 0.004, 0.018))
    b.box("chrome", (0.044, by + 0.011, -0.016), (0.026, 0.007, 0.022))
    b.cylinder("aluminum_brushed", (0.046, by + 0.013, 0.026), 0.006, 0.010, segments=12)
    b.cylinder("aluminum_brushed", (0.028, by + 0.013, 0.026), 0.006, 0.010, segments=12)
    # Translucent turquoise ultrasonic aqueous surfactant bath surface submerging the basket & PCB!
    b.box("water_bath", (0, tank_h - 0.026, 0), (w - 2 * wt - 0.004, 0.005, d - 2 * wt - 0.004))
    # Translucent smoked polycarbonate acoustic lid resting cleanly over tank rim + curved tubular pull handle.
    lid_y = tank_h + 0.016
    b.rounded_box("smoked_glass", (0, lid_y, 0), (w - 0.004, 0.020, d - 0.004), 0.018, axis="y", corner_segs=7)
    lid_handle: list[Vec] = [
        (-0.044, lid_y + 0.010, 0.0),
        (-0.044, lid_y + 0.024, 0.0),
        (-0.036, lid_y + 0.032, 0.0),
        (0.036, lid_y + 0.032, 0.0),
        (0.044, lid_y + 0.024, 0.0),
        (0.044, lid_y + 0.010, 0.0),
    ]
    b.tube("stainless_brushed", lid_handle, 0.0052, segments=12, capped=False)
    for hx in (-0.044, 0.044):
        b.cylinder("bezel_dark", (hx, lid_y + 0.012, 0.0), 0.0082, 0.004, segments=14)
    # Angled front digital control panel (bezel + high-DPI temp/timer/dual-freq decal + tactile function keys).
    b.rotated_box("bezel_dark", (0, 0.092, d / 2 + 0.004), (w - 0.038, 0.088, 0.014), rx=-0.20)
    b.decal(
        "ultrasonic_panel",
        textures.tex_ultrasonic_panel(),
        (0, 0.094, d / 2 + 0.0122),
        w - 0.050,
        0.074,
        face="+z",
        rx=-0.20,
        metallic=0.06,
        roughness=0.28,
        emissive=0.44,
    )
    # Tactile membrane control caps along lower bezel lip (DEGAS / SWEEP / PULSE / START-STOP).
    for idx, kmat in enumerate(("panel", "panel", "led_cyan", "led_green")):
        kx = -0.054 + idx * 0.036
        b.rotated_box(kmat, (kx, 0.054, d / 2 + 0.018), (0.022, 0.009, 0.004), rx=-0.20)
    # Ergonomic molded side carrying handles with brushed grip bars.
    for side in (-1, 1):
        b.rounded_box("bezel_dark", (side * (w / 2 + 0.009), 0.168, 0), (0.012, 0.022, 0.112), 0.005, axis="z")
        b.cylinder("stainless_brushed", (side * (w / 2 + 0.016), 0.168, 0), 0.0045, 0.096, axis="z", segments=12)
    # Rear (-Z): compliance rating plate, brass ball drain valve with hex flange + IEC AC power inlet.
    rz = -d / 2
    b.decal(
        "ultrasonic_rear_plate",
        textures.tex_rear_compliance_plate(
            "USC-60H", "37 / 80 kHz DUAL-FREQ", "230V~ 50/60Hz 550W", '3/8" BALL DRAIN · AC INLET'
        ),
        (0.0, 0.156, rz - 0.0010),
        0.154,
        0.046,
        face="-z",
        metallic=0.14,
        roughness=0.40,
    )
    b.cylinder("stainless_brushed", (0.086, 0.054, rz - 0.004), 0.015, 0.008, axis="z", segments=6)
    b.cylinder("gold", (0.086, 0.054, rz - 0.018), 0.010, 0.030, axis="z", segments=16)
    b.box("accent", (0.086, 0.072, rz - 0.022), (0.008, 0.028, 0.010))  # blue ball-valve lever
    _iec_inlet(b, -0.076, 0.056, rz, face=-1)
    _chassis_screws(
        b,
        [(-0.132, 0.026, rz), (0.132, 0.026, rz), (-0.132, 0.204, rz), (0.132, 0.204, rz)],
        face="-z",
    )
    return b


def pcb_reflow_oven() -> Builder:
    """430 × 268 × 380 mm LPKF ProtoFlow S / Essemtec RO300FC style benchtop IR/convection SMD reflow oven."""
    b = Builder()
    w, h, d = 0.430, 0.240, 0.380
    # 4 heavy heat-resistant rubber feet resting strictly on y = 0.
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - 0.038), 0.006, sz * (d / 2 - 0.042)), 0.016, 0.012, segments=16)
    body_h = h - 0.012
    body_cy = 0.012 + body_h / 2
    # Main charcoal powder-coated outer body + brushed stainless top shroud seated cleanly above walls.
    wall_h = body_h - 0.030
    wall_cy = 0.012 + wall_h / 2
    b.beveled_box("panel", (0, wall_cy, -0.048), (w - 0.002, wall_h, d - 0.098), bevel=0.004)
    b.beveled_box("stainless_brushed", (0, h - 0.014, 0), (w + 0.004, 0.028, d), bevel=0.004)  # stainless top lid
    b.beveled_box("bezel_dark", (0, 0.028, 0), (w, 0.032, d), bevel=0.003)  # lower plinth
    b.beveled_box("panel", (0.142, wall_cy, 0.086), (0.144, wall_h, 0.206), bevel=0.004)  # right controller bay
    b.beveled_box("panel", (-w / 2 + 0.017, wall_cy, 0.086), (0.032, wall_h, 0.206), bevel=0.003)  # left wall
    # Top convection exhaust louvers above right controller bay.
    for i in range(6):
        b.box("cavity", (0.132, h + 0.0005, -0.090 + i * 0.026), (0.110, 0.0014, 0.010))
    # Interior dark reflow cavity floor, perforated stainless tray mesh, SMD PCB & triple glowing quartz IR tubes!
    ch_x = -0.056
    b.box("cavity", (ch_x, 0.090, 0.082), (0.244, 0.006, 0.168))
    b.box("stainless_brushed", (ch_x, 0.208, 0.096), (0.232, 0.004, 0.156))  # interior parabolic reflector roof
    for rx_rail in (ch_x - 0.106, ch_x + 0.106):
        b.box("stainless_brushed", (rx_rail, 0.102, 0.092), (0.012, 0.008, 0.164))
    for m_idx in range(7):
        b.box("chrome", (ch_x - 0.090 + m_idx * 0.030, 0.103, 0.096), (0.003, 0.0025, 0.148))
    # Populated SMD prototype PCB resting on stainless drawer tray.
    b.beveled_box("pcb_green", (ch_x, 0.108, 0.098), (0.178, 0.005, 0.120), bevel=0.001)
    for cx, cz, sw in ((-0.044, 0.010, 0.028), (0.014, -0.016, 0.022), (0.054, 0.020, 0.018), (-0.010, 0.030, 0.014)):
        b.box("chip_black", (ch_x + cx, 0.113, 0.098 + cz), (sw, 0.005, sw))
        b.box("gold", (ch_x + cx, 0.111, 0.098 + cz), (sw + 0.005, 0.0015, sw + 0.005))
    b.box("gold", (ch_x, 0.111, 0.154), (0.120, 0.0012, 0.008))  # gold edge-finger pads
    # Triple glowing quartz infrared heater tubes with white ceramic end-cap insulators.
    for iz in (0.056, 0.098, 0.140):
        b.cylinder("ir_glow", (ch_x, 0.194, iz), 0.0075, 0.204, axis="x", segments=16)
        for ex in (ch_x - 0.105, ch_x + 0.105):
            b.cylinder("white_enclosure", (ex, 0.194, iz), 0.0095, 0.010, axis="x", segments=14)
    # Front slide-out stainless drawer face framing a wide smoked quartz inspection window.
    fz = d / 2
    b.box("stainless_brushed", (ch_x, 0.058, fz), (0.264, 0.032, 0.012))  # bottom drawer rail
    b.box("stainless_brushed", (ch_x, 0.210, fz), (0.264, 0.026, 0.012))  # top drawer rail
    b.box("stainless_brushed", (ch_x - 0.122, 0.136, fz), (0.020, 0.140, 0.012))  # left stile
    b.box("stainless_brushed", (ch_x + 0.122, 0.136, fz), (0.020, 0.140, 0.012))  # right stile
    b.box("smoked_glass", (ch_x, 0.136, fz - 0.001), (0.224, 0.126, 0.006))
    # Smooth curved tubular stainless drawer pull bar with bolted standoffs.
    drawer_bar: list[Vec] = [
        (ch_x - 0.092, 0.058, fz + 0.006),
        (ch_x - 0.092, 0.058, fz + 0.026),
        (ch_x - 0.080, 0.058, fz + 0.034),
        (ch_x + 0.080, 0.058, fz + 0.034),
        (ch_x + 0.092, 0.058, fz + 0.026),
        (ch_x + 0.092, 0.058, fz + 0.006),
    ]
    b.tube("chrome", drawer_bar, 0.0065, segments=12, capped=False)
    for hx in (ch_x - 0.092, ch_x + 0.092):
        b.cylinder("bezel_dark", (hx, 0.058, fz + 0.008), 0.010, 0.005, axis="z", segments=14)
    # Right controller fascia: live SAC305 reflow thermal profile touchscreen + illuminated beveled controls.
    b.beveled_box("bezel_dark", (0.142, body_cy + 0.004, fz + 0.002), (0.126, body_h - 0.036, 0.010), bevel=0.003)
    b.decal(
        "reflow_screen",
        textures.tex_reflow_oven_screen(),
        (0.142, 0.152, fz + 0.0080),
        0.112,
        0.092,
        face="+z",
        metallic=0.05,
        roughness=0.22,
        emissive=0.52,
    )
    b.beveled_box("led_green", (0.106, 0.064, fz + 0.009), (0.022, 0.014, 0.005), bevel=0.0012)  # START PROFILE
    b.beveled_box("led_amber", (0.142, 0.064, fz + 0.009), (0.022, 0.014, 0.005), bevel=0.0012)  # COOL
    b.beveled_box("led_red", (0.178, 0.064, fz + 0.009), (0.022, 0.014, 0.005), bevel=0.0012)  # STOP
    # Top stainless fume exhaust chimney collar with 4 flange bolts (height reaches 0.268 m).
    b.cylinder("stainless_brushed", (-0.090, h + 0.002, -0.070), 0.052, 0.004, axis="y", segments=24)
    for ang_idx in range(4):
        ang = ang_idx * math.pi / 2 + math.pi / 4
        b.cylinder(
            "chrome",
            (-0.090 + 0.044 * math.cos(ang), h + 0.005, -0.070 + 0.044 * math.sin(ang)),
            0.0035,
            0.003,
            axis="y",
            segments=8,
        )
    b.frustum("stainless_brushed", (-0.090, h + 0.014, -0.070), 0.044, 0.032, 0.028, axis="y", segments=24)
    b.cylinder("cavity", (-0.090, h + 0.028, -0.070), 0.028, 0.002, axis="y", segments=20)
    # Rear (-Z): compliance plate, heavy cooling exhaust fan grille, IEC mains inlet & brass N2 purge barb.
    rz = -d / 2
    b.decal(
        "reflow_rear_plate",
        textures.tex_rear_compliance_plate(
            "REFLOW-300", "IR / CONVECTION 300°C", "230V~ 50/60Hz 2.4kW", "EXHAUST · N2 PURGE · AC"
        ),
        (0.096, 0.184, rz - 0.0010),
        0.144,
        0.044,
        face="-z",
        metallic=0.14,
        roughness=0.40,
    )
    _fan_grille(b, -0.065, body_cy, rz, 0.058, face=-1)
    _iec_inlet(b, 0.124, 0.064, rz, face=-1)
    b.cylinder("chrome", (0.124, 0.126, rz - 0.004), 0.010, 0.006, axis="z", segments=6)  # N2 hex nut
    b.cylinder("gold", (0.124, 0.126, rz - 0.015), 0.0065, 0.020, axis="z", segments=14)
    _chassis_screws(
        b,
        [(-0.196, 0.028, rz), (0.196, 0.028, rz), (-0.196, h - 0.034, rz), (0.196, h - 0.034, rz)],
        face="-z",
    )
    return b


def precision_decade_box() -> Builder:
    """284 × 116 × 236 mm Time Electronics 1040 / IET PRS-200 style 7-decade precision resistance box."""
    b = Builder()
    w, h, d = 0.284, 0.116, 0.236
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - 0.026), 0.004, sz * (d / 2 - 0.026)), 0.011, 0.008, segments=14)
    body_h = h - 0.008
    body_cy = 0.008 + body_h / 2
    # Rugged charcoal aluminum chassis with brushed aluminum front & rear protective collars.
    b.rounded_box("panel", (0, body_cy, -0.001), (w, body_h, d - 0.008), 0.010, axis="z", corner_segs=7)
    for sz in (-1, 1):
        b.rounded_collar(
            "aluminum_brushed",
            (0, body_cy, sz * (d / 2 - 0.008)),
            (w + 0.006, body_h + 0.004, 0.014),
            0.0045,
            0.011,
            axis="z",
            corner_segs=7,
        )
    b.rounded_box("bezel_dark", (0, body_cy, d / 2 - 0.001), (w - 0.012, body_h - 0.012, 0.010), 0.006, axis="z")
    fz = d / 2 + 0.0045
    # Crisp silkscreen + live OLED R-verification / PT100 simulator front panel decal.
    b.decal(
        "decade_front",
        textures.tex_decade_box_front(),
        (0, body_cy, fz + 0.0012),
        w - 0.018,
        body_h - 0.018,
        face="+z",
        metallic=0.10,
        roughness=0.34,
        emissive=0.40,
    )
    # 7-decade crisp numeric digit readout strip (`0 0 1 0 0 0 0` = 10.0000 kOhm) aligned across all 7 thumbwheels!
    b.decal(
        "decade_digits",
        textures.tex_decade_digits_strip(),
        (0.055, 0.072, fz + 0.0040),
        0.147,
        0.018,
        face="+z",
        metallic=0.04,
        roughness=0.28,
        emissive=0.16,
    )
    # 7-decade machined knurled thumbwheel selector drum bank (×1M down to ×1 Ohm) with +/- rocker tabs.
    for i in range(7):
        dx = -0.008 + i * 0.021
        b.beveled_box("cavity", (dx, 0.060, fz + 0.002), (0.017, 0.038, 0.003), bevel=0.001)
        b.knurled_cylinder("bezel_dark", (dx, 0.050, fz + 0.0055), 0.0102, 0.009, axis="x", flutes=16, depth=0.0008)
        b.box("chrome", (dx, 0.050, fz + 0.0160), (0.006, 0.0026, 0.0018))  # thumbwheel index bar
        b.beveled_box("aluminum_brushed", (dx, 0.037, fz + 0.0045), (0.011, 0.0048, 0.003), bevel=0.0008)  # '-' tab
    # 4 knurled gold-plated 4-wire Kelvin precision binding posts (HI red, LO black, SENSE yellow, GUARD green).
    kelvin_posts = (
        (-0.114, "red_terminal"),
        (-0.084, "bezel_dark"),
        (-0.054, "yellow_terminal"),
        (-0.024, "green_terminal"),
    )
    for px, pmat in kelvin_posts:
        b.cylinder("aluminum_brushed", (px, 0.030, fz + 0.0025), 0.0085, 0.004, axis="z", segments=6)
        b.knurled_cylinder(pmat, (px, 0.030, fz + 0.0105), 0.0076, 0.012, axis="z", flutes=14, depth=0.0006)
        b.cylinder("gold", (px, 0.030, fz + 0.0175), 0.0048, 0.004, axis="z", segments=16)
        b.cylinder("cavity", (px, 0.030, fz + 0.0196), 0.0022, 0.0012, axis="z", segments=12)
    # Rear (-Z): ISO 17025 compliance plate, USB-B, LAN, IEC inlet & gold metrology earth lug (flush at rz + 0.003).
    rz = -d / 2
    b.decal(
        "decade_rear_plate",
        textures.tex_rear_compliance_plate(
            "DECADE-1040", "7-DECADE 0.01% FOIL", "100-240V~ 50/60Hz 15VA", "1GbE LAN · USB-B · EARTH"
        ),
        (0.0, 0.086, rz + 0.0020),
        0.168,
        0.036,
        face="-z",
        metallic=0.14,
        roughness=0.40,
    )
    _iec_inlet(b, 0.082, 0.044, rz + 0.0025, face=-1)
    _vector_rj45(b, -0.022, 0.044, rz + 0.0025, face=-1)
    _vector_usb_b(b, -0.062, 0.044, rz + 0.0025, face=-1)
    b.cylinder("gold", (-0.104, 0.044, rz - 0.005), 0.006, 0.014, axis="z", segments=14)
    return b


def engineering_3d_printer() -> Builder:
    """390 × 458 × 390 mm Bambu Lab X1E / Prusa CORE One style enclosed CoreXY lab engineering 3D printer."""
    b = Builder()
    w, d = 0.390, 0.370
    # 4 anti-vibration rubber feet standing cleanly on y = 0.
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - 0.034), 0.006, sz * (d / 2 - 0.034)), 0.016, 0.012, segments=16)
    base_y = 0.012
    # Lower structural electronics plinth (y = 0.012..0.068).
    b.beveled_box("bezel_dark", (0, base_y + 0.028, 0), (w, 0.056, d), bevel=0.004)
    # 4 brushed anodized aluminum corner structural pillars (y = 0.068..0.418).
    pillar_h = 0.350
    pillar_cy = base_y + 0.056 + pillar_h / 2
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.beveled_box(
                "aluminum_brushed",
                (sx * (w / 2 - 0.016), pillar_cy, sz * (d / 2 - 0.016)),
                (0.032, pillar_h, 0.032),
                bevel=0.003,
            )
    # Side matte charcoal panels + solid dark rear panel + upper aluminum header collar (open top for glass lid).
    for side in (-1, 1):
        b.box("panel", (side * (w / 2 - 0.008), pillar_cy, 0), (0.014, pillar_h, d - 0.064))
        b.box("aluminum_brushed", (side * (w / 2 - 0.002), pillar_cy, 0), (0.004, 0.008, d - 0.090))  # side trim
    b.box("panel", (0, pillar_cy, -d / 2 + 0.010), (w - 0.064, pillar_h, 0.018))
    # Upper brushed-aluminum structural ring (y = 0.418..0.448).
    top_y = base_y + 0.056 + pillar_h
    b.rounded_collar("aluminum_brushed", (0, top_y + 0.015, 0), (w, 0.030, d), 0.030, 0.012, axis="y")
    # Translucent smoked-glass top lid seated cleanly on the upper collar (height reaches 0.458 m).
    b.rounded_box("smoked_glass", (0, top_y + 0.034, 0), (w - 0.018, 0.008, d - 0.018), 0.008, axis="y")
    b.rounded_box("bezel_dark", (0, top_y + 0.039, 0.120), (0.088, 0.006, 0.014), 0.003, axis="x")  # lid lift tab
    # --- Detailed Interior CoreXY Mechanical Build Chamber ---
    # Glowing top chamber LED light strip illuminating the build volume.
    b.box("led_white", (0, top_y - 0.004, 0.095), (w - 0.110, 0.006, 0.014))
    # Auxiliary part-cooling chamber blower fan shroud mounted along left interior wall.
    b.beveled_box("bezel_dark", (-w / 2 + 0.026, 0.228, -0.012), (0.018, 0.072, 0.148), bevel=0.002)
    b.box("cavity", (-w / 2 + 0.0355, 0.228, -0.012), (0.002, 0.022, 0.126))
    # 3 vertical chrome Z-axis linear guide rods & trapezoidal leadscrews.
    for lx, lz in ((-0.132, 0.020), (0.132, 0.020), (0.0, -0.134)):
        b.cylinder("chrome", (lx, pillar_cy, lz), 0.0055, pillar_h - 0.020, segments=12)
        b.cylinder("steel", (lx, pillar_cy, lz + (0.014 if lz < 0 else -0.014)), 0.0042, pillar_h - 0.020, segments=12)
    # Heated Z-stage carriage + golden textured PEI magnetic build plate with crisp calibration grid decal!
    bed_y = 0.172
    b.beveled_box("bezel_dark", (0, bed_y - 0.010, 0), (0.270, 0.014, 0.256), bevel=0.002)
    b.beveled_box("pei_gold", (0, bed_y, 0), (0.256, 0.004, 0.244), bevel=0.001)
    b.decal(
        "pei_grid",
        textures.tex_pei_buildplate(),
        (0, bed_y + 0.0025, 0),
        0.248,
        0.236,
        face="+y",
        metallic=0.22,
        roughness=0.42,
    )
    # Prototype dark-blue automotive ECU test fixture enclosure being 3D printed right on the PEI bed!
    b.beveled_box("ecu_blue", (0, bed_y + 0.025, 0), (0.118, 0.044, 0.082), bevel=0.003)
    for fx in (-0.068, 0.068):
        b.beveled_box("ecu_blue", (fx, bed_y + 0.009, 0), (0.018, 0.012, 0.048), bevel=0.001)
    for rib in range(5):
        b.box("dark_blue", (-0.036 + rib * 0.018, bed_y + 0.049, 0), (0.006, 0.006, 0.068))
    # CoreXY X-Y steel & carbon gantry rails at y = 0.348 + direct-drive extruder toolhead hovering over print!
    gantry_y = 0.348
    for side in (-1, 1):
        b.cylinder("chrome", (side * 0.148, gantry_y, 0), 0.0055, d - 0.088, axis="z", segments=12)
    for gz in (-0.018, 0.018):
        b.cylinder("bezel_dark", (0, gantry_y, gz), 0.0052, 0.300, axis="x", segments=12)
    # Direct-drive toolhead carriage + dual cooling ducts + micro-LiDAR laser calibration bar + brass nozzle.
    b.beveled_box("bezel_dark", (0.012, gantry_y - 0.012, 0.004), (0.056, 0.072, 0.058), bevel=0.004)
    b.box("aluminum_brushed", (0.012, gantry_y - 0.008, 0.034), (0.044, 0.048, 0.004))
    b.box("led_white", (0.012, gantry_y - 0.042, 0.022), (0.026, 0.005, 0.004))  # nozzle inspection light
    b.beveled_box("panel", (-0.012, gantry_y - 0.046, 0.018), (0.016, 0.014, 0.020), bevel=0.0015)  # micro-LiDAR pod
    b.box("led_cyan", (-0.012, gantry_y - 0.053, 0.018), (0.006, 0.002, 0.006))
    b.frustum("gold", (0.012, gantry_y - 0.058, 0.004), 0.0020, 0.0085, 0.022, axis="y", segments=16)
    # Smooth curved translucent-white PTFE Bowden filament tube arcing from rear feed bulkhead into toolhead!
    ptfe_pts: list[Vec] = []
    for k in range(16):
        t = k / 15.0
        px = 0.012 * t + 0.038 * math.sin(math.pi * t)
        py = (top_y - 0.028) * (1 - t) + (gantry_y + 0.024) * t + 0.046 * math.sin(math.pi * t)
        pz = (-d / 2 + 0.022) * (1 - t) + 0.004 * t
        ptfe_pts.append((px, py, pz))
    b.tube("white_enclosure", ptfe_pts, 0.0036, segments=10)
    b.cylinder("chrome", (0.012, gantry_y + 0.026, 0.004), 0.006, 0.008, segments=12)  # pneumatic PC4-M6 fitting
    # --- Front Smoked-Glass Door & Top Color Touchscreen ---
    fz = d / 2
    b.box("smoked_glass", (0, pillar_cy, fz - 0.006), (w - 0.068, pillar_h - 0.014, 0.006))
    # Smooth curved tubular brushed-chrome vertical door handle.
    _tubular_handle(
        b,
        -w / 2 + 0.054,
        pillar_cy - 0.062,
        pillar_cy + 0.062,
        fz - 0.003,
        radius=0.0045,
        reach=0.022,
        material="chrome",
    )
    # Top-front angled 5-inch color touchscreen bezel & UI decal.
    b.rotated_box("bezel_dark", (0.062, top_y + 0.016, fz + 0.008), (0.128, 0.068, 0.012), rx=-0.34)
    b.decal(
        "printer_screen",
        textures.tex_3d_printer_screen(),
        (0.062, top_y + 0.018, fz + 0.0150),
        0.118,
        0.060,
        face="+z",
        rx=-0.34,
        metallic=0.05,
        roughness=0.22,
        emissive=0.52,
    )
    # Rear (-Z): mounted engineering filament spool, PTFE feed ferrule, HEPA fan, compliance plate, IEC & LAN.
    rz = -d / 2
    b.decal(
        "printer_rear_plate",
        textures.tex_rear_compliance_plate(
            "CORE-XY PRO", "300°C HOTEND · 120°C BED", "100-240V~ 50/60Hz 1100W", "HEPA · 1GbE LAN · AC"
        ),
        (0.084, 0.145, rz + 0.0002),
        0.136,
        0.046,
        face="-z",
        metallic=0.14,
        roughness=0.40,
    )
    b.cylinder("chrome", (0.0, top_y - 0.028, rz - 0.004), 0.0065, 0.010, axis="z", segments=12)  # PTFE entry bulkhead
    b.cylinder("stainless_brushed", (0, 0.285, rz - 0.036), 0.013, 0.072, axis="z", segments=16)
    # Flanged filament spool + wound cyan PA12-CF filament ring + brushed hub cap.
    b.cylinder("light_grey", (0, 0.285, rz - 0.020), 0.088, 0.006, axis="z", segments=28)
    b.cylinder("light_grey", (0, 0.285, rz - 0.058), 0.088, 0.006, axis="z", segments=28)
    b.cylinder("accent", (0, 0.285, rz - 0.039), 0.076, 0.032, axis="z", segments=28)
    b.cylinder("bezel_dark", (0, 0.285, rz - 0.062), 0.028, 0.005, axis="z", segments=20)
    _fan_grille(b, -0.095, 0.145, rz + 0.0005, 0.042, face=-1)  # HEPA exhaust fan
    _iec_inlet(b, 0.110, 0.046, rz, face=-1)
    _vector_rj45(b, 0.048, 0.046, rz, face=-1)
    _chassis_screws(
        b,
        [
            (-0.156, 0.084, rz + 0.001),
            (0.156, 0.084, rz + 0.001),
            (-0.156, 0.402, rz + 0.001),
            (0.156, 0.402, rz + 0.001),
        ],
        face="-z",
    )
    return b
