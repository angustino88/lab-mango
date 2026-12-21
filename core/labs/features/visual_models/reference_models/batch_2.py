"""Batch 2: analytical, RF/GNSS, EV HV, vibration, PXIe HIL and prototyping lab equipment."""

import math

from .. import textures
from .builder import Builder, Vec
from .core_models import _case_sides
from .instrument_parts import (
    _bnc_port,
    _chassis_screws,
    _fan_grille,
    _iec_inlet,
    _n_type_port,
    _rack_ear,
    _rotary_encoder,
    _tubular_handle,
)
from .parts import _usb_receptacle, _vector_rj45
from .vector_interfaces import _vector_binder_port, _vector_db9, _vector_sma_port, _vector_usb_b, _vector_usb_c

# --- Batch 2: Analytical, RF/GNSS, EV HV, vibration, PXIe HIL & prototyping lab equipment ------------------


def precision_analytical_balance() -> Builder:
    """216 × 346 × 336 mm Mettler Toledo XPR / Sartorius Cubis II style analytical lab balance with glass draft shield."""
    b = Builder()
    w, d = 0.216, 0.336
    # 4 knurled chrome leveling feet standing strictly on y = 0.
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - 0.024), 0.004, sz * (d / 2 - 0.028)), 0.011, 0.008, segments=16)
            b.knurled_cylinder(
                "chrome",
                (sx * (w / 2 - 0.024), 0.010, sz * (d / 2 - 0.028)),
                0.0095,
                0.005,
                axis="y",
                flutes=14,
                depth=0.0005,
            )
    # Sleek precision white/charcoal balance base (y = 0.012..0.088).
    base_y0 = 0.012
    b.rounded_box(
        "white_enclosure", (0, base_y0 + 0.036, -0.012), (w, 0.072, d - 0.028), 0.012, axis="y", corner_segs=7
    )
    b.beveled_box("bezel_dark", (0, base_y0 + 0.010, 0.002), (w - 0.012, 0.018, d - 0.018), bevel=0.003)
    # Sleek curved brushed-aluminum terminal neck supporting the slanted color touchscreen (+Z).
    neck_pts: list[Vec] = [
        (0.0, base_y0 + 0.024, 0.118),
        (0.0, base_y0 + 0.024, 0.136),
        (0.0, base_y0 + 0.034, 0.146),
        (0.0, base_y0 + 0.040, d / 2 - 0.020),
    ]
    b.tube("aluminum_brushed", neck_pts, 0.009, segments=12, capped=False)
    b.rotated_box("bezel_dark", (0, base_y0 + 0.042, d / 2 - 0.018), (0.168, 0.092, 0.016), rx=-0.52)
    b.decal(
        "balance_screen",
        textures.tex_analytical_balance_screen(),
        (0, base_y0 + 0.046, d / 2 - 0.008),
        0.154,
        0.082,
        face="+z",
        rx=-0.52,
        metallic=0.05,
        roughness=0.20,
        emissive=0.52,
    )
    # Spirit-level indicator bubble ring recessed on front shoulder.
    b.cylinder("chrome", (0.088, base_y0 + 0.074, 0.082), 0.0075, 0.004, segments=16)
    b.cylinder("led_green", (0.088, base_y0 + 0.0762, 0.082), 0.0052, 0.0012, segments=16)
    # Glass draft shield weighing chamber (y = 0.084..0.340, z = -0.144..+0.068).
    ch_z, ch_w, ch_d, ch_h = -0.038, 0.194, 0.212, 0.252
    deck_y = base_y0 + 0.072
    ch_cy = deck_y + ch_h / 2
    # Solid brushed-aluminum & charcoal rear column housing the electromagnetic force restoration load cell.
    b.beveled_box("white_enclosure", (0, ch_cy, ch_z - ch_d / 2 + 0.018), (ch_w, ch_h, 0.036), bevel=0.004)
    b.box("stainless_brushed", (0, ch_cy, ch_z - ch_d / 2 + 0.037), (ch_w - 0.016, ch_h - 0.016, 0.004))
    # Integrated interior anti-static ionizer emitter bar on the rear chamber wall.
    b.beveled_box("bezel_dark", (0, deck_y + 0.156, ch_z - ch_d / 2 + 0.044), (0.086, 0.018, 0.012), bevel=0.002)
    for ix in (-0.024, 0.024):
        b.cylinder("chrome", (ix, deck_y + 0.156, ch_z - ch_d / 2 + 0.052), 0.0025, 0.006, axis="z", segments=10)
        b.box("led_cyan", (ix, deck_y + 0.167, ch_z - ch_d / 2 + 0.046), (0.006, 0.0025, 0.002))
    # 2 front slim anodized corner pillars + top brushed frame collar + sliding door rails.
    for sx in (-1, 1):
        b.beveled_box(
            "aluminum_brushed",
            (sx * (ch_w / 2 - 0.007), ch_cy, ch_z + ch_d / 2 - 0.007),
            (0.014, ch_h, 0.014),
            bevel=0.002,
        )
        b.box("chrome", (sx * (ch_w / 2 - 0.004), deck_y + 0.005, ch_z + 0.014), (0.006, 0.006, ch_d - 0.040))
    b.rounded_collar("aluminum_brushed", (0, deck_y + ch_h + 0.007, ch_z), (ch_w, 0.014, ch_d), 0.014, 0.008, axis="y")
    # 3-sided + top transparent glass draft shield panels with brushed chrome sliding door handles.
    b.box("smoked_glass", (0, ch_cy, ch_z + ch_d / 2 - 0.005), (ch_w - 0.028, ch_h - 0.008, 0.004))
    for side in (-1, 1):
        b.box("smoked_glass", (side * (ch_w / 2 - 0.005), ch_cy, ch_z + 0.014), (0.004, ch_h - 0.008, ch_d - 0.044))
        b.rounded_box(
            "chrome", (side * (ch_w / 2 + 0.007), ch_cy, ch_z + 0.068), (0.008, 0.088, 0.010), 0.003, axis="y"
        )
    b.box("smoked_glass", (0, deck_y + ch_h + 0.009, ch_z + 0.012), (ch_w - 0.028, 0.004, ch_d - 0.040))
    b.rounded_box("chrome", (0, deck_y + ch_h + 0.018, ch_z + 0.056), (0.062, 0.007, 0.010), 0.003, axis="x")
    # Interior stainless weighing deck, radial slotted anti-draft pan, OIML chrome weight & glass sample beaker!
    b.box("stainless_brushed", (0, deck_y + 0.003, ch_z + 0.010), (ch_w - 0.024, 0.005, ch_d - 0.044))
    b.cylinder("bezel_dark", (0, deck_y + 0.012, ch_z + 0.010), 0.054, 0.012, segments=28)
    b.rounded_collar(
        "stainless_brushed", (0, deck_y + 0.025, ch_z + 0.010), (0.098, 0.006, 0.098), 0.009, 0.049, axis="y"
    )
    b.cylinder("stainless_brushed", (0, deck_y + 0.025, ch_z + 0.010), 0.036, 0.005, segments=26)
    for ang_idx in range(4):
        ang = ang_idx * math.pi / 4
        b.rotated_box("stainless_brushed", (0, deck_y + 0.024, ch_z + 0.010), (0.086, 0.0035, 0.0045), ry=ang)
    # OIML Class E2 stainless calibration weight + translucent borosilicate reagent vial seated on weighing pan.
    b.cylinder("chrome", (-0.014, deck_y + 0.045, ch_z + 0.010), 0.012, 0.034, segments=20)
    b.cylinder("chrome", (-0.014, deck_y + 0.066, ch_z + 0.010), 0.006, 0.008, segments=16)
    b.cylinder("water_bath", (0.020, deck_y + 0.036, ch_z + 0.016), 0.011, 0.016, segments=18)
    b.cylinder("smoked_glass", (0.020, deck_y + 0.044, ch_z + 0.016), 0.0125, 0.032, segments=18)
    # Rear (-Z): compliance & calibration plate on rear tower + RS-232 DB9, USB-B & DC inlet flush on base rear (-0.166).
    b.decal(
        "balance_rear_plate",
        textures.tex_rear_compliance_plate(
            "BAL-220 ANALYTICAL", "220 g × 0.01 mg · OIML E2", "12V DC 2.5A EXTERNAL", "RS-232 · USB-B · IONIZER"
        ),
        (0.0, 0.220, ch_z - ch_d / 2 - 0.0010),
        0.146,
        0.046,
        face="-z",
        metallic=0.14,
        roughness=0.40,
    )
    rz_base = -0.166
    _vector_db9(b, -0.044, 0.046, rz_base, face=-1, compact=True)
    _vector_usb_b(b, 0.018, 0.046, rz_base, face=-1)
    b.cylinder("bezel_dark", (0.056, 0.046, rz_base - 0.004), 0.006, 0.008, axis="z", segments=14)
    _chassis_screws(
        b,
        [
            (-0.080, 0.104, ch_z - ch_d / 2),
            (0.080, 0.104, ch_z - ch_d / 2),
            (-0.080, 0.320, ch_z - ch_d / 2),
            (0.080, 0.320, ch_z - ch_d / 2),
        ],
        face="-z",
    )
    return b


def rf_power_amplifier() -> Builder:
    """442 × 138 × 450 mm AR 250W1000C / Rohde & Schwarz BBA150 style 3U broadband RF power amplifier."""
    b = Builder()
    w, h, d = 0.442, 0.138, 0.450
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - 0.036), 0.004, sz * (d / 2 - 0.044)), 0.014, 0.008, segments=14)
    body_h = h - 0.008
    body_cy = 0.008 + body_h / 2
    b.beveled_box("panel", (0, body_cy, -0.004), (w, body_h, d - 0.008), bevel=0.004)
    b.beveled_box("bezel_dark", (0, body_cy, d / 2 - 0.001), (w - 0.008, body_h - 0.008, 0.010), bevel=0.002)
    # 19-inch slotted EIA rack ears & curved brushed-stainless carrying handles.
    for side in (-1, 1):
        _rack_ear(b, side * (w / 2 + 0.010), body_cy, d / 2 - 0.005, body_h - 0.004)
        _tubular_handle(b, side * (w / 2 + 0.010), 0.028, h - 0.022, d / 2 - 0.001, radius=0.0050, reach=0.026)
    fz = d / 2 + 0.0045
    # Full front silkscreen fascia framing intake louvers, TFT telemetry & RF output bulkhead.
    b.decal(
        "rf_amp_fascia",
        textures.tex_rf_amp_front_fascia(),
        (0, body_cy, fz + 0.0004),
        w - 0.016,
        body_h - 0.012,
        face="+z",
        metallic=0.10,
        roughness=0.42,
    )
    # Left intake cooling louvers + center high-DPI FWD/REV/VSWR RF telemetry TFT.
    for i in range(6):
        b.box("cavity", (-0.172, 0.028 + i * 0.0155, fz + 0.0014), (0.068, 0.0075, 0.003))
    b.box("cavity", (-0.018, body_cy - 0.002, fz + 0.0012), (0.214, 0.090, 0.003))
    b.decal(
        "rf_amp_screen",
        textures.tex_rf_amp_screen(),
        (-0.018, body_cy - 0.002, fz + 0.0032),
        0.206,
        0.084,
        face="+z",
        metallic=0.05,
        roughness=0.20,
        emissive=0.52,
    )
    # Right RF stage: precision knurled N-type RF IN & RF OUT jacks, rotary gain control & RF ON/STANDBY keys.
    _n_type_port(b, 0.124, 0.088, fz + 0.0016, face=1)  # RF INPUT
    _n_type_port(b, 0.176, 0.088, fz + 0.0016, face=1)  # RF OUTPUT 250W
    _rotary_encoder(
        b, 0.124, 0.042, fz + 0.0014, radius=0.0145, depth=0.014, accent_mat="stainless_brushed", halo_mat="led_amber"
    )
    b.beveled_box("led_red", (0.168, 0.054, fz + 0.0032), (0.022, 0.012, 0.005), bevel=0.001)  # RF ON
    b.beveled_box("led_amber", (0.168, 0.034, fz + 0.0032), (0.022, 0.012, 0.005), bevel=0.001)  # STANDBY
    b.cylinder("aluminum_brushed", (-0.194, 0.116, fz + 0.0020), 0.0055, 0.003, axis="z", segments=12)
    b.cylinder("led_green", (-0.194, 0.116, fz + 0.0036), 0.0035, 0.002, axis="z", segments=12)
    # Rear (-Z): twin heavy 80 mm cooling fans, compliance plate, IEC inlet, remote DB9 interlock, LAN & earth stud.
    rz = -d / 2
    b.decal(
        "rf_amp_rear_plate",
        textures.tex_rear_compliance_plate(
            "RFA-250", "80 MHz – 1 GHz · 250W CW", "100-240V~ 50/60Hz 1200VA", "INTERLOCK DB9 · LAN · EARTH"
        ),
        (0.106, 0.114, rz - 0.0010),
        0.136,
        0.036,
        face="-z",
        metallic=0.14,
        roughness=0.40,
    )
    _fan_grille(b, -0.144, body_cy, rz, 0.044, face=-1)
    _fan_grille(b, -0.032, body_cy, rz, 0.044, face=-1)
    _vector_db9(b, 0.068, 0.076, rz, face=-1)
    _vector_rj45(b, 0.068, 0.038, rz, face=-1)
    _iec_inlet(b, 0.156, 0.048, rz, face=-1)
    b.cylinder("gold", (0.156, 0.084, rz - 0.008), 0.0065, 0.014, axis="z", segments=14)
    _chassis_screws(
        b,
        [(-0.204, 0.022, rz), (0.204, 0.022, rz), (-0.204, h - 0.018, rz), (0.204, h - 0.018, rz)],
        face="-z",
    )
    return b


def gnss_rf_simulator() -> Builder:
    """428 × 138 × 420 mm Spirent GSS7000 / Rohde & Schwarz style 3U multi-constellation GNSS RF simulator."""
    b = Builder()
    w, h, d = 0.428, 0.138, 0.420
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.rounded_box(
                "rubber", (sx * (w / 2 - 0.036), 0.0045, sz * (d / 2 - 0.044)), (0.032, 0.009, 0.036), 0.004, axis="y"
            )
    body_h = h - 0.009
    body_cy = 0.009 + body_h / 2
    b.rounded_box("panel", (0, body_cy, -0.004), (w, body_h, d - 0.008), 0.009, axis="z", corner_segs=6)
    b.rounded_box("bezel_dark", (0, body_cy, d / 2 - 0.001), (w - 0.010, body_h - 0.010, 0.012), 0.007, axis="z")
    fz = d / 2 + 0.0055
    # Full front silkscreen fascia framing skyplot TFT, RF/timing jacks & scenario controls.
    b.decal(
        "gnss_fascia",
        textures.tex_gnss_front_fascia(),
        (0, body_cy, fz + 0.0004),
        w - 0.020,
        body_h - 0.016,
        face="+z",
        metallic=0.10,
        roughness=0.42,
    )
    # Crisp wide high-DPI live polar satellite skyplot & trajectory TFT.
    b.box("cavity", (-0.062, body_cy - 0.001, fz + 0.0012), (0.244, 0.094, 0.003))
    b.decal(
        "gnss_screen",
        textures.tex_gnss_simulator_screen(),
        (-0.062, body_cy - 0.001, fz + 0.0032),
        0.236,
        0.088,
        face="+z",
        metallic=0.05,
        roughness=0.20,
        emissive=0.52,
    )
    # 4-constellation live lock indicator LED bar below skyplot (GPS · GAL · GLO · BDS).
    for c_idx, c_mat in enumerate(("led_green", "led_cyan", "led_amber", "led_green")):
        b.box(c_mat, (-0.156 + c_idx * 0.032, 0.020, fz + 0.0024), (0.014, 0.0036, 0.002))
    # Right precision RF & timing port deck: N-type RF OUT, 1PPS & 10MHz BNCs, rotary knob, SIM RUN key & USB.
    _n_type_port(b, 0.106, 0.088, fz + 0.0016, face=1)
    _bnc_port(b, 0.158, 0.094, fz + 0.0016, face=1, ring_mat="led_cyan")  # 1 PPS
    _bnc_port(b, 0.158, 0.064, fz + 0.0016, face=1, ring_mat="yellow_terminal")  # 10 MHz REF
    _rotary_encoder(b, 0.106, 0.042, fz + 0.0014, radius=0.0155, depth=0.014, halo_mat="led_green")
    b.beveled_box("led_green", (0.156, 0.036, fz + 0.0032), (0.022, 0.012, 0.005), bevel=0.001)  # SIM RUN
    _usb_receptacle(b, 0.078, 0.114, fz + 0.0016, 0.015, 0.0065)
    b.cylinder("aluminum_brushed", (-0.194, 0.026, fz + 0.0020), 0.0055, 0.003, axis="z", segments=12)
    b.cylinder("led_green", (-0.194, 0.026, fz + 0.0036), 0.0036, 0.002, axis="z", segments=12)
    # Curved tubular brushed-stainless handles & side louvers.
    for side in (-1, 1):
        _tubular_handle(b, side * (w / 2 - 0.010), 0.030, h - 0.022, d / 2 + 0.004, radius=0.0050, reach=0.026)
        for i in range(5):
            b.box("cavity", (side * (w / 2 + 0.0006), 0.038 + i * 0.016, -0.02), (0.002, 0.006, 0.19))
    # Rear (-Z): compliance plate, 4 gold multi-antenna/jammer SMA ports, 10 MHz OCXO BNC, LAN, fan & IEC.
    rz = -d / 2
    b.decal(
        "gnss_rear_plate",
        textures.tex_rear_compliance_plate(
            "GNSS-SIM", "GPS/GAL/GLO/BDS L1/L2/L5", "100-240V~ 50/60Hz 120VA", "4×ANT SMA · OCXO · 1GbE"
        ),
        (0.124, 0.112, rz - 0.0010),
        0.136,
        0.040,
        face="-z",
        metallic=0.14,
        roughness=0.40,
    )
    _fan_grille(b, -0.128, body_cy, rz, 0.044, face=-1)
    for i in range(4):
        _vector_sma_port(b, -0.040 + i * 0.026, 0.096, rz, face=-1)
    _bnc_port(b, -0.026, 0.048, rz, face=-1)
    _vector_rj45(b, 0.024, 0.048, rz, face=-1)
    _iec_inlet(b, 0.132, 0.052, rz, face=-1)
    _chassis_screws(
        b,
        [(-0.198, 0.022, rz), (0.198, 0.022, rz), (-0.198, h - 0.018, rz), (0.198, h - 0.018, rz)],
        face="-z",
    )
    return b


def protocol_can_logger() -> Builder:
    """198 × 68 × 156 mm Vector GL2400 / Intrepid neoVI ION style rugged finned automotive multi-bus data logger."""
    b = Builder()
    w, h, d = 0.198, 0.048, 0.156
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - 0.018), 0.002, sz * (d / 2 - 0.018)), 0.008, 0.004, segments=12)
    body_h = h - 0.004
    body_cy = 0.004 + body_h / 2
    # Rugged matte-black anodized aluminum shell with machined side cooling fins, mounting flanges & brushed end plates.
    b.rounded_box("bezel_dark", (0, body_cy, 0), (w - 0.010, body_h, d - 0.008), 0.006, axis="z", corner_segs=6)
    for side in (-1, 1):
        for i in range(5):
            fy = 0.010 + i * 0.0075
            b.box("heatsink", (side * (w / 2 - 0.002), fy, 0), (0.006, 0.0032, d - 0.018))
        # Vehicle-trunk slotted mounting flange tabs along lower sides.
        for mz in (-0.046, 0.046):
            b.beveled_box("panel", (side * (w / 2 + 0.004), 0.007, mz), (0.014, 0.004, 0.022), bevel=0.0008)
            b.cylinder("cavity", (side * (w / 2 + 0.006), 0.0092, mz), 0.0028, 0.0012, segments=10)
    for sz in (-1, 1):
        b.rounded_box(
            "aluminum_brushed",
            (0, body_cy, sz * (d / 2 - 0.003)),
            (w - 0.012, body_h - 0.004, 0.006),
            0.005,
            axis="z",
        )
    # Crisp top faceplate silkscreen with 7 status LEDs & bus legends.
    b.decal(
        "can_logger_top",
        textures.tex_can_logger_top(),
        (0, h + 0.0005, 0),
        w - 0.022,
        d - 0.022,
        face="+y",
        metallic=0.14,
        roughness=0.38,
        emissive=0.18,
    )
    # Front (+Z): brushed port-legend silkscreen, dual DB9 CAN FD/LIN, shielded 100BASE-T1 RJ45 & stubby GNSS/LTE antennas!
    fz = d / 2
    b.decal(
        "can_logger_front",
        textures.tex_can_logger_front(),
        (0, body_cy, fz + 0.0005),
        w - 0.020,
        body_h - 0.010,
        face="+z",
        metallic=0.22,
        roughness=0.36,
    )
    _vector_db9(b, -0.064, body_cy - 0.003, fz + 0.0008, face=1, compact=True)
    _vector_db9(b, -0.016, body_cy - 0.003, fz + 0.0008, face=1, compact=True)
    _vector_rj45(b, 0.026, body_cy - 0.003, fz + 0.0008, face=1, compact=True)
    for ax in (0.058, 0.078):
        _vector_sma_port(b, ax, body_cy - 0.003, fz + 0.0008, face=1)
        # Articulated gold SMA elbow + compact stubby rubberized GNSS/4G LTE radome whip antenna!
        b.knurled_cylinder("gold", (ax, body_cy - 0.003, fz + 0.011), 0.0046, 0.006, axis="z", flutes=10, depth=0.0004)
        b.cylinder("rubber", (ax, body_cy + 0.015, fz + 0.013), 0.0042, 0.036, segments=12)
        b.sphere("rubber", (ax, body_cy + 0.033, fz + 0.013), 0.0042, lat_segs=6, lon_segs=12)
    _chassis_screws(
        b,
        [(-0.086, 0.011, fz), (0.086, 0.011, fz), (-0.086, h - 0.007, fz), (0.086, h - 0.007, fz)],
        face="+z",
        radius=0.0018,
    )
    # Rear (-Z): brushed CFast/SD card door with knurled thumbscrew, USB-C service port, Binder 9-36V power & screws.
    rz = -d / 2
    b.beveled_box("panel", (-0.044, body_cy, rz - 0.003), (0.068, 0.024, 0.006), bevel=0.001)
    b.knurled_cylinder("chrome", (-0.070, body_cy, rz - 0.008), 0.0046, 0.008, axis="z", flutes=10, depth=0.0005)
    _vector_usb_c(b, 0.016, body_cy, rz, face=-1)
    _vector_binder_port(b, 0.062, body_cy, rz, face=-1)
    _chassis_screws(
        b,
        [(-0.086, 0.011, rz), (0.086, 0.011, rz), (-0.086, h - 0.007, rz), (0.086, h - 0.007, rz)],
        face="-z",
        radius=0.0018,
    )
    return b


def high_voltage_dc_supply() -> Builder:
    """442 × 138 × 460 mm EA-PSB 10000 / Keysight RP7900 style 3U 1000V/30kW EV bidirectional HV DC supply."""
    b = Builder()
    w, h, d = 0.442, 0.138, 0.460
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - 0.036), 0.004, sz * (d / 2 - 0.044)), 0.014, 0.008, segments=14)
    body_h = h - 0.008
    body_cy = 0.008 + body_h / 2
    b.beveled_box("light_grey", (0, body_cy, -0.004), (w, body_h, d - 0.008), bevel=0.004)
    b.beveled_box("bezel_dark", (0, body_cy, d / 2 - 0.001), (w - 0.008, body_h - 0.008, 0.010), bevel=0.002)
    # Signature EV high-voltage safety orange top accent strip + 19-inch EIA rack ears & tubular carrying handles.
    fz = d / 2 + 0.0045
    b.box("bin_orange", (0, h - 0.009, fz + 0.0018), (w - 0.016, 0.007, 0.003))
    for side in (-1, 1):
        _rack_ear(b, side * (w / 2 + 0.010), body_cy, d / 2 - 0.005, body_h - 0.004)
        _tubular_handle(b, side * (w / 2 + 0.010), 0.028, h - 0.022, d / 2 - 0.001, radius=0.0050, reach=0.026)
    # Full front silkscreen fascia framing intake grille, EV bidirectional TFT & HV output controls.
    b.decal(
        "hv_dc_fascia",
        textures.tex_hv_dc_front_fascia(),
        (0, body_cy - 0.003, fz + 0.0004),
        w - 0.016,
        body_h - 0.018,
        face="+z",
        metallic=0.10,
        roughness=0.42,
    )
    # Left front cooling intake grille + center high-DPI 800V/30kW EV bidirectional TFT.
    for i in range(6):
        b.box("cavity", (-0.174, 0.026 + i * 0.0155, fz + 0.0014), (0.064, 0.0075, 0.003))
    b.box("cavity", (-0.018, body_cy - 0.004, fz + 0.0012), (0.214, 0.090, 0.003))
    b.decal(
        "hv_dc_screen",
        textures.tex_hv_dc_supply_screen(),
        (-0.018, body_cy - 0.004, fz + 0.0032),
        0.206,
        0.084,
        face="+z",
        metallic=0.05,
        roughness=0.20,
        emissive=0.52,
    )
    # Right control deck: dual knurled V/I encoders, orange HV OUT ON key, amber HV beacon LED, interlock key & USB.
    _rotary_encoder(b, 0.122, 0.086, fz + 0.0014, radius=0.0145, depth=0.014, halo_mat="led_amber")
    _rotary_encoder(b, 0.170, 0.086, fz + 0.0014, radius=0.0145, depth=0.014, halo_mat="led_cyan")
    b.beveled_box("bin_orange", (0.124, 0.044, fz + 0.0032), (0.032, 0.015, 0.006), bevel=0.0015)  # HV OUT ON
    b.cylinder("led_amber", (0.101, 0.044, fz + 0.0035), 0.0038, 0.003, axis="z", segments=12)  # HV LIVE beacon
    b.cylinder("chrome", (0.172, 0.044, fz + 0.006), 0.009, 0.010, axis="z", segments=16)  # HV interlock key switch
    b.beveled_box("bezel_dark", (0.172, 0.044, fz + 0.014), (0.0036, 0.013, 0.010), bevel=0.0008)
    _usb_receptacle(b, 0.124, 0.022, fz + 0.0014, 0.015, 0.0065)
    # Rear (-Z): twin fans, orange HV 1000V copper busbar block + smoked polycarbonate flip guard + warning plate + 3P AC.
    rz = -d / 2
    _fan_grille(b, -0.156, body_cy, rz, 0.042, face=-1)
    _fan_grille(b, -0.056, body_cy, rz, 0.042, face=-1)
    # Orange HV 1000V DC busbar shroud with heavy exposed copper + / - busbars, M8 hex bolts & hinged smoked flip guard!
    b.beveled_box("bin_orange", (0.052, 0.086, rz - 0.012), (0.078, 0.064, 0.024), bevel=0.003)
    b.box("cavity", (0.052, 0.086, rz - 0.0242), (0.064, 0.050, 0.002))
    for bx in (0.036, 0.068):
        b.box("copper", (bx, 0.086, rz - 0.022), (0.017, 0.036, 0.016))
        b.cylinder("chrome", (bx, 0.086, rz - 0.031), 0.0058, 0.005, axis="z", segments=6)
    b.box("smoked_glass", (0.052, 0.086, rz - 0.036), (0.082, 0.066, 0.004))  # hinged polycarbonate HV flip guard
    b.cylinder("chrome", (0.052, 0.119, rz - 0.032), 0.0028, 0.076, axis="x", segments=10)  # top guard hinge pin
    _vector_db9(b, 0.036, 0.032, rz, face=-1, compact=True)  # CAN / HV interlock
    _vector_rj45(b, 0.074, 0.032, rz, face=-1, compact=True)
    # High-contrast EV 1000V DC danger & torque specification plate above 3-phase 400V power gland.
    b.decal(
        "hv_dc_rear_warning",
        textures.tex_hv_dc_rear_warning(),
        (0.154, 0.104, rz - 0.0010),
        0.104,
        0.056,
        face="-z",
        metallic=0.14,
        roughness=0.38,
    )
    b.cylinder("bezel_dark", (0.154, 0.044, rz - 0.012), 0.020, 0.024, axis="z", segments=20)
    b.cylinder("red_safety", (0.154, 0.044, rz - 0.025), 0.016, 0.006, axis="z", segments=20)
    _chassis_screws(
        b,
        [(-0.206, 0.022, rz), (0.206, 0.022, rz), (-0.206, h - 0.018, rz), (0.206, h - 0.018, rz)],
        face="-z",
    )
    return b


def benchtop_vibrating_shaker() -> Builder:
    """248 × 292 × 230 mm Brüel & Kjær / TIRA / Labworks style trunnion-mounted electrodynamic vibration shaker."""
    b = Builder()
    w, d = 0.248, 0.220
    # 4 heavy elastomer vibration-isolation foot mounts strictly on y = 0.
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - 0.026), 0.008, sz * (d / 2 - 0.026)), 0.018, 0.016, segments=18)
    # Heavy cast-aluminum & dark-blue trunnion base plinth (y = 0.016..0.070) + corner anchor bolts.
    b.beveled_box("cast_aluminum", (0, 0.043, 0), (w, 0.054, d), bevel=0.006)
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("chrome", (sx * (w / 2 - 0.020), 0.0715, sz * (d / 2 - 0.020)), 0.005, 0.003, segments=6)
    # Front angled drive telemetry panel mounted on base plinth (+Z).
    b.rotated_box("bezel_dark", (0, 0.044, d / 2 + 0.002), (0.156, 0.048, 0.010), rx=-0.22)
    b.decal(
        "shaker_panel",
        textures.tex_vibration_shaker_panel(),
        (0, 0.045, d / 2 + 0.0082),
        0.146,
        0.040,
        face="+z",
        rx=-0.22,
        metallic=0.06,
        roughness=0.28,
        emissive=0.44,
    )
    # Twin side cast trunnion uprights + machined tilt-angle scale discs + knurled rubber tilt-locking handwheels.
    for side in (-1, 1):
        b.beveled_box("cast_aluminum", (side * 0.104, 0.128, 0), (0.028, 0.124, 0.088), bevel=0.004)
        b.cylinder(
            "stainless_brushed", (side * 0.119, 0.162, 0), 0.024, 0.004, axis="x", segments=22
        )  # tilt scale disc
        b.cylinder("chrome", (side * 0.125, 0.162, 0), 0.014, 0.016, axis="x", segments=18)
        b.knurled_cylinder("rubber", (side * 0.139, 0.162, 0), 0.022, 0.014, axis="x", flutes=18, depth=0.0012)
        b.cylinder("chrome", (side * 0.147, 0.162, 0), 0.008, 0.003, axis="x", segments=12)
    # Cylindrical electrodynamic shaker magnetic body suspended in trunnion (y = 0.074..0.242).
    b.cylinder("dark_blue", (0, 0.158, 0), 0.078, 0.168, segments=32)
    # 7 machined brushed-aluminum external cooling fin rings around shaker drum + lower cooling slots.
    for i in range(7):
        b.cylinder("aluminum_brushed", (0, 0.094 + i * 0.020, 0), 0.084, 0.006, segments=32)
    for k in range(6):
        ang = k * math.pi / 3
        b.rotated_box("cavity", (0.077 * math.cos(ang), 0.082, 0.077 * math.sin(ang)), (0.004, 0.010, 0.016), ry=-ang)
    # Upper cast flexure housing + corrugated black rubber dust-seal bellows + stainless armature head table!
    b.frustum("cast_aluminum", (0, 0.245, 0), 0.074, 0.062, 0.008, axis="y", segments=28)
    for b_idx, (by, br) in enumerate(((0.250, 0.060), (0.2535, 0.055), (0.257, 0.059), (0.260, 0.054))):
        b.cylinder("rubber", (0, by, 0), br, 0.0036, segments=26)
    b.cylinder("stainless_brushed", (0, 0.265, 0), 0.054, 0.010, segments=28)
    # 8 tapped M6 fixture mounting holes around perimeter of armature table.
    for i in range(8):
        ang = i * math.pi / 4
        b.cylinder("cavity", (0.038 * math.cos(ang), 0.2705, 0.038 * math.sin(ang)), 0.0032, 0.0015, segments=10)
    # Gold-anodized triaxial accelerometer DUT cube bolted to armature center + swept coaxial IEPE cable pigtail!
    b.beveled_box("gold", (0, 0.283, 0), (0.026, 0.026, 0.026), bevel=0.002)
    b.cylinder("chrome", (0.018, 0.283, 0), 0.0045, 0.012, axis="x", segments=12)
    coax_pts: list[Vec] = [
        (0.023, 0.283, 0.0),
        (0.044, 0.282, -0.006),
        (0.062, 0.268, -0.020),
        (0.072, 0.244, -0.034),
        (0.068, 0.222, -0.042),
    ]
    b.tube("bezel_dark", coax_pts, 0.0022, segments=8)
    # Rear (-Z): curved 90-degree forced-air cooling blower elbow, compliance plate & drive-coil Speakon connector.
    blower_pts: list[Vec] = [
        (0.0, 0.146, -0.072),
        (0.0, 0.146, -0.098),
        (0.0, 0.136, -0.112),
        (0.0, 0.116, -0.118),
        (0.0, 0.092, -0.118),
    ]
    b.tube("bezel_dark", blower_pts, 0.026, segments=18)
    b.cylinder("stainless_brushed", (0.0, 0.146, -0.084), 0.029, 0.006, axis="z", segments=20)  # hose clamp ring
    rz = -d / 2
    b.decal(
        "shaker_rear_plate",
        textures.tex_rear_compliance_plate(
            "SHAKER-500N", "5 Hz – 6.5 kHz · 500 N pk", "DRIVE COIL: 32 Arms MAX", "COOLING DUCT · DRIVE OUT"
        ),
        (-0.036, 0.043, rz - 0.0010),
        0.132,
        0.038,
        face="-z",
        metallic=0.14,
        roughness=0.40,
    )
    _vector_binder_port(b, 0.076, 0.044, rz, face=-1)
    return b


def pxie_modular_chassis() -> Builder:
    """442 × 182 × 410 mm NI PXIe-1085 style 4U 8-slot modular PXIe HIL instrumentation chassis."""
    b = Builder()
    w, h, d = 0.442, 0.182, 0.410
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - 0.036), 0.004, sz * (d / 2 - 0.044)), 0.014, 0.008, segments=14)
    body_h = h - 0.008
    body_cy = 0.008 + body_h / 2
    b.beveled_box("panel", (0, body_cy, -0.004), (w, body_h, d - 0.008), bevel=0.004)
    # 19-inch EIA slotted rack ears & curved tubular brushed-stainless side handles.
    for side in (-1, 1):
        _rack_ear(b, side * (w / 2 + 0.010), body_cy, d / 2 - 0.005, body_h - 0.004)
        _tubular_handle(b, side * (w / 2 + 0.010), 0.030, h - 0.022, d / 2 - 0.001, radius=0.0050, reach=0.026)
    fz = d / 2 + 0.001
    # Top chassis header silkscreen strip (`PXIe-1085 · 1: CTRL .. 8: MUX`) + power button LED ring.
    b.box("bezel_dark", (0, h - 0.018, fz), (w - 0.008, 0.030, 0.006))
    b.decal(
        "pxie_header",
        textures.tex_pxie_chassis_header(),
        (0, h - 0.018, fz + 0.0036),
        w - 0.014,
        0.026,
        face="+z",
        metallic=0.14,
        roughness=0.36,
        emissive=0.22,
    )
    b.cylinder("aluminum_brushed", (-0.204, h - 0.018, fz + 0.0045), 0.0055, 0.0025, axis="z", segments=12)
    b.cylinder("led_green", (-0.204, h - 0.018, fz + 0.0062), 0.0034, 0.0018, axis="z", segments=10)
    # Lower front cooling air-intake vent slots under the 8 PXIe blades.
    for v_idx in range(10):
        b.box("cavity", (-0.180 + v_idx * 0.040, 0.011, fz + 0.0025), (0.028, 0.0045, 0.002))
    # 8 individual 3U vertical brushed-aluminum PXIe instrument blades filling slots 1..8 + composite silkscreen!
    blade_h = 0.130
    blade_cy = 0.019 + blade_h / 2
    slot_w = 0.051
    for i in range(8):
        bx = -0.1785 + i * slot_w
        mat = "steel" if i == 0 else "aluminum_brushed"
        b.box(mat, (bx, blade_cy, fz + 0.003), (slot_w - 0.0035, blade_h, 0.007))
    # Composite 8-blade vertical silkscreen (`PXIe-8881` .. `PXIe-2567`) cleanly over the 8 blade faces!
    b.decal(
        "pxie_blades_silk",
        textures.tex_pxie_blades_fascia(),
        (0.0, blade_cy, fz + 0.0070),
        8 * slot_w - 0.004,
        blade_h - 0.003,
        face="+z",
        metallic=0.26,
        roughness=0.36,
    )
    for i in range(8):
        bx = -0.1785 + i * slot_w
        # Top retaining thumbscrew, status LED & bottom blue/charcoal injector/ejector latch handle.
        b.cylinder("chrome", (bx, blade_cy + blade_h / 2 - 0.007, fz + 0.010), 0.0035, 0.006, axis="z", segments=8)
        b.box("dark_blue" if i == 0 else "bezel_dark", (bx, 0.025, fz + 0.012), (0.024, 0.009, 0.010))
        b.box("led_green", (bx - 0.014, blade_cy + blade_h / 2 - 0.007, fz + 0.0080), (0.004, 0.004, 0.002))
        if i == 0:
            # Slot 1: Embedded Xeon controller (dual RJ45, dual USB).
            _vector_rj45(b, bx, 0.118, fz + 0.0074, face=1, compact=True)
            _vector_rj45(b, bx, 0.096, fz + 0.0074, face=1, compact=True)
            _usb_receptacle(b, bx, 0.072, fz + 0.0074, 0.014, 0.006)
            _usb_receptacle(b, bx, 0.056, fz + 0.0074, 0.014, 0.006)
        elif i in (1, 2):
            # Slots 2 & 3: High-speed 4-channel digitizer / scope blades (compact 50-ohm BNCs for tight GLB budget).
            for k, rmat in enumerate(("yellow_terminal", "led_cyan", "green_terminal", "red_terminal")):
                _bnc_port(b, bx, 0.046 + k * 0.023, fz + 0.0074, face=1, ring_mat=rmat, compact=True)
        elif i == 3:
            # Slot 4: Vector RF transceiver blade (4 vertical gold SMA ports).
            for k in range(4):
                _vector_sma_port(b, bx, 0.046 + k * 0.023, fz + 0.0074, face=1)
        elif i == 4:
            # Slot 5: Dual-port automotive CAN FD blade (2 DB9 ports).
            _vector_db9(b, bx, 0.106, fz + 0.0074, face=1, compact=True)
            _vector_db9(b, bx, 0.062, fz + 0.0074, face=1, compact=True)
        elif i == 5:
            # Slot 6: High-density Digital I/O blade (vertical shrouded VHDC header + amber LED).
            b.rounded_box("bezel_dark", (bx, 0.084, fz + 0.010), (0.018, 0.074, 0.008), 0.002, axis="z")
            b.box("cavity", (bx, 0.084, fz + 0.0142), (0.011, 0.064, 0.0016))
            b.box("led_amber", (bx + 0.012, blade_cy + blade_h / 2 - 0.007, fz + 0.0080), (0.004, 0.004, 0.002))
        else:
            # Slots 7 & 8: Fault-insertion relay & matrix switch blades with vertical green Phoenix blocks.
            for py in (0.058, 0.106):
                b.box("phoenix_green", (bx, py, fz + 0.011), (0.018, 0.036, 0.010))
                for p in range(4):
                    b.cylinder(
                        "chrome", (bx, py - 0.012 + p * 0.008, fz + 0.0165), 0.0018, 0.0014, axis="z", segments=8
                    )
    # Rear (-Z): triple 80 mm cooling fan grilles, compliance nameplate, 10 MHz REF BNC & heavy IEC mains inlet.
    rz = -d / 2
    for fx in (-0.136, -0.026, 0.084):
        _fan_grille(b, fx, body_cy + 0.018, rz, 0.040, face=-1, compact=True)
    b.decal(
        "pxie_rear_plate",
        textures.tex_rear_compliance_plate(
            "HIL-8S", "8-SLOT 24 GB/s GEN3", "100-240V~ 50/60Hz 1200W", "3×FAN · 10MHz REF · AC"
        ),
        (-0.026, 0.034, rz - 0.0010),
        0.148,
        0.036,
        face="-z",
        metallic=0.14,
        roughness=0.40,
    )
    _bnc_port(b, 0.168, 0.126, rz, face=-1, compact=True)
    _iec_inlet(b, 0.168, 0.052, rz, face=-1)
    _chassis_screws(
        b,
        [(-0.204, 0.022, rz), (0.204, 0.022, rz), (-0.204, h - 0.018, rz), (0.204, h - 0.018, rz)],
        face="-z",
    )
    return b


def pcb_milling_router() -> Builder:
    """440 × 320 × 410 mm LPKF ProtoMat S104 style enclosed benchtop CNC PCB prototyping mill."""
    b = Builder()
    w, d = 0.440, 0.410
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - 0.038), 0.006, sz * (d / 2 - 0.042)), 0.016, 0.012, segments=16)
    # Sturdy lower CNC bed plinth (y = 0.012..0.094).
    base_top = 0.094
    b.beveled_box("panel", (0, 0.053, 0), (w, 0.082, d), bevel=0.005)
    b.box("bezel_dark", (0, 0.020, d / 2 + 0.001), (w - 0.020, 0.014, 0.004))
    # Front-right angled touchscreen & emergency-stop safety mushroom button on lower plinth.
    b.rotated_box("bezel_dark", (0.092, 0.056, d / 2 + 0.006), (0.146, 0.068, 0.012), rx=-0.24)
    b.decal(
        "pcb_mill_screen",
        textures.tex_pcb_mill_screen(),
        (0.092, 0.058, d / 2 + 0.0132),
        0.136,
        0.060,
        face="+z",
        rx=-0.24,
        metallic=0.05,
        roughness=0.22,
        emissive=0.52,
    )
    b.cylinder("yellow_safety", (-0.156, 0.056, d / 2 + 0.004), 0.018, 0.006, axis="z", segments=22)
    b.cylinder("red_safety", (-0.156, 0.056, d / 2 + 0.012), 0.011, 0.012, axis="z", segments=20)
    b.sphere("red_safety", (-0.156, 0.056, d / 2 + 0.018), 0.016, lat_segs=10, lon_segs=20)  # E-stop mushroom
    b.cylinder("aluminum_brushed", (-0.104, 0.056, d / 2 + 0.004), 0.013, 0.004, axis="z", segments=18)
    b.cylinder("led_green", (-0.104, 0.056, d / 2 + 0.008), 0.010, 0.009, axis="z", segments=18)
    # Upper white enclosure side/rear structural frame (y = 0.094..0.312) leaving front & top clear for hood.
    hood_h = 0.214
    hood_cy = base_top + hood_h / 2
    b.beveled_box("white_enclosure", (0, hood_cy, -d / 2 + 0.036), (w, hood_h, 0.072), bevel=0.005)  # rear tower
    for side in (-1, 1):
        b.beveled_box(
            "white_enclosure",
            (side * (w / 2 - 0.016), base_top + 0.056, 0.020),
            (0.032, 0.112, d - 0.080),
            bevel=0.003,
        )
    # --- Detailed Interior CNC PCB Milling Workspace ---
    # Perforated vacuum bed + clamped copper-clad FR4 PCB blank with milled isolation channels & gold fiducials!
    b.beveled_box("bezel_dark", (0, base_top + 0.008, 0.022), (0.310, 0.016, 0.248), bevel=0.002)
    b.beveled_box("copper", (-0.014, base_top + 0.019, 0.024), (0.196, 0.004, 0.156), bevel=0.001)
    for clx in (-0.120, 0.092):
        b.box("aluminum_brushed", (clx, base_top + 0.022, 0.024), (0.014, 0.006, 0.162))  # PCB hold-down clamps
    for tr in range(4):
        b.box("pcb_green", (-0.072 + tr * 0.036, base_top + 0.0216, 0.024), (0.006, 0.0012, 0.112))  # milled traces
    b.box("pcb_green", (-0.018, base_top + 0.0216, 0.024), (0.036, 0.0012, 0.036))  # QFP isolation square
    b.box("gold", (-0.018, base_top + 0.0222, 0.024), (0.024, 0.0010, 0.024))
    for fx, fz_fid in ((-0.092, -0.032), (0.066, -0.032), (-0.092, 0.080), (0.066, 0.080)):
        b.cylinder("gold", (fx, base_top + 0.0220, fz_fid), 0.0035, 0.0010, segments=10)  # optical fiducials
    # 10-position Automatic Tool Changer (ATC) magazine rack on right of bed with color-coded carbide micro-bits!
    b.beveled_box("bezel_dark", (0.130, base_top + 0.022, 0.024), (0.026, 0.016, 0.164), bevel=0.002)
    atc_colors = (
        "red_safety",
        "yellow_safety",
        "led_cyan",
        "green_terminal",
        "bin_orange",
        "red_safety",
        "yellow_safety",
        "led_cyan",
        "green_terminal",
        "accent",
    )
    for t_idx, col_mat in enumerate(atc_colors):
        tz = -0.048 + t_idx * 0.016
        b.cylinder("chrome", (0.130, base_top + 0.036, tz), 0.0022, 0.018, segments=8)
        b.cylinder(col_mat, (0.130, base_top + 0.038, tz), 0.0040, 0.0045, segments=10)
        b.frustum("gold", (0.130, base_top + 0.048, tz), 0.0020, 0.0005, 0.006, axis="y", segments=8)
    # Brushed-aluminum CNC X-axis gantry bridge riding on dual chrome Y rails.
    for side in (-1, 1):
        b.cylinder("chrome", (side * 0.172, base_top + 0.044, 0.020), 0.008, 0.270, axis="z", segments=14)
        b.beveled_box("aluminum_brushed", (side * 0.172, base_top + 0.104, 0.012), (0.024, 0.118, 0.046), bevel=0.002)
    b.beveled_box("aluminum_brushed", (0, base_top + 0.152, 0.012), (0.368, 0.036, 0.042), bevel=0.003)
    b.box("led_white", (0, base_top + 0.132, 0.012), (0.280, 0.005, 0.010))  # spindle worklight bar
    # High-speed 60,000 RPM stainless cylindrical spindle motor + optical fiducial camera + carbide endmill!
    b.beveled_box("bezel_dark", (-0.018, base_top + 0.136, 0.046), (0.062, 0.088, 0.036), bevel=0.003)
    b.cylinder("stainless_brushed", (-0.018, base_top + 0.118, 0.066), 0.021, 0.096, segments=24)
    b.cylinder("bezel_dark", (-0.018, base_top + 0.168, 0.066), 0.022, 0.014, segments=22)
    b.frustum("chrome", (-0.018, base_top + 0.058, 0.066), 0.007, 0.016, 0.024, axis="y", segments=20)
    b.frustum("gold", (-0.018, base_top + 0.036, 0.066), 0.0012, 0.004, 0.022, axis="y", segments=14)  # carbide bit
    # Optical fiducial alignment camera mounted beside the 60k RPM spindle.
    b.beveled_box("bezel_dark", (0.024, base_top + 0.112, 0.060), (0.020, 0.036, 0.022), bevel=0.002)
    b.cylinder("chrome", (0.024, base_top + 0.088, 0.060), 0.008, 0.014, segments=14)
    b.cylinder("led_cyan", (0.024, base_top + 0.080, 0.060), 0.009, 0.0025, segments=14)
    # Flexible curved black vacuum dust-extraction hose arching from spindle dust shoe to rear dust bulkhead!
    hose_pts: list[Vec] = []
    for k in range(16):
        t = k / 15.0
        hx = -0.018 * (1 - t) + (-0.118) * t - 0.022 * math.sin(math.pi * t)
        hy = (base_top + 0.072) * (1 - t) + 0.188 * t + 0.088 * math.sin(math.pi * t)
        hz = 0.044 * (1 - t) + (-d / 2 + 0.072) * t
        hose_pts.append((hx, hy, hz))
    b.tube("rubber", hose_pts, 0.0105, segments=10)
    # Translucent smoked-glass hinged acoustic safety hood + curved tubular chrome front lift bar.
    b.box("smoked_glass", (0, base_top + hood_h + 0.004, 0.036), (w - 0.016, 0.008, d - 0.076))
    b.box("smoked_glass", (0, hood_cy, d / 2 - 0.006), (w - 0.016, hood_h, 0.008))
    for side in (-1, 1):
        b.box("smoked_glass", (side * (w / 2 - 0.006), base_top + 0.160, 0.036), (0.008, 0.104, d - 0.076))
    hood_bar: list[Vec] = [
        (-0.096, base_top + 0.026, d / 2 - 0.002),
        (-0.096, base_top + 0.026, d / 2 + 0.018),
        (-0.084, base_top + 0.026, d / 2 + 0.026),
        (0.084, base_top + 0.026, d / 2 + 0.026),
        (0.096, base_top + 0.026, d / 2 + 0.018),
        (0.096, base_top + 0.026, d / 2 - 0.002),
    ]
    b.tube("chrome", hood_bar, 0.0058, segments=12, capped=False)
    for hx in (-0.096, 0.096):
        b.cylinder("bezel_dark", (hx, base_top + 0.026, d / 2 + 0.001), 0.009, 0.005, axis="z", segments=12)
    # Rear (-Z): compliance plate, vacuum dust extraction port, fan grille, USB-B, LAN & IEC mains inlet.
    rz = -d / 2
    b.decal(
        "pcb_mill_rear_plate",
        textures.tex_rear_compliance_plate(
            "PCB-MILL-60K", "60k RPM · 10-POS ATC", "100-240V~ 50/60Hz 450W", "VAC DUST · USB-B · LAN"
        ),
        (0.0, 0.264, rz - 0.0010),
        0.156,
        0.046,
        face="-z",
        metallic=0.14,
        roughness=0.40,
    )
    b.cylinder("bezel_dark", (-0.118, 0.188, rz - 0.018), 0.024, 0.036, axis="z", segments=20)
    b.cylinder("cavity", (-0.118, 0.188, rz - 0.036), 0.018, 0.002, axis="z", segments=18)
    _fan_grille(b, 0.098, 0.188, rz, 0.044, face=-1)
    _vector_usb_b(b, -0.022, 0.052, rz, face=-1)
    _vector_rj45(b, 0.022, 0.052, rz, face=-1)
    _iec_inlet(b, 0.124, 0.052, rz, face=-1)
    _chassis_screws(
        b,
        [(-0.200, 0.028, rz), (0.200, 0.028, rz), (-0.200, 0.292, rz), (0.200, 0.292, rz)],
        face="-z",
    )
    return b


def usb_pd_protocol_analyzer() -> Builder:
    """214 × 46 × 158 mm Teledyne LeCroy Voyager / Total Phase Beagle style USB-C PD 3.1 & USB4 analyzer."""
    b = Builder()
    w, h, d = 0.214, 0.046, 0.158
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - 0.018), 0.002, sz * (d / 2 - 0.018)), 0.008, 0.004, segments=12)
    body_h = h - 0.004
    body_cy = 0.004 + body_h / 2
    # Matte-charcoal anodized body with signature teal protective elastomer side bumper rails & cooling vents.
    b.rounded_box("bezel_dark", (0, body_cy, 0), (w - 0.010, body_h, d), 0.006, axis="z", corner_segs=6)
    for side in (-1, 1):
        b.rounded_box(
            "weller_teal",
            (side * (w / 2 - 0.003), body_cy, 0),
            (0.012, body_h + 0.003, d - 0.010),
            0.004,
            axis="x",
            corner_segs=6,
        )
        for v_idx in range(6):
            b.box("cavity", (side * (w / 2 + 0.0032), body_cy, -0.045 + v_idx * 0.018), (0.002, 0.018, 0.007))
    # Top high-DPI silkscreen & glowing VBUS/IBUS OLED display decal.
    b.decal(
        "usb_pd_top",
        textures.tex_usb_pd_analyzer_top(),
        (0, h + 0.0005, 0),
        w - 0.026,
        d - 0.018,
        face="+y",
        metallic=0.08,
        roughness=0.30,
        emissive=0.40,
    )
    # Front (+Z): full silkscreen legend, dual USB-C pass-through capture ports, recessed LED domes & trigger SMAs!
    fz = d / 2
    b.decal(
        "usb_pd_front",
        textures.tex_usb_pd_front(),
        (0, body_cy, fz + 0.0005),
        w - 0.026,
        body_h - 0.008,
        face="+z",
        metallic=0.10,
        roughness=0.38,
    )
    _vector_usb_c(b, -0.062, body_cy - 0.003, fz + 0.0008, face=1)
    b.sphere("led_green", (-0.062, body_cy + 0.007, fz + 0.0012), 0.0026, lat_segs=6, lon_segs=10)
    _vector_usb_c(b, -0.012, body_cy - 0.003, fz + 0.0008, face=1)
    b.sphere("led_cyan", (-0.012, body_cy + 0.007, fz + 0.0012), 0.0026, lat_segs=6, lon_segs=10)
    _vector_sma_port(b, 0.036, body_cy - 0.003, fz + 0.0008, face=1)
    b.sphere("led_amber", (0.052, body_cy + 0.007, fz + 0.0012), 0.0024, lat_segs=6, lon_segs=10)
    _vector_sma_port(b, 0.068, body_cy - 0.003, fz + 0.0008, face=1)
    _chassis_screws(
        b,
        [(-0.090, 0.010, fz), (0.090, 0.010, fz), (-0.090, h - 0.006, fz), (0.090, h - 0.006, fz)],
        face="+z",
        radius=0.0018,
    )
    # Rear (-Z): brushed inset bulkhead, USB-3 capture host uplink, Gigabit LAN, 12V DC barrel jack & exhaust vents.
    rz = -d / 2
    b.box("aluminum_brushed", (0, body_cy, rz - 0.0004), (w - 0.032, body_h - 0.010, 0.0012))
    _usb_receptacle(b, -0.056, body_cy, rz - 0.0008, 0.016, 0.007, face=-1)
    _vector_rj45(b, -0.012, body_cy, rz - 0.0008, face=-1, compact=True)
    b.cylinder("chrome", (0.032, body_cy, rz - 0.005), 0.0055, 0.008, axis="z", segments=14)
    b.cylinder("cavity", (0.032, body_cy, rz - 0.009), 0.0030, 0.0015, axis="z", segments=12)
    for i in range(4):
        b.box("cavity", (0.064 + i * 0.007, body_cy, rz - 0.0012), (0.003, 0.020, 0.002))
    _chassis_screws(
        b,
        [(-0.090, 0.010, rz), (0.090, 0.010, rz), (-0.090, h - 0.006, rz), (0.090, h - 0.006, rz)],
        face="-z",
        radius=0.0018,
    )
    return b


def lab_label_printer() -> Builder:
    """244 × 192 × 286 mm Brady BBP37 / Brother PT-P950NW style industrial benchtop lab cable & QR label printer."""
    b = Builder()
    w, d = 0.244, 0.280
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * (w / 2 - 0.026), 0.004, sz * (d / 2 - 0.028)), 0.011, 0.008, segments=14)
    # Industrial two-tone dark-blue lower chassis + white upper shroud.
    b.rounded_box("dark_blue", (0, 0.052, 0), (w, 0.088, d), 0.012, axis="y", corner_segs=7)
    # Upper rear media bay side walls + rear wall around an open translucent smoked-glass media window!
    b.beveled_box("white_enclosure", (0, 0.136, -d / 2 + 0.018), (w - 0.004, 0.084, 0.036), bevel=0.004)
    for side in (-1, 1):
        b.beveled_box(
            "white_enclosure", (side * (w / 2 - 0.016), 0.136, -0.012), (0.032, 0.084, d - 0.060), bevel=0.004
        )
    # Translucent side media-supply gauge window on right upper wall revealing yellow roll level.
    b.box("smoked_glass", (w / 2 + 0.0006, 0.136, -0.036), (0.003, 0.044, 0.016))
    # Loaded bright yellow heat-shrink wire-marker media roll & black thermal ribbon spindle visible inside bay!
    b.cylinder("yellow_safety", (0, 0.136, -0.036), 0.044, 0.140, axis="x", segments=28)
    b.cylinder("bezel_dark", (0, 0.136, -0.036), 0.016, 0.146, axis="x", segments=18)
    b.cylinder("rubber", (0, 0.150, 0.036), 0.018, 0.140, axis="x", segments=20)  # thermal transfer ribbon
    # Translucent smoked-glass curved/beveled hinged top media inspection cover.
    b.rounded_box("smoked_glass", (0, 0.184, -0.028), (w - 0.024, 0.014, 0.172), 0.008, axis="y")
    b.rounded_box("white_enclosure", (0, 0.184, -0.118), (w - 0.006, 0.018, 0.028), 0.006, axis="x")
    # Front upper slanted control console with crisp LCD preview & 4 tactile FEED / CUT / PRINT / MENU buttons.
    b.rotated_box("white_enclosure", (0, 0.146, 0.098), (w - 0.008, 0.084, 0.078), rx=-0.38)
    b.rotated_box("bezel_dark", (-0.016, 0.156, 0.128), (0.160, 0.072, 0.012), rx=-0.38)
    b.decal(
        "label_printer_screen",
        textures.tex_label_printer_screen(),
        (-0.016, 0.158, 0.1355),
        0.148,
        0.064,
        face="+z",
        rx=-0.38,
        metallic=0.05,
        roughness=0.22,
        emissive=0.48,
    )
    console_keys = (
        (0.082, 0.164, 0.125, "led_green"),
        (0.102, 0.164, 0.125, "led_cyan"),
        (0.082, 0.144, 0.133, "panel"),
        (0.102, 0.144, 0.133, "led_amber"),
    )
    for kx, ky, kz, kmat in console_keys:
        b.rotated_box(kmat, (kx, ky, kz), (0.014, 0.013, 0.006), rx=-0.38)
    # Front recessed horizontal label exit chute + dark rubber platen feed roller + printed QR heat-shrink wire tag!
    fz = d / 2
    b.box("cavity", (0, 0.068, fz + 0.001), (0.166, 0.016, 0.008))
    b.cylinder("rubber", (0, 0.064, fz - 0.001), 0.0055, 0.154, axis="x", segments=14)  # thermal platen roller
    b.box("chrome", (0, 0.075, fz + 0.003), (0.162, 0.003, 0.004))  # auto-cutter blade bar
    b.box("yellow_safety", (0, 0.066, fz + 0.018), (0.078, 0.003, 0.032))  # emerging printed cable label
    b.decal(
        "cable_label_tag",
        textures.tex_cable_label_tag(),
        (0, 0.0680, fz + 0.018),
        0.074,
        0.029,
        face="+y",
        metallic=0.04,
        roughness=0.44,
    )
    # Rear (-Z): compliance rating plate, USB-B, Gigabit LAN & IEC mains inlet.
    rz = -d / 2
    b.decal(
        "label_printer_rear_plate",
        textures.tex_rear_compliance_plate(
            "LABEL-300", "300 DPI THERMAL TRANSFER", "100-240V~ 50/60Hz 90W", "USB-B · 1GbE LAN · AC"
        ),
        (0.0, 0.136, rz - 0.0010),
        0.146,
        0.046,
        face="-z",
        metallic=0.14,
        roughness=0.40,
    )
    _vector_usb_b(b, -0.062, 0.052, rz, face=-1)
    _vector_rj45(b, -0.022, 0.052, rz, face=-1)
    _iec_inlet(b, 0.066, 0.052, rz, face=-1)
    _chassis_screws(
        b,
        [(-0.104, 0.024, rz), (0.104, 0.024, rz), (-0.104, 0.168, rz), (0.104, 0.168, rz)],
        face="-z",
    )
    if b.detail == "detail":
        _case_sides(b, w, 0.052, 0, 0.20)
    return b
