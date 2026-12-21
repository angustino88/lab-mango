"""Specific automotive and embedded lab hardware models."""

import math
from typing import Any

from .. import textures
from ..storage_spec import STORAGE_SPEC_SCHEMA_VERSION
from .builder import Builder, Vec, _drawer_tray, _hollow_carcass
from .core_models import (
    _cabinet_hinge,
    _case_sides,
    _decoupling_caps,
    _drawer_fittings,
    _equipment_plate,
    _flush_screw,
    _instrument_rear,
    _storage_card,
    _storage_hinge,
    _storage_space,
    rack_zone,
)
from .instrument_parts import _chassis_screws, _fan_grille
from .parts import U_PITCH, _rail_cage_nuts, _usb_receptacle

# --- Specific automotive & embedded lab hardware models ----------------------------------------------------


def vector_vn1630a() -> Builder:
    """132 × 42 × 106 mm Vector VN1630A CAN/LIN interface with rounded extrusion, red rubber collars & crisp faceplate."""
    b = Builder()
    w, h, d = 0.132, 0.042, 0.106
    collar_w, collar_h = w + 0.006, h + 0.004
    cy = collar_h / 2  # rubber collars rest flush on y = 0
    # Rounded matte-black extruded aluminum body.
    b.rounded_box("bezel_dark", (0, cy, 0), (w, h - 0.002, d), 0.0085, axis="z", corner_segs=7)
    # Signature Vector hollow crimson silicone protective collars (front +Z and rear -Z).
    for sz in (-1, 1):
        bz = sz * (d / 2 - 0.0075)
        b.rounded_collar("vector_red", (0, cy, bz), (collar_w, collar_h, 0.009), 0.004, 0.010, axis="z", corner_segs=7)
    top_y = cy + (h - 0.002) / 2 + 0.0005
    b.decal(
        "vn1630a_top",
        textures.tex_vn1630a_top(),
        (0, top_y, 0),
        w - 0.018,
        d - 0.025,
        face="+y",
        metallic=0.04,
        roughness=0.42,
    )
    # Front plate (+Z): matte black silkscreen (CH2/4, CH1/3, Sync) + detailed DB9 connectors & circular Sync port.
    fz = d / 2 + 0.0006
    b.decal(
        "vn1630a_front",
        textures.tex_vn1630a_front(),
        (0, cy, fz),
        w - 0.016,
        h - 0.010,
        face="+z",
        metallic=0.25,
        roughness=0.48,
    )
    # Recessed black corner screw plugs left/right.
    for sx in (-w / 2 + 0.007, w / 2 - 0.007):
        b.cylinder("rubber", (sx, cy - 0.002, fz + 0.001), 0.0038, 0.002, axis="z", segments=12)
    # Two detailed DB9 male connectors (CH2/4 & CH1/3) with metallic flange, dark shell, 9 gold pins & hex standoffs.
    for db_x in (-0.028, 0.014):
        b.rounded_box("aluminum_brushed", (db_x, cy - 0.004, fz + 0.0025), (0.031, 0.013, 0.004), 0.0025, axis="z")
        b.rounded_box("chrome", (db_x, cy - 0.004, fz + 0.0065), (0.022, 0.010, 0.006), 0.0022, axis="z")
        b.rounded_box("cavity", (db_x, cy - 0.004, fz + 0.0092), (0.018, 0.0072, 0.0016), 0.0015, axis="z")
        for p in range(5):
            b.cylinder(
                "gold", (db_x - 0.0068 + p * 0.0034, cy - 0.0024, fz + 0.0098), 0.0006, 0.0032, axis="z", segments=8
            )
        for p in range(4):
            b.cylinder(
                "gold", (db_x - 0.0051 + p * 0.0034, cy - 0.0056, fz + 0.0098), 0.0006, 0.0032, axis="z", segments=8
            )
        for stx in (-0.0175, 0.0175):
            b.cylinder("chrome", (db_x + stx, cy - 0.004, fz + 0.0055), 0.0032, 0.009, axis="z", segments=6)
            b.cylinder("cavity", (db_x + stx, cy - 0.004, fz + 0.010), 0.0014, 0.0015, axis="z", segments=8)
    # Circular push-pull metallic Sync connector on right.
    b.cylinder("aluminum_brushed", (0.047, cy - 0.004, fz + 0.0045), 0.0068, 0.008, axis="z", segments=16)
    b.cylinder("chrome", (0.047, cy - 0.004, fz + 0.0095), 0.0052, 0.007, axis="z", segments=16)
    b.cylinder("cavity", (0.047, cy - 0.004, fz + 0.0128), 0.0038, 0.0015, axis="z", segments=14)
    for ang in (0.0, 2.094, 4.189):
        b.cylinder(
            "gold",
            (0.047 + 0.0017 * math.cos(ang), cy - 0.004 + 0.0017 * math.sin(ang), fz + 0.0126),
            0.00055,
            0.0028,
            axis="z",
            segments=8,
        )
    # Rear face (-Z): USB-B host receptacle & auxiliary IO barrel.
    rz = -d / 2 - 0.0005
    b.box("chrome", (-0.022, cy, rz - 0.003), (0.014, 0.012, 0.006))
    b.box("cavity", (-0.022, cy, rz - 0.0058), (0.009, 0.008, 0.002))
    b.cylinder("chrome", (0.024, cy, rz - 0.0045), 0.0052, 0.009, axis="z")
    return b


def vector_vn5620() -> Builder:
    """170 × 45 × 154 mm Vector VN5620 Automotive Ethernet/CAN interface with rounded body, red collars & specs decal."""
    b = Builder()
    w, h, d = 0.170, 0.045, 0.154
    collar_w, collar_h = w + 0.006, h + 0.004
    cy = collar_h / 2
    # Matte-black rounded extruded aluminum enclosure.
    b.rounded_box("bezel_dark", (0, cy, 0), (w, h - 0.002, d), 0.0085, axis="z", corner_segs=7)
    # Signature Vector hollow crimson silicone bumper collars front and rear.
    for sz in (-1, 1):
        bz = sz * (d / 2 - 0.009)
        b.rounded_collar(
            "vector_red", (0, cy, bz), (collar_w, collar_h, 0.0095), 0.0042, 0.010, axis="z", corner_segs=7
        )
    top_y = cy + (h - 0.002) / 2 + 0.0005
    b.decal(
        "vn5620_top",
        textures.tex_vn5620_top(),
        (0, top_y, 0),
        w - 0.018,
        d - 0.028,
        face="+y",
        metallic=0.04,
        roughness=0.42,
    )
    # Front face (+Z): silkscreened matte black plate + 4 Automotive Ethernet cages + DB9 CAN 5/6 port.
    fz = d / 2 + 0.0006
    b.decal(
        "vn5620_front",
        textures.tex_vn5620_front(),
        (0, cy, fz),
        w - 0.016,
        h - 0.010,
        face="+z",
        metallic=0.25,
        roughness=0.48,
    )
    for i in range(4):
        px = -0.056 + i * 0.0235
        b.rounded_box("chrome", (px, cy - 0.004, fz + 0.004), (0.017, 0.015, 0.008), 0.0015, axis="z")
        b.box("cavity", (px, cy - 0.004, fz + 0.0076), (0.013, 0.011, 0.002))
        b.box("gold", (px, cy - 0.001, fz + 0.0072), (0.009, 0.002, 0.0015))
        b.box("led_green", (px - 0.0055, cy + 0.0048, fz + 0.0045), (0.0026, 0.002, 0.002))
    # DB9 CAN 5/6 connector on right of front face.
    db_x = 0.047
    b.rounded_box("aluminum_brushed", (db_x, cy - 0.004, fz + 0.0025), (0.030, 0.013, 0.004), 0.0025, axis="z")
    b.rounded_box("chrome", (db_x, cy - 0.004, fz + 0.0065), (0.022, 0.010, 0.006), 0.0022, axis="z")
    b.rounded_box("cavity", (db_x, cy - 0.004, fz + 0.0092), (0.018, 0.0072, 0.0016), 0.0015, axis="z")
    for p in range(5):
        b.cylinder("gold", (db_x - 0.0068 + p * 0.0034, cy - 0.0024, fz + 0.0098), 0.0006, 0.003, axis="z", segments=8)
    for stx in (-0.0175, 0.0175):
        b.cylinder("chrome", (db_x + stx, cy - 0.004, fz + 0.0055), 0.0032, 0.009, axis="z", segments=6)
    # Rear face (-Z): protruding circular knurled Sync & 12V Power connectors + USB-C host (matching top of photo).
    rz = -d / 2 - 0.0005
    for rx in (0.012, 0.034, 0.054):
        b.cylinder("aluminum_brushed", (rx, cy, rz - 0.006), 0.0062, 0.012, axis="z", segments=16)
        b.cylinder("chrome", (rx, cy, rz - 0.013), 0.0048, 0.006, axis="z", segments=16)
        b.cylinder("cavity", (rx, cy, rz - 0.016), 0.0032, 0.0015, axis="z", segments=12)
    b.rounded_box("chrome", (-0.044, cy, rz - 0.003), (0.014, 0.007, 0.006), 0.0025, axis="z")
    if b.detail == "detail":
        _case_sides(b, w, cy, 0, 0.098, grip=True)
    return b


def lauterbach_powerdebug() -> Builder:
    """110 × 29 × 215 mm Lauterbach TRACE32 PowerDebug with beveled pearl shell, 13-fin heatsink & dual trace headers."""
    b = Builder()
    w, h, d = 0.110, 0.029, 0.215
    # Low rubber pad feet at y = 0.
    for x in (-1, 1):
        for z in (-1, 1):
            b.cylinder("rubber", (x * (w / 2 - 0.014), 0.0015, z * (d / 2 - 0.018)), 0.0065, 0.003, segments=12)
    # Sleek beveled off-white modular enclosure matching Lauterbach industrial design.
    body_h = h - 0.003
    body_cy = 0.003 + body_h / 2
    b.beveled_box("lauterbach_white", (0, body_cy, 0), (w, body_h, d), bevel=0.0032)
    # Subtle molded side grip ribbing zones on left & right walls.
    for side in (-1, 1):
        for z_off in (-0.088, 0.002, 0.078):
            for i in range(4):
                b.box(
                    "light_grey",
                    (side * (w / 2 + 0.0003), body_cy, z_off + i * 0.0032),
                    (0.0008, body_h - 0.007, 0.0014),
                )
    # Crisp printed top deck decal (POWER/RUNNING/DEBUG LEDs, DBG/USB/5V diagram and A/B port labels).
    b.decal(
        "lauterbach_top",
        textures.tex_lauterbach_top(),
        (0, h + 0.0003, 0),
        w - 0.008,
        d - 0.008,
        face="+y",
        metallic=0.04,
        roughness=0.38,
    )
    # Signature centered matte-black extruded 13-fin aluminum heatsink with chamfered end walls.
    hs_w, hs_d = 0.078, 0.084
    b.beveled_box("bezel_dark", (0, h + 0.0025, 0.004), (hs_w, 0.0045, hs_d), bevel=0.0012)
    for i in range(13):
        fin_z = -0.036 + i * 0.0066
        b.beveled_box("bezel_dark", (0, h + 0.0082, fin_z), (hs_w, 0.0105, 0.0026), bevel=0.0006)
    # Rear-top (-Z) twin high-density black debug/trace docking headers (A & B) with dual pin rows & grey latches.
    for hz in (-0.064, -0.084):
        b.beveled_box("bezel_dark", (0, h + 0.0052, hz), (0.062, 0.0095, 0.0105), bevel=0.001)
        b.box("cavity", (0, h + 0.0088, hz), (0.052, 0.0035, 0.0055))
        for p in range(14):
            px = -0.023 + p * 0.0035
            for dz in (-0.0012, 0.0012):
                b.box("gold", (px, h + 0.0092, hz + dz), (0.0010, 0.0042, 0.0010))
        for lx in (-0.034, 0.034):
            b.beveled_box("panel", (lx, h + 0.0076, hz), (0.0062, 0.0135, 0.0125), bevel=0.001)
    # Front end (+Z): recessed faceplate with blue USB 3.0 Type-B receptacle, black DC 5V barrel jack & reset pinhole.
    fz = d / 2 + 0.0003
    b.box("light_grey", (0, body_cy, fz), (w - 0.014, body_h - 0.008, 0.0015))
    # Blue USB 3.0 Type-B port (tall double-deck square profile).
    b.box("chrome", (-0.008, body_cy, fz + 0.0018), (0.014, 0.0155, 0.0035))
    b.box("usb_blue", (-0.008, body_cy, fz + 0.0034), (0.0105, 0.012, 0.0018))
    b.box("cavity", (-0.008, body_cy - 0.001, fz + 0.0044), (0.007, 0.0075, 0.001))
    # Black 5V DC barrel power jack.
    b.box("bezel_dark", (0.013, body_cy, fz + 0.0018), (0.0115, 0.013, 0.0035))
    b.cylinder("cavity", (0.013, body_cy, fz + 0.0036), 0.0040, 0.0018, axis="z", segments=14)
    b.cylinder("chrome", (0.013, body_cy, fz + 0.0036), 0.0014, 0.0024, axis="z", segments=10)
    # Tiny recessed debug reset pinhole left of USB.
    b.cylinder("cavity", (-0.028, body_cy, fz + 0.001), 0.0022, 0.0015, axis="z", segments=10)
    if b.detail == "detail":
        _case_sides(b, w, body_cy, 0, 0.15)
    return b


def raspberry_pi() -> Builder:
    """85 × 22 × 56 mm Raspberry Pi 5 SBC with rounded textured PCB, 40-pin GPIO, RF shield & stacked USB/RJ45."""
    b = Builder()
    w, d = 0.085, 0.056
    pcb_y = 0.005
    # 4 brass corner standoffs resting on y = 0.
    for x in (-1, 1):
        for z in (-1, 1):
            b.cylinder("gold", (x * (w / 2 - 0.0055), 0.002, z * (d / 2 - 0.0055)), 0.0028, 0.004, segments=12)
    # Rounded-corner green PCB + rich trace/silkscreen top decal.
    b.rounded_box("pcb_green", (0, pcb_y, 0), (w, 0.002, d), 0.0038, axis="y", corner_segs=6)
    b.decal(
        "rpi_pcb",
        textures.tex_raspberry_pi_pcb(),
        (0, pcb_y + 0.0012, 0),
        w - 0.004,
        d - 0.004,
        face="+y",
        metallic=0.14,
        roughness=0.42,
    )
    # Full 2x20 (40-pin) GPIO header along rear edge (-Z).
    b.box("bezel_dark", (-0.007, pcb_y + 0.0024, -d / 2 + 0.0045), (0.051, 0.0028, 0.0052))
    for i in range(20):
        px = -0.031 + i * 0.00254
        for pz in (-d / 2 + 0.0032, -d / 2 + 0.0058):
            b.box("gold", (px, pcb_y + 0.0062, pz), (0.00075, 0.0068, 0.00075))
    # Brushed metallic Broadcom SoC heatspreader + LPDDR4X BGA + RP1 I/O controller + stamped Wi-Fi RF shield.
    b.beveled_box("chrome", (-0.008, pcb_y + 0.0028, 0.001), (0.016, 0.0032, 0.016), bevel=0.0007)
    b.box("chip_black", (0.009, pcb_y + 0.0022, 0.002), (0.011, 0.0022, 0.014))
    b.box("chip_black", (0.011, pcb_y + 0.0020, -0.012), (0.009, 0.0018, 0.009))  # RP1 chip
    b.beveled_box("aluminum_brushed", (-0.029, pcb_y + 0.0028, -0.005), (0.013, 0.0032, 0.011), bevel=0.0006)
    # Right edge (+X): Gigabit RJ45 jack + stacked USB 3.0 (blue tongues) & USB 2.0 (black) metallic cages.
    b.beveled_box("aluminum_brushed", (w / 2 - 0.0085, pcb_y + 0.008, -0.0165), (0.021, 0.014, 0.016), bevel=0.0008)
    b.box("cavity", (w / 2 + 0.0018, pcb_y + 0.0078, -0.0165), (0.0018, 0.010, 0.012))
    b.box("gold", (w / 2 + 0.0014, pcb_y + 0.011, -0.0165), (0.0015, 0.0018, 0.008))
    b.box("led_green", (w / 2 + 0.0018, pcb_y + 0.0135, -0.0205), (0.0015, 0.002, 0.0025))
    b.box("led_amber", (w / 2 + 0.0018, pcb_y + 0.0135, -0.0125), (0.0015, 0.002, 0.0025))
    for uz, mat in ((0.0025, "usb_blue"), (0.019, "chip_black")):
        b.beveled_box("chrome", (w / 2 - 0.0065, pcb_y + 0.0085, uz), (0.017, 0.015, 0.0135), bevel=0.0008)
        for uy in (pcb_y + 0.0052, pcb_y + 0.0122):
            b.box("cavity", (w / 2 + 0.0016, uy, uz), (0.0018, 0.0048, 0.0112))
            b.box(mat, (w / 2 + 0.0019, uy + 0.0008, uz), (0.0016, 0.0016, 0.0098))
    # Front edge (+Z): USB-C power port, dual micro-HDMI metallic cages, 3.5 mm jack & CSI/DSI latches.
    b.rounded_box("chrome", (-0.030, pcb_y + 0.0032, d / 2 - 0.0025), (0.009, 0.0038, 0.0075), 0.0014, axis="z")
    b.box("cavity", (-0.030, pcb_y + 0.0032, d / 2 + 0.0013), (0.0068, 0.0022, 0.001))
    for hx in (-0.015, -0.002):
        b.box("chrome", (hx, pcb_y + 0.0029, d / 2 - 0.0025), (0.007, 0.0034, 0.007))
        b.box("cavity", (hx, pcb_y + 0.0029, d / 2 + 0.0011), (0.0054, 0.002, 0.001))
    b.cylinder("bezel_dark", (0.012, pcb_y + 0.0042, d / 2 - 0.002), 0.0032, 0.009, axis="z", segments=14)
    b.cylinder("chrome", (0.012, pcb_y + 0.0042, d / 2 + 0.0026), 0.0022, 0.0012, axis="z", segments=12)
    # Dual MIPI CSI/DSI ribbon connectors (white body + black bail) + PCIe FFC connector on left.
    b.box("white_enclosure", (-0.037, pcb_y + 0.0032, 0.002), (0.0032, 0.005, 0.022))
    b.box("bezel_dark", (-0.037, pcb_y + 0.0058, 0.002), (0.0036, 0.0014, 0.023))
    b.box("white_enclosure", (0.004, pcb_y + 0.0032, 0.016), (0.022, 0.005, 0.0032))
    b.box("bezel_dark", (0.004, pcb_y + 0.0058, 0.016), (0.023, 0.0014, 0.0036))
    if b.detail == "detail":
        _decoupling_caps(b, -0.005, 0.0062, 0.012, 10)
    return b


def rigol_dp831() -> Builder:
    """239 × 157 × 418 mm Rigol DP831 triple-output programmable DC power supply with TFT decal & binding posts."""
    b = Builder()
    w, h, d = 0.239, 0.157, 0.418
    for x in (-1, 1):
        for z in (-1, 1):
            b.rounded_box(
                "rubber", (x * (w / 2 - 0.026), 0.006, z * (d / 2 - 0.040)), (0.028, 0.012, 0.038), 0.004, axis="y"
            )
    body_h = h - 0.012
    body_cy = 0.012 + body_h / 2
    # Rounded powder-coated light-grey main enclosure + molded dark-grey front protective bumper collar.
    b.rounded_box("light_grey", (0, body_cy, -0.004), (w, body_h, d - 0.008), 0.011, axis="z", corner_segs=6)
    b.rounded_collar(
        "panel", (0, body_cy, d / 2 - 0.004), (w + 0.006, body_h + 0.006, 0.022), 0.008, 0.013, axis="z", corner_segs=6
    )
    b.rounded_box("bezel_dark", (0, body_cy, d / 2 - 0.001), (w - 0.006, body_h - 0.006, 0.012), 0.008, axis="z")
    fz = d / 2 + 0.0055
    # Crisp printed Rigol DP831 front panel + 3-channel backlit TFT display decal.
    b.decal(
        "rigol_dp831_front",
        textures.tex_rigol_dp831_front(),
        (0, body_cy, fz),
        w - 0.010,
        body_h - 0.010,
        face="+z",
        metallic=0.08,
        roughness=0.40,
        emissive=0.38,
    )
    # Tactile 3D rotary encoder dial aligned with the ADJUST ring on the front decal.
    b.cylinder("rubber", (0.034, body_cy + 0.022, fz + 0.008), 0.014, 0.016, axis="z", segments=20)
    b.cylinder("aluminum_brushed", (0.034, body_cy + 0.022, fz + 0.0165), 0.0105, 0.003, axis="z", segments=20)
    # 3D physical softkeys & numeric keypad micro-caps subtly raised off the bezel.
    b.box("led_green", (-0.094, 0.032, fz + 0.003), (0.014, 0.012, 0.005))  # mains power switch
    b.box("chrome", (-0.072, 0.032, fz + 0.002), (0.011, 0.0055, 0.003))  # front USB host
    # 6 realistic 4mm banana binding posts (CH1 +8V/-, GND, CH2 +30V/-, CH3 -30V) with hex collar & gold core.
    posts = (
        (-0.044, "yellow_terminal"),
        (-0.022, "rubber"),
        (0.002, "green_terminal"),
        (0.028, "red_terminal"),
        (0.050, "rubber"),
        (0.078, "accent"),
    )
    for px, mat in posts:
        b.cylinder("aluminum_brushed", (px, 0.032, fz + 0.002), 0.0082, 0.004, axis="z", segments=12)
        b.cylinder(mat, (px, 0.032, fz + 0.0105), 0.0072, 0.015, axis="z", segments=16)
        b.cylinder("gold", (px, 0.032, fz + 0.0185), 0.0036, 0.0025, axis="z", segments=12)
        b.cylinder("cavity", (px, 0.032, fz + 0.0198), 0.0022, 0.001, axis="z", segments=10)
    # Side cooling louver slots & rear fan/IEC socket.
    for side in (-1, 1):
        for i in range(6):
            b.box("cavity", (side * (w / 2 + 0.0005), 0.044 + i * 0.015, -0.01), (0.002, 0.0055, 0.19))
    b.cylinder("cavity", (-0.045, body_cy, -d / 2 - 0.001), 0.038, 0.004, axis="z")
    b.box("bezel_dark", (0.055, body_cy - 0.015, -d / 2 - 0.002), (0.032, 0.024, 0.004))
    return b


def toellner_toe8952() -> Builder:
    """320 × 104 × 340 mm Toellner TOE 8952 precision German lab DC power supply with dual LED meters & safety jacks."""
    b = Builder()
    w, h, d = 0.320, 0.104, 0.340
    for x in (-1, 1):
        for z in (-1, 1):
            b.rounded_box(
                "rubber", (x * (w / 2 - 0.028), 0.005, z * (d / 2 - 0.035)), (0.026, 0.010, 0.032), 0.004, axis="y"
            )
    body_h = h - 0.010
    body_cy = 0.010 + body_h / 2
    # Classic German light-grey rounded aluminum housing with metallic front rim.
    b.rounded_box("light_grey", (0, body_cy, -0.003), (w, body_h, d - 0.006), 0.008, axis="z", corner_segs=6)
    b.rounded_box("aluminum_brushed", (0, body_cy, d / 2 - 0.002), (w - 0.004, body_h - 0.004, 0.010), 0.006, axis="z")
    fz = d / 2 + 0.0035
    # Crisp printed Toellner TOE 8952 front panel decal (green 13.80V & amber 02.45A 7-seg readouts + scales).
    b.decal(
        "toellner_8952_front",
        textures.tex_toellner_8952_front(),
        (0, body_cy, fz),
        w - 0.008,
        body_h - 0.008,
        face="+z",
        metallic=0.14,
        roughness=0.42,
        emissive=0.30,
    )
    # Twin precision Voltage & Current 3D rotary knobs aligned over the arc scales on the front panel.
    for kx in (0.026, 0.075):
        b.cylinder("bezel_dark", (kx, body_cy + 0.004, fz + 0.009), 0.013, 0.018, axis="z", segments=20)
        b.cylinder("aluminum_brushed", (kx, body_cy + 0.004, fz + 0.0185), 0.010, 0.0025, axis="z", segments=20)
        b.box("white_enclosure", (kx, body_cy + 0.011, fz + 0.0195), (0.002, 0.006, 0.0015))
    # Lower-left green illuminated mains rocker switch.
    b.box("bezel_dark", (-0.126, 0.025, fz + 0.003), (0.022, 0.016, 0.006))
    b.box("led_green", (-0.126, 0.025, fz + 0.0065), (0.015, 0.010, 0.0025))
    # 4 recessed 4mm safety banana sockets (+ SENSE, + OUT, PE, - OUT) aligned with silkscreen labels.
    toe_posts = (
        (0.022, "red_terminal"),
        (0.056, "red_terminal"),
        (0.088, "green_terminal"),
        (0.118, "bezel_dark"),
    )
    for px, mat in toe_posts:
        b.cylinder(mat, (px, 0.024, fz + 0.0065), 0.0072, 0.013, axis="z", segments=16)
        b.cylinder("cavity", (px, 0.024, fz + 0.0132), 0.0044, 0.0015, axis="z", segments=12)
        b.cylinder("gold", (px, 0.024, fz + 0.0125), 0.0020, 0.003, axis="z", segments=10)
    # Rear cooling fan grille & remote GPIB/RS-232 interface.
    if b.detail == "detail":
        _fan_grille(b, -0.070, body_cy, -d / 2 + 0.0012, 0.032)
    else:
        b.cylinder("cavity", (-0.070, body_cy, -d / 2 - 0.001), 0.032, 0.004, axis="z")
    b.box("chrome", (0.068, body_cy, -d / 2 - 0.003), (0.052, 0.024, 0.006))
    if b.detail == "detail":
        for sx in (-1, 1):
            for sz in (-1, 1):
                _flush_screw(b, (sx * (w / 2 - 0.016), h, sz * d * 0.34), axis="y")
    return b


def embedded_test_rack() -> Builder:
    """1400 × 1980 × 700 mm standard embedded test rack, following the frame of the lab's rack.glb.

    Open-front carcass (50 mm walls, roof and base) on four red-wheel locking casters (80 mm), three fixed
    shelves, two green ESD mat trays, a keyboard tray, and a monitor rail with two carriages that slide out
    on guide rails, each carrying a VESA 100 mount. Above the rail, a control crossbar with an orange e-stop
    and timer box (left) and an illuminated start button and e-stop box (right). Rear perforated double
    doors with external hinges, swing handles and locks; side louvres. Shelves, trays and the rail are
    1280 × 550 mm, set 150 mm in from the back. No labels or site-specific fittings.
    """
    b = Builder()
    w, d = 1.40, 0.70
    lift = 0.08  # casters under the 1900 mm carcass
    body_h = 1.90
    wall = 0.05
    front_z, back_z = d / 2, -d / 2
    inner_w = 1.28  # shelves, trays and rail
    deck_d = 0.55
    deck_z = front_z - deck_d / 2  # 0.075 m: decks run from z = -0.200 to +0.350
    frame = "test_rack_frame"

    def y(v: float) -> float:
        """Height above the carcass base (as in rack.glb) to height above the floor."""
        return lift + v

    # Four locking swivel casters with red wheels.
    wheel_r = 0.036
    for sx in (-1, 1):
        for sz in (-1, 1):
            cx = sx * (w / 2 - 0.085)
            cz = sz * (d / 2 - 0.085)
            b.cylinder("caster_red", (cx, wheel_r, cz), wheel_r, 0.028, axis="x", segments=16)
            b.cylinder("chrome", (cx, wheel_r, cz), 0.011, 0.032, axis="x", segments=12)
            for fx in (-0.019, 0.019):
                b.box("steel", (cx + fx, 0.056, cz), (0.006, 0.044, 0.044))
            b.box("steel", (cx, 0.076, cz), (0.068, 0.008, 0.068))
            if b.detail == "detail":
                b.box("caster_red", (cx, 0.062, cz + sz * 0.030), (0.020, 0.008, 0.016))  # brake pedal

    # Carcass: two side walls, base and roof (open front, open back behind the doors).
    for sx in (-1, 1):
        b.beveled_box(frame, (sx * (w / 2 - wall / 2), y(body_h / 2), 0.0), (wall, body_h, d), bevel=0.003)
        out_x = sx * (w / 2 + 0.001)
        for y_base in (1.60, 0.16):
            for col in range(4):
                lz = -0.18 + col * 0.12
                for row in range(5):
                    ly = y(y_base + row * 0.028)
                    b.box(frame, (out_x + sx * 0.003, ly, lz), (0.006, 0.011, 0.095))
                    b.box("cavity", (out_x, ly - 0.007, lz), (0.003, 0.004, 0.090))
        for track_y in (0.47, 0.80, 0.905):
            b.box("aluminum_brushed", (sx * (inner_w / 2 + 0.005), y(track_y), deck_z), (0.010, 0.026, deck_d - 0.04))
    b.beveled_box(frame, (0.0, y(wall / 2), 0.0), (w - 2 * wall, wall, d), bevel=0.003)
    b.beveled_box(frame, (0.0, y(body_h - wall / 2), 0.0), (w - 2 * wall, wall, d), bevel=0.003)

    # Fixed shelves, 40 mm thick.
    for top in (0.59, 1.02, 1.48):
        b.beveled_box(frame, (0.0, y(top - 0.02), deck_z), (inner_w, 0.04, deck_d), bevel=0.003)

    # Monitor rail (1.200-1.375 m above the base): base plate, four guide rails, end and centre posts, top cap.
    b.beveled_box(frame, (0.0, y(1.2125), deck_z), (inner_w, 0.025, deck_d), bevel=0.002)
    for sx in (-1, 1):
        for x0, x1 in ((0.03, 0.08), (0.54, 0.59)):
            b.box("aluminum_brushed", (sx * (x0 + x1) / 2, y(1.235), 0.16), (x1 - x0, 0.020, 0.30))
        b.box(frame, (sx * 0.615, y(1.295), deck_z), (0.05, 0.14, deck_d))
    b.box(frame, (0.0, y(1.295), -0.09), (0.06, 0.14, 0.22))
    b.beveled_box(frame, (0.0, y(1.370), deck_z), (inner_w, 0.010, deck_d), bevel=0.002)
    b.box(frame, (0.0, y(1.235), front_z - 0.01), (inner_w, 0.020, 0.02))

    # Control crossbar along the top shelf's front edge (1.510-1.570 m), with the two orange boxes, as in rack.glb:
    # high enough that the monitors hang under it and well clear of the keyboard tray.
    bar_y = y(1.54)
    b.beveled_box(frame, (0.0, bar_y, front_z - 0.018), (inner_w, 0.060, 0.036), bevel=0.003)
    face = front_z + 0.036  # front face of the orange boxes

    def control_box(cx: float, width: float, parts: tuple[tuple[str, float], ...]) -> None:
        b.box("bezel_dark", (cx, bar_y, front_z + 0.002), (width + 0.006, 0.064, 0.008))
        b.beveled_box("safety_orange", (cx, bar_y, front_z + 0.021), (width, 0.060, 0.030), bevel=0.004)
        if b.detail != "detail":
            b.box("bezel_dark", (cx, bar_y + 0.024, face + 0.0003), (width - 0.012, 0.0015, 0.0006))  # lid seam
        b.cylinder("bezel_dark", (cx + width / 2 - 0.022, bar_y - 0.033, front_z + 0.021), 0.006, 0.008)  # gland
        if b.detail != "detail":
            return
        # Close up: the printed face (8 px/mm: lid seam, EMERGENCY STOP legend, timer scale, START label) and
        # domed pan-head lid screws in their recesses.
        face_png = textures.tex_control_box_face(round(width * 1000), 60, tuple((kind, x * 1000) for kind, x in parts))
        b.decal(
            f"control_box_face_{'left' if cx < 0 else 'right'}",
            face_png,
            (cx, bar_y, face + 0.0003),
            width - 0.002,
            0.058,
            metallic=0.03,
            roughness=0.58,
        )
        for sx in (-1, 1):
            for sy in (-1, 1):
                at = (cx + sx * (width / 2 - 0.010), bar_y + sy * 0.021, face)
                b.lathe("chrome", at, [(0.0033, 0.0), (0.0033, 0.0006), (0.0026, 0.0012), (0.0, 0.0015)], segments=32)
                b.box("bezel_dark", (at[0], at[1], face + 0.00152), (0.0032, 0.0006, 0.0002))  # slot

    def estop(cx: float) -> None:
        """22 mm mushroom emergency stop: black collar, red stem, red head with a domed top."""
        if b.detail == "detail":
            # Knurled locking collar, a red stem, then a turned 41 mm mushroom head (rolled rim, gently domed
            # face) standing 29.5 mm proud of the box, as the room file's head does.
            b.knurled_cylinder("bezel_dark", (cx, bar_y, face + 0.003), 0.0152, 0.006, flutes=30, depth=0.0005)
            b.lathe(
                "bezel_dark",
                (cx, bar_y, face),
                [(0.0152, 0.006), (0.0146, 0.0068), (0.0108, 0.0070)],
                segments=64,
            )
            b.lathe(
                "estop_red",
                (cx, bar_y, face),
                [
                    (0.0106, 0.006),
                    (0.0106, 0.0196),
                    (0.017, 0.0202),
                    (0.0196, 0.0212),
                    (0.0206, 0.0228),
                    (0.0205, 0.0244),
                    (0.0196, 0.0258),
                    (0.0172, 0.0272),
                    (0.013, 0.0284),
                    (0.007, 0.0292),
                    (0.0, 0.0295),
                ],
                segments=72,
                crease_deg=50.0,
            )
            return
        b.cylinder("bezel_dark", (cx, bar_y, face + 0.003), 0.017, 0.006, axis="z", segments=20)
        b.cylinder("estop_red", (cx, bar_y, face + 0.009), 0.010, 0.006, axis="z", segments=16)
        b.cylinder("estop_red", (cx, bar_y, face + 0.017), 0.021, 0.010, axis="z", segments=24)
        b.sphere("estop_red", (cx, bar_y, face + 0.010), 0.0195, lat_segs=8, lon_segs=24)

    def timer_dial(cx: float) -> None:
        """Rotary timer: dark scale plate with ticks, ribbed black knob, metal pointer."""
        if b.detail == "detail":
            # The 0-30 min scale is printed on the box face; a skirted, fluted knob with a white pointer line.
            b.lathe(
                "bezel_dark",
                (cx, bar_y, face),
                [(0.0192, 0.0003), (0.0192, 0.0018), (0.0184, 0.0034), (0.0150, 0.0042), (0.0142, 0.0042)],
                segments=64,
            )
            b.box("led_white", (cx, bar_y + 0.0168, face + 0.0031), (0.0014, 0.0040, 0.0008))  # skirt index
            b.knurled_cylinder("rubber", (cx, bar_y, face + 0.0102), 0.0140, 0.0120, flutes=22, depth=0.0011)
            b.lathe(
                "rubber",
                (cx, bar_y, face),
                [(0.0140, 0.0162), (0.0136, 0.0170), (0.0120, 0.0175), (0.0, 0.0177)],
                segments=64,
            )
            b.box("led_white", (cx, bar_y + 0.0062, face + 0.0178), (0.0016, 0.0110, 0.0004))  # pointer line
            return
        b.cylinder("bezel_dark", (cx, bar_y, face + 0.001), 0.026, 0.002, axis="z", segments=28)
        b.cylinder("bezel_dark", (cx, bar_y, face + 0.005), 0.019, 0.006, axis="z", segments=24)
        b.cylinder("rubber", (cx, bar_y, face + 0.013), 0.014, 0.010, axis="z", segments=20)
        b.box("steel", (cx, bar_y + 0.006, face + 0.0185), (0.003, 0.016, 0.001))

    def start_button(cx: float) -> None:
        """22 mm illuminated flush push button: chrome bezel, glowing green lens."""
        if b.detail == "detail":
            # Turned chrome bezel with a rolled lip, the lens sitting just inside it, slightly domed, with a
            # white "I" (on) symbol.
            b.lathe(
                "chrome",
                (cx, bar_y, face),
                [(0.0160, 0.0), (0.0160, 0.0024), (0.0153, 0.0040), (0.0138, 0.0047), (0.0126, 0.0044), (0.0123, 0.0030)],
                segments=72,
            )
            b.lathe(
                "start_green",
                (cx, bar_y, face),
                [(0.0122, 0.0024), (0.0122, 0.0036), (0.0104, 0.0046), (0.0064, 0.0052), (0.0, 0.0054)],
                segments=72,
            )
            b.box("led_white", (cx, bar_y, face + 0.0053), (0.0016, 0.0090, 0.0004))
            return
        b.cylinder("chrome", (cx, bar_y, face + 0.003), 0.016, 0.006, axis="z", segments=24)
        b.cylinder("start_green", (cx, bar_y, face + 0.006), 0.0125, 0.003, axis="z", segments=24)

    # Left box: emergency stop and timer dial. Right box: start button and emergency stop.
    control_box(-0.555, 0.175, (("estop", -0.045), ("timer", 0.045)))
    estop(-0.600)
    timer_dial(-0.510)
    control_box(0.565, 0.155, (("start", -0.035), ("estop", 0.035)))
    start_button(0.530)
    estop(0.600)

    # Two fold-down monitor carriages, as a rack console drawer: a plate on its guide rails with a tilt hinge at
    # its front edge, and on the hinge a VESA 100 plate. Pushed in, the monitor lies flat on the carriage, face up,
    # inside the rail (1.300-1.360 m, under the rail's top cap). Pulled out 250 mm, it stands up on the hinge in
    # front of the cabinet with its middle at 1.300 m, as in rack.glb: under the control buttons and about 150 mm
    # above the keyboard tray.
    hinge_y, hinge_z = 0.055, 0.15  # on the carriage: the VESA centre and the monitor's back when it stands
    for name, sx in (("monitor_left", -1), ("monitor_right", 1)):
        car = b.part(name, pivot=(sx * 0.31, y(1.245), 0.0))
        car.beveled_box(frame, (0.0, 0.015, 0.015), (0.40, 0.030, 0.230), bevel=0.002)
        for lx in (-0.065, 0.065):
            car.box("aluminum_brushed", (lx, 0.05, hinge_z - 0.0075), (0.012, 0.040, 0.035))
        car.cylinder("steel", (0.0, hinge_y, hinge_z), 0.005, 0.142, axis="x", segments=12)
        if b.detail == "detail":
            car.cylinder("bezel_dark", (0.17, 0.040, 0.10), 0.012, 0.020, axis="y", segments=16)
        # Drawn standing (the monitor's back on z = 0, its middle at y = 0); it rests folded flat, face up.
        tilt = car.part(f"{name}_screen", pivot=(0.0, hinge_y, hinge_z), rotation_deg=(-90.0, 0.0, 0.0))
        tilt.cylinder("bezel_dark", (0.0, 0.0, 0.0), 0.009, 0.090, axis="x", segments=16)
        tilt.beveled_box("aluminum_brushed", (0.0, 0.0, -0.005), (0.100, 0.100, 0.010), bevel=0.0015)
        if b.detail == "detail":
            for vx in (-0.0375, 0.0375):
                for vy in (-0.0375, 0.0375):
                    tilt.cylinder("cavity", (vx, vy, 0.0001), 0.003, 0.0006, axis="z", segments=12)

    # Keyboard tray (0.880-0.950 m): 20 mm deck with a 70 mm front lip; pulls out 0.27 m.
    kb = b.part("keyboard_tray", pivot=(0.0, y(0.88), 0.0))
    kb_d = 0.53
    kb.beveled_box(frame, (0.0, 0.035, front_z - 0.02 - kb_d / 2), (inner_w, 0.020, kb_d), bevel=0.002)
    kb.beveled_box(frame, (0.0, 0.035, front_z - 0.01), (inner_w, 0.070, 0.020), bevel=0.003)
    for sx in (-1, 1):
        kb.box("cavity", (sx * 0.45, 0.042, front_z + 0.0002), (0.12, 0.018, 0.001))

    # Two ESD trays (100 mm deep): 5 mm floor, 10 mm walls, 20 mm front, a dark green mat.
    def esd_tray(name: str, y0: float) -> None:
        t = b.part(name, pivot=(0.0, y(y0), 0.0))
        t.box(frame, (0.0, 0.0025, deck_z), (inner_w, 0.005, deck_d))
        t.box("esd_mat_green", (0.0, 0.006, deck_z - 0.005), (inner_w - 0.04, 0.002, deck_d - 0.05))
        for sx in (-1, 1):
            t.box(frame, (sx * (inner_w / 2 - 0.005), 0.05, deck_z), (0.010, 0.10, deck_d))
        t.box(frame, (0.0, 0.05, back_z + 0.155), (inner_w - 0.02, 0.10, 0.010))
        t.beveled_box(frame, (0.0, 0.05, front_z - 0.01), (inner_w, 0.10, 0.020), bevel=0.003)
        for sx in (-1, 1):
            t.box("cavity", (sx * 0.61, 0.05, front_z + 0.0002), (0.02, 0.02, 0.001))

    esd_tray("tray_esd", 0.77)
    esd_tray("tray_lower", 0.44)

    # Rear double perforated doors with external black hinges, swing handles and key locks; open outward.
    door_w = (w - 2 * wall) / 2
    door_h = body_h - 2 * wall
    door_t = 0.020
    perf_png = textures.tex_rack_perforated_door()
    for door_name, sign in (("rear_left_door", -1), ("rear_right_door", 1)):
        hinge_x = sign * (w / 2 - wall)
        dp = b.part(door_name, pivot=(hinge_x, y(body_h / 2), back_z + door_t / 2))
        cx = -sign * (door_w / 2)
        dp.beveled_box(frame, (cx, 0.0, 0.0), (door_w - 0.004, door_h - 0.004, door_t), bevel=0.003)
        for face, dz in (("-z", -door_t / 2 - 0.001), ("+z", door_t / 2 + 0.001)):
            dp.decal(
                "rack_rear_perf",
                perf_png,
                (cx, 0.0, dz),
                door_w - 0.04,
                door_h - 0.04,
                face=face,
                metallic=0.22,
                roughness=0.56,
            )
        for hy in (-0.70, -0.24, 0.24, 0.70):
            dp.box("bezel_dark", (-sign * 0.012, hy, -door_t / 2 - 0.006), (0.022, 0.044, 0.012))
        hx = -sign * (door_w - 0.048)
        dp.beveled_box("steel", (hx, -0.10, -door_t / 2 - 0.007), (0.028, 0.115, 0.014), bevel=0.002)
        dp.cylinder("bezel_dark", (hx, -0.13, -door_t / 2 - 0.0125), 0.006, 0.003, axis="z", segments=12)
        if b.detail == "detail":
            dp.rounded_box("chrome", (hx, -0.085, -door_t / 2 - 0.0115), (0.016, 0.080, 0.003), 0.003, axis="z")
            dp.box("cavity", (hx, -0.13, -door_t / 2 - 0.0137), (0.0012, 0.005, 0.0006))

    def shelf(cid: str, label: str, top: float, height_mm: int) -> dict[str, Any]:
        return {
            "id": cid,
            "label": label,
            "kind": "shelf",
            "width_mm": 1280,
            "depth_mm": 550,
            "height_mm": height_mm,
            "attach_to_node": None,
            "surface_origin_m": [0.0, round(y(top), 4), round(deck_z, 4)],
            "door_nodes": [],
        }

    def tray(cid: str, label: str, node: str, surface_y: float, depth_mm: int, height_mm: int) -> dict[str, Any]:
        return {
            "id": cid,
            "label": label,
            "kind": "drawer",
            "width_mm": 1240,
            "depth_mm": depth_mm,
            "height_mm": height_mm,
            "attach_to_node": node,
            "surface_origin_m": [0.0, surface_y, round(deck_z - 0.005, 4)],
            "door_nodes": [],
        }

    def monitor_carriage(cid: str, label: str) -> dict[str, Any]:
        """One monitor on the carriage's tilting VESA 100 plate, centred on it, its back against it.

        The tier is in the plate's standing frame: up to 620 mm wide, 250 mm deep and 400 mm tall (up to the control
        crossbar), its back on the plate. It folds flat with the plate as the carriage slides in. The carriages stand
        620 mm apart, so two monitors up to 620 mm wide (a 27-inch panel is about 615 mm) hang side by side.
        """
        return {
            "id": cid,
            "label": label,
            "kind": "tray",
            "width_mm": 620,
            "depth_mm": 250,
            "height_mm": 400,
            "attach_to_node": f"{cid}_screen",
            "surface_origin_m": [0.0, -0.2, 0.125],
            "door_nodes": [],
            "holds": "Display",
            # A monitor hangs here with no stand: draw it as the stand-less VESA panel.
            "mount_model": "vesa-monitor",
        }

    b.storage_spec = {
        "schema_version": 2,  # the monitors' tilt hinges require (and are linked to) their carriages
        "compartments": [
            # Clear height up to the closed lower ESD tray (its deck at 0.440 m above the base).
            shelf("bay_base", "Bottom Bay", wall, 385),
            tray("tray_lower", "Lower ESD Tray", "tray_lower", 0.007, 500, 93),
            shelf("shelf_mid_lower", "Lower Shelf", 0.59, 180),
            tray("tray_esd", "Upper ESD Tray", "tray_esd", 0.007, 500, 93),
            tray("keyboard_tray", "Keyboard Tray", "keyboard_tray", 0.045, 510, 55),
            shelf("shelf_mid_upper", "Upper Shelf", 1.02, 180),
            shelf("shelf_top_pc", "Top Shelf", 1.48, 370),
            # Last, so their tier levels stay put while they are hidden (until a monitor is on the bench).
            monitor_carriage("monitor_left", "Left Monitor Carriage"),
            monitor_carriage("monitor_right", "Right Monitor Carriage"),
        ],
        "actuators": [
            {"node": "tray_lower", "kind": "slide", "axis": "z", "travel_m": 0.45, "compartment_id": "tray_lower"},
            {"node": "tray_esd", "kind": "slide", "axis": "z", "travel_m": 0.45, "compartment_id": "tray_esd"},
            # The working position is both monitors up and the keyboard out: those stay out while other drawers open,
            # and the two carriages slide out and in together.
            {
                "node": "keyboard_tray",
                "kind": "slide",
                "axis": "z",
                "travel_m": 0.27,
                "compartment_id": "keyboard_tray",
                "exclusive": False,
            },
            *(
                {
                    "node": cid,
                    "kind": "slide",
                    "axis": "z",
                    "travel_m": 0.25,
                    "compartment_id": cid,
                    "group": "monitors",
                    "exclusive": False,
                }
                for cid in ("monitor_left", "monitor_right")
            ),
            # Each monitor stands up as its carriage slides out and folds flat as it slides back in.
            *(
                {
                    "node": f"{cid}_screen",
                    "kind": "hinge",
                    "axis": "x",
                    "open_angle_deg": 90.0,
                    "covers_compartments": [],
                    "requires": [cid],
                    "linked": True,
                }
                for cid in ("monitor_left", "monitor_right")
            ),
            {
                "node": "rear_left_door",
                "kind": "hinge",
                "axis": "y",
                "open_angle_deg": 108.0,
                "covers_compartments": [],
            },
            {
                "node": "rear_right_door",
                "kind": "hinge",
                "axis": "y",
                "open_angle_deg": -108.0,
                "covers_compartments": [],
            },
        ],
    }
    return b


def vector_vt_system() -> Builder:
    """482 × 132 × 360 mm Vector VT System (VT8012A) 3U modular HIL test chassis with 8 VT slot blades."""
    b = Builder()
    w, h, d = 0.442, 0.132, 0.360
    # 3U rack/bench chassis standing cleanly on y = 0 with crimson Vector side accents.
    b.beveled_box("bezel_dark", (0, h / 2, 0), (w, h, d), bevel=0.003)
    for side in (-1, 1):
        b.beveled_box(
            "aluminum_brushed", (side * (w / 2 + 0.010), h / 2, d / 2 - 0.006), (0.020, h - 0.006, 0.008), bevel=0.001
        )
        b.box("vector_red", (side * (w / 2 - 0.004), h / 2, d / 2 + 0.003), (0.008, h - 0.010, 0.008))
        # Brushed aluminum 3U rack pull handles.
        b.rounded_box(
            "aluminum_brushed",
            (side * (w / 2 + 0.010), h / 2, d / 2 + 0.022),
            (0.010, h - 0.038, 0.010),
            0.003,
            axis="y",
        )
        for hy in (0.024, h - 0.024):
            b.box("aluminum_brushed", (side * (w / 2 + 0.010), hy, d / 2 + 0.010), (0.010, 0.012, 0.018))
    # High-DPI Vector VT8012A modular slot faceplate decal.
    fz = d / 2 + 0.0006
    b.decal(
        "vt_system_front",
        textures.tex_vt_system_front(),
        (0, h / 2, fz),
        w - 0.018,
        h - 0.006,
        face="+z",
        metallic=0.22,
        roughness=0.40,
    )
    # 8 physical green Phoenix terminal blocks & ejector latches across the 8 VT card slots.
    for i in range(8):
        bx = -0.184 + i * 0.0525
        b.beveled_box("phoenix_green", (bx, 0.036, fz + 0.0045), (0.028, 0.050, 0.009), bevel=0.001)
        for p in range(5):
            b.cylinder("chrome", (bx - 0.006, 0.018 + p * 0.009, fz + 0.0092), 0.0020, 0.0015, axis="z", segments=8)
        # Card top/bottom knurled thumbscrews.
        for ty in (0.008, 0.098):
            b.cylinder("chrome", (bx + 0.016, ty, fz + 0.0035), 0.0028, 0.007, axis="z", segments=10)
    # Rear cooling fan array & power inlet.
    for fx in (-0.12, 0.0, 0.12):
        b.cylinder("cavity", (fx, h / 2, -d / 2 - 0.001), 0.042, 0.004, axis="z", segments=18)
    return b


def segger_jlink() -> Builder:
    """112 × 28 × 72 mm SEGGER J-Link PRO JTAG/SWD Ethernet debug probe with clock trace top decal."""
    b = Builder()
    w, h, d = 0.112, 0.028, 0.072
    # Low rubber pad feet standing on y = 0.
    for x in (-1, 1):
        for z in (-1, 1):
            b.cylinder("rubber", (x * (w / 2 - 0.012), 0.0015, z * (d / 2 - 0.010)), 0.0055, 0.003, segments=12)
    body_h = h - 0.003
    body_cy = 0.003 + body_h / 2
    # Matte-black sleek rounded-corner SEGGER debugger body.
    b.rounded_box("bezel_dark", (0, body_cy, 0), (w, body_h, d), 0.008, axis="y", corner_segs=7)
    b.rounded_box(
        "plastic_matte_grey", (0, body_cy, 0), (w + 0.0012, 0.0035, d + 0.0012), 0.0082, axis="y", corner_segs=7
    )
    b.decal(
        "segger_top",
        textures.tex_segger_jlink_top(),
        (0, h + 0.0004, 0),
        w - 0.008,
        d - 0.008,
        face="+y",
        metallic=0.04,
        roughness=0.38,
    )
    # Front (+Z): Shrouded 20-pin 0.1" ARM JTAG/SWD ribbon header with key notch & gold pins.
    fz = d / 2
    b.beveled_box("chip_black", (0, body_cy, fz + 0.005), (0.036, 0.013, 0.011), bevel=0.001)
    b.box("cavity", (0, body_cy, fz + 0.0102), (0.030, 0.009, 0.002))
    for p in range(10):
        px = -0.0115 + p * 0.00254
        for dy in (-0.002, 0.002):
            b.box("gold", (px, body_cy + dy, fz + 0.0105), (0.0008, 0.0008, 0.0045))
    # Rear (-Z): RJ45 100M Ethernet jack + USB-B host receptacle.
    rz = -d / 2
    b.box("chrome", (-0.022, body_cy, rz - 0.0025), (0.017, 0.014, 0.006))
    b.box("cavity", (-0.022, body_cy, rz - 0.0052), (0.013, 0.010, 0.0018))
    b.box("led_green", (-0.028, body_cy + 0.006, rz - 0.0052), (0.003, 0.002, 0.0015))
    b.box("chrome", (0.022, body_cy, rz - 0.0025), (0.014, 0.012, 0.006))
    b.box("cavity", (0.022, body_cy, rz - 0.0052), (0.009, 0.008, 0.0018))
    if b.detail == "detail":
        _case_sides(b, w, body_cy - 0.006, 0, 0.042, grip=True)
    return b


def fluke_multimeter() -> Builder:
    """98 × 192 × 88 mm Fluke 87V Industrial True-RMS handheld multimeter tilted cleanly on its kickstand."""
    b = Builder()
    w, bh, bd = 0.098, 0.194, 0.048
    tilt = 0.30  # ~17.2 deg ergonomic bench viewing angle
    # Compute centre height so the lowest front corner of the yellow protective holster rests at exact y = 0.
    cy = (bh / 2) * math.cos(tilt) + (bd / 2) * math.sin(tilt)
    cz = 0.008
    # Iconic thick Fluke yellow protective rubber holster + dark charcoal inner body.
    b.rotated_box("fluke_yellow", (0, cy, cz), (w, bh, bd), rx=-tilt)
    b.rotated_box("bezel_dark", (0, cy, cz + 0.004), (w - 0.012, bh - 0.016, bd - 0.004), rx=-tilt)
    # Compute surface helper in local tilted coordinates (ly along length, lz normal out of front face).
    ct, st = math.cos(tilt), math.sin(tilt)

    def face_pos(lx: float, ly: float, lz: float) -> Vec:
        return (lx, cy + ly * ct + lz * st, cz - ly * st + lz * ct)

    # Crisp printed Fluke 87V front face decal (LCD 12.04 V, keys, range dial legends, socket markings).
    b.decal(
        "fluke_front",
        textures.tex_fluke_dmm_front(),
        face_pos(0.0, 0.0, bd / 2 + 0.0028),
        w - 0.014,
        bh - 0.018,
        face="+z",
        rx=-tilt,
        metallic=0.05,
        roughness=0.42,
        emissive=0.18,
    )
    # 3D sculpted yellow/charcoal central rotary range selector dial & pointer ridge.
    dial_y = -0.015
    b.rotated_cylinder(
        "bezel_dark", face_pos(0.0, dial_y, bd / 2 + 0.007), 0.021, 0.010, rx=math.pi / 2 - tilt, segments=20
    )
    b.rotated_box("fluke_yellow", face_pos(0.0, dial_y, bd / 2 + 0.013), (0.007, 0.036, 0.007), rx=-tilt, rz=0.58)
    # 4 recessed 4mm shrouded safety test-lead sockets (10A, 400mA, COM, V/Ohm) along lower face.
    for i, smat in enumerate(("red_terminal", "red_terminal", "bezel_dark", "red_terminal")):
        sx = -0.0285 + i * 0.019
        b.rotated_cylinder(
            smat, face_pos(sx, -0.068, bd / 2 + 0.004), 0.0062, 0.006, rx=math.pi / 2 - tilt, segments=14
        )
        b.rotated_cylinder(
            "cavity", face_pos(sx, -0.068, bd / 2 + 0.0072), 0.0038, 0.0015, rx=math.pi / 2 - tilt, segments=12
        )
    # Rear folding dark-grey tilt kickstand resting squarely on y = 0 behind body.
    b.rotated_box("bezel_dark", (0, 0.056, -0.036), (0.044, 0.112, 0.008), rx=0.22)
    b.box("rubber", (0, 0.004, -0.046), (0.046, 0.008, 0.012))
    if b.detail == "detail":
        # Grip ribs around the two sides of the selector and hardware on the rear battery cover.
        for sx in (-1, 1):
            for i in range(9):
                b.rotated_box(
                    "rubber", face_pos(sx * 0.04915, -0.034 + i * 0.006, 0), (0.0003, 0.0024, 0.032), rx=-tilt
                )
            for y in (-0.071, 0.071):
                b.rotated_cylinder(
                    "chrome",
                    face_pos(sx * 0.035, y, -bd / 2 - 0.00012),
                    0.0028,
                    0.00024,
                    rx=math.pi / 2 - tilt,
                    segments=16,
                )
                b.rotated_cylinder(
                    "cavity",
                    face_pos(sx * 0.035, y, -bd / 2 - 0.00030),
                    0.0011,
                    0.00012,
                    rx=math.pi / 2 - tilt,
                    segments=8,
                )
        for x in (-0.017, 0.0, 0.017):
            b.cylinder("steel", (x, 0.110, -0.026), 0.0045, 0.016, "x")
        for sx in (-1, 1):
            for y in (-0.026, 0.027):
                b.rotated_cylinder(
                    "rubber",
                    face_pos(sx * 0.039, y, -bd / 2 - 0.0003),
                    0.004,
                    0.0006,
                    rx=math.pi / 2 - tilt,
                    segments=16,
                )
    return b


def waveform_generator() -> Builder:
    """261 × 104 × 304 mm Keysight 33522B / Rigol DG4000 dual-channel arbitrary waveform generator."""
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
        "awg_front",
        textures.tex_awg_front(),
        (0, body_cy, fz),
        w - 0.010,
        body_h - 0.010,
        face="+z",
        metallic=0.08,
        roughness=0.40,
        emissive=0.42,
    )
    # Tactile frequency/amplitude rotary encoder dial aligned with front decal.
    b.cylinder("rubber", (0.097, body_cy + 0.015, fz + 0.007), 0.013, 0.014, axis="z", segments=18)
    b.cylinder("aluminum_brushed", (0.097, body_cy + 0.015, fz + 0.0145), 0.0095, 0.003, axis="z", segments=18)
    # Power key + 3 metallic BNC outputs (SYNC, CH1 OUT Yellow, CH2 OUT Cyan).
    b.box("led_green", (-0.104, 0.024, fz + 0.002), (0.013, 0.010, 0.004))
    for bx, ring_mat in ((0.025, "aluminum_brushed"), (0.062, "yellow_terminal"), (0.098, "accent")):
        b.cylinder(ring_mat, (bx, 0.024, fz + 0.002), 0.0095, 0.004, axis="z", segments=14)
        b.cylinder("chrome", (bx, 0.024, fz + 0.010), 0.0065, 0.014, axis="z", segments=14)
        b.cylinder("cavity", (bx, 0.024, fz + 0.0172), 0.0040, 0.0015, axis="z", segments=12)
        b.cylinder("gold", (bx, 0.024, fz + 0.0165), 0.0014, 0.004, axis="z", segments=10)
    for side in (-1, 1):
        for i in range(4):
            b.box("cavity", (side * (w / 2 + 0.0005), 0.032 + i * 0.014, -0.02), (0.002, 0.005, 0.14))
    if b.detail == "detail":
        _instrument_rear(b, w, body_h, d, body_cy)
    return b


def electronic_dc_load() -> Builder:
    """255 × 118 × 370 mm ITECH IT8512A+ / Rigol DL3021 programmable DC electronic load."""
    b = Builder()
    w, h, d = 0.255, 0.118, 0.370
    for x in (-1, 1):
        for z in (-1, 1):
            b.rounded_box(
                "rubber", (x * (w / 2 - 0.026), 0.006, z * (d / 2 - 0.038)), (0.026, 0.012, 0.034), 0.004, axis="y"
            )
    body_h = h - 0.012
    body_cy = 0.012 + body_h / 2
    b.rounded_box("light_grey", (0, body_cy, -0.004), (w, body_h, d - 0.008), 0.009, axis="z", corner_segs=6)
    b.rounded_collar(
        "bezel_dark",
        (0, body_cy, d / 2 - 0.004),
        (w + 0.006, body_h + 0.006, 0.020),
        0.007,
        0.011,
        axis="z",
        corner_segs=6,
    )
    b.rounded_box("bezel_dark", (0, body_cy, d / 2 - 0.001), (w - 0.006, body_h - 0.006, 0.010), 0.007, axis="z")
    fz = d / 2 + 0.0045
    b.decal(
        "dc_load_front",
        textures.tex_dc_load_front(),
        (0, body_cy, fz),
        w - 0.010,
        body_h - 0.010,
        face="+z",
        metallic=0.08,
        roughness=0.40,
        emissive=0.45,
    )
    # Precision rotary setting knob & power switch.
    b.cylinder("rubber", (0.038, body_cy + 0.014, fz + 0.007), 0.013, 0.014, axis="z", segments=18)
    b.cylinder("aluminum_brushed", (0.038, body_cy + 0.014, fz + 0.0145), 0.0095, 0.003, axis="z", segments=18)
    b.box("led_green", (-0.100, 0.026, fz + 0.003), (0.014, 0.012, 0.005))
    # Oversized heavy-duty 30A high-current red (+) and black (-) knurled screw terminals + remote sense posts.
    for sx, smat in ((0.026, "red_terminal"), (0.044, "bezel_dark")):
        b.cylinder(smat, (sx, 0.026, fz + 0.006), 0.0045, 0.010, axis="z", segments=12)
    for tx, tmat in ((0.072, "red_terminal"), (0.104, "bezel_dark")):
        b.cylinder("aluminum_brushed", (tx, 0.026, fz + 0.003), 0.0115, 0.006, axis="z", segments=16)
        b.cylinder(tmat, (tx, 0.026, fz + 0.014), 0.0105, 0.018, axis="z", segments=16)
        b.cylinder("copper", (tx, 0.026, fz + 0.024), 0.0052, 0.004, axis="z", segments=12)
    # Heavy rear heatsink & dual exhaust fans for 300W load dissipation.
    for side in (-1, 1):
        for i in range(5):
            b.box("cavity", (side * (w / 2 + 0.0005), 0.034 + i * 0.015, -0.02), (0.002, 0.006, 0.20))
    for fx in (-0.055, 0.055):
        if b.detail == "detail":
            _fan_grille(b, fx, body_cy, -d / 2 + 0.0012, 0.036)
        else:
            b.cylinder("cavity", (fx, body_cy, -d / 2 - 0.001), 0.036, 0.004, axis="z", segments=18)
    if b.detail == "detail":
        for sx in (-1, 1):
            for sz in (-1, 1):
                _flush_screw(b, (sx * (w / 2 - 0.016), h, sz * d * 0.34), axis="y")
    return b


def stereo_microscope() -> Builder:
    """260 × 410 × 310 mm trinocular PCB inspection stereo microscope with LED ring light & dual eyepieces."""
    b = Builder()
    bw, bd = 0.26, 0.30
    # 4 low rubber feet standing cleanly on y = 0.
    for x in (-1, 1):
        for z in (-1, 1):
            b.cylinder("rubber", (x * (bw / 2 - 0.025), 0.004, z * (bd / 2 - 0.025)), 0.014, 0.008, segments=12)
    # Weighted white/grey ESD inspection stage base + circular black/white specimen disc & chrome stage clips.
    b.rounded_box("white_enclosure", (0, 0.020, 0), (bw, 0.024, bd), 0.014, axis="y", corner_segs=6)
    b.cylinder("bezel_dark", (0, 0.0335, 0.038), 0.052, 0.004, segments=24)
    b.cylinder("white_enclosure", (0, 0.0345, 0.038), 0.044, 0.003, segments=24)
    for sx in (-0.068, 0.068):
        b.box("chrome", (sx, 0.036, 0.038), (0.042, 0.003, 0.008))
        b.cylinder("chrome", (sx * 1.28, 0.038, 0.038), 0.005, 0.008, segments=10)
    # Vertical solid chrome steel support pillar at rear (-Z).
    col_z = -0.105
    b.cylinder("bezel_dark", (0, 0.042, col_z), 0.026, 0.020, segments=18)
    b.cylinder("chrome", (0, 0.202, col_z), 0.015, 0.310, segments=20)
    b.cylinder("bezel_dark", (0, 0.358, col_z), 0.016, 0.008, segments=16)  # top end cap
    # Focusing carriage collar, horizontal arm & dual large knurled focus handwheels.
    focus_y = 0.235
    b.rounded_box("white_enclosure", (0, focus_y, col_z + 0.048), (0.056, 0.064, 0.125), 0.008, axis="x")
    b.cylinder("chrome", (0, focus_y, col_z + 0.045), 0.008, 0.118, axis="x", segments=14)
    for kx in (-0.058, 0.058):
        b.cylinder("bezel_dark", (kx, focus_y, col_z + 0.045), 0.024, 0.016, axis="x", segments=20)
        b.cylinder("aluminum_brushed", (kx * 1.15, focus_y, col_z + 0.045), 0.015, 0.006, axis="x", segments=16)
    # Optical zoom head housing centered above specimen stage (z = +0.035).
    head_z = 0.035
    b.cylinder("white_enclosure", (0, 0.232, head_z), 0.042, 0.092, segments=20)
    b.cylinder("bezel_dark", (0, 0.178, head_z), 0.032, 0.028, segments=18)  # objective lens barrel
    # Glowing 56-LED ring light collar around objective bottom.
    b.cylinder("bezel_dark", (0, 0.156, head_z), 0.042, 0.018, segments=20)
    b.cylinder("led_white", (0, 0.146, head_z), 0.036, 0.004, segments=20)
    # Zoom magnification knobs on left/right sides of optical head.
    for zx in (-0.046, 0.046):
        b.cylinder("bezel_dark", (zx, 0.228, head_z), 0.016, 0.012, axis="x", segments=16)
    # Upper angled binocular prism head + twin ergonomic 45-degree eyepieces facing +Z.
    b.rotated_box("white_enclosure", (0, 0.288, head_z + 0.012), (0.096, 0.056, 0.072), rx=0.42)
    for ex in (-0.030, 0.030):
        b.rotated_cylinder("bezel_dark", (ex, 0.326, head_z + 0.058), 0.015, 0.078, rx=0.78, segments=16)
        b.rotated_cylinder("rubber", (ex, 0.352, head_z + 0.084), 0.0175, 0.018, rx=0.78, segments=16)
        b.rotated_cylinder("glass", (ex, 0.359, head_z + 0.091), 0.011, 0.004, rx=0.78, segments=14)
    # Top vertical trinocular C-mount digital camera port & compact HDMI inspection camera cube.
    b.cylinder("bezel_dark", (0, 0.342, head_z - 0.004), 0.018, 0.064, segments=18)
    b.beveled_box("weller_teal", (0, 0.392, head_z - 0.004), (0.052, 0.038, 0.052), bevel=0.004)
    if b.detail == "detail":
        _equipment_plate(b, "STEREO  /  10×", (0, 0.020, bd / 2), 0.090)
    return b


def stm32_nucleo_board() -> Builder:
    """70 × 19 × 133 mm STMicroelectronics STM32 Nucleo-144 MCU development board (NUCLEO-H743ZI2)."""
    b = Builder()
    w, d = 0.070, 0.133
    pcb_y = 0.005
    # 4 corner brass standoffs resting on y = 0.
    for x in (-1, 1):
        for z in (-1, 1):
            b.cylinder("gold", (x * (w / 2 - 0.005), 0.002, z * (d / 2 - 0.006)), 0.0024, 0.004, segments=10)
    # Iconic matte-white STM32 Nucleo PCB + high-DPI white silkscreen top decal.
    b.rounded_box("nucleo_white", (0, pcb_y, 0), (w, 0.0018, d), 0.0025, axis="y", corner_segs=5)
    b.decal(
        "nucleo_pcb",
        textures.tex_stm32_nucleo_pcb(),
        (0, pcb_y + 0.0011, 0),
        w - 0.003,
        d - 0.003,
        face="+y",
        metallic=0.06,
        roughness=0.40,
    )
    # Upper snap-off ST-LINK/V3E debugger section (-Z end): MCU, USB-C/Micro port & 6-pin SWD header.
    b.box("chip_black", (0.006, pcb_y + 0.002, -0.046), (0.011, 0.002, 0.011))
    b.box("chrome", (0, pcb_y + 0.0026, -d / 2 + 0.004), (0.009, 0.0035, 0.007))
    b.box("bezel_dark", (-0.018, pcb_y + 0.003, -0.044), (0.005, 0.004, 0.016))
    # Central 45-degree rotated LQFP144 STM32H7 microcontroller package (signature Nucleo look!).
    b.rotated_box("chip_black", (0, pcb_y + 0.0024, 0.002), (0.020, 0.0024, 0.020), ry=math.pi / 4)
    b.rotated_box("chrome", (0, pcb_y + 0.0015, 0.002), (0.0225, 0.0010, 0.0225), ry=math.pi / 4)
    # Dual long black ST Morpho & Arduino Zio female header banks along left & right edges.
    for side in (-1, 1):
        b.box("bezel_dark", (side * 0.029, pcb_y + 0.005, 0.006), (0.005, 0.0085, 0.072))
        b.box("bezel_dark", (side * 0.021, pcb_y + 0.005, 0.006), (0.003, 0.0085, 0.062))
        for p in range(16):
            b.box("gold", (side * 0.029, pcb_y + 0.0098, -0.026 + p * 0.0042), (0.0012, 0.0012, 0.0012))
    # Iconic Blue USER push-button (B1) & Black RESET push-button (B2) + 3 status LEDs (LD1/LD2/LD3).
    b.box("white_enclosure", (-0.013, pcb_y + 0.0026, 0.036), (0.007, 0.003, 0.007))
    b.cylinder("usb_blue", (-0.013, pcb_y + 0.0055, 0.036), 0.0024, 0.004, segments=12)
    b.box("white_enclosure", (0.013, pcb_y + 0.0026, 0.036), (0.007, 0.003, 0.007))
    b.cylinder("bezel_dark", (0.013, pcb_y + 0.0055, 0.036), 0.0024, 0.004, segments=12)
    for lx, lmat in ((-0.008, "led_green"), (0.0, "led_cyan"), (0.008, "led_red")):
        b.box(lmat, (lx, pcb_y + 0.002, 0.024), (0.0028, 0.0016, 0.0028))
    # Front edge (+Z): Full-size metallic RJ45 Ethernet jack & USB OTG port.
    b.beveled_box("aluminum_brushed", (-0.012, pcb_y + 0.0075, d / 2 - 0.010), (0.016, 0.0135, 0.020), bevel=0.0008)
    b.box("cavity", (-0.012, pcb_y + 0.0075, d / 2 + 0.0004), (0.012, 0.0095, 0.0015))
    b.rounded_box("chrome", (0.014, pcb_y + 0.003, d / 2 - 0.0035), (0.009, 0.0038, 0.007), 0.0012, axis="z")
    if b.detail == "detail":
        _decoupling_caps(b, 0, 0.0061, -0.016, 12)
    return b


def automotive_ecu_dut() -> Builder:
    """196 × 42 × 140 mm die-cast finned automotive ADAS / powertrain ECU DUT with TE bulkhead & FAKRA ports."""
    b = Builder()
    w, h, d = 0.172, 0.038, 0.128
    # 4 corner die-cast mounting flange ears with bolt holes resting flush on y = 0.
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.rounded_box(
                "cast_aluminum",
                (sx * (w / 2 + 0.007), 0.0045, sz * (d / 2 - 0.014)),
                (0.020, 0.009, 0.022),
                0.005,
                axis="y",
            )
            b.cylinder("cavity", (sx * (w / 2 + 0.010), 0.005, sz * (d / 2 - 0.014)), 0.0042, 0.010, segments=12)
    # Main bead-blasted die-cast aluminum ECU enclosure with cooling ribs along side flanks.
    b.beveled_box("cast_aluminum", (0, h / 2, 0), (w, h, d), bevel=0.004)
    for i in range(9):
        rz = -0.048 + i * 0.012
        b.box("cast_aluminum", (0, h + 0.0025, rz), (w - 0.016, 0.005, 0.0045))
    # Raised flat center nameplate deck + crisp industrial automotive ECU asset label decal.
    b.beveled_box("aluminum_brushed", (0, h + 0.0035, 0), (w - 0.038, 0.005, d - 0.032), bevel=0.0015)
    b.decal(
        "ecu_dut_top",
        textures.tex_ecu_dut_top(),
        (0, h + 0.0063, 0),
        w - 0.044,
        d - 0.038,
        face="+y",
        metallic=0.12,
        roughness=0.40,
    )
    # Front (+Z): Heavy multi-pin black TE Automotive / Bosch bulkhead harness connector with gold pin arrays.
    fz = d / 2
    b.beveled_box("bezel_dark", (-0.018, h / 2 - 0.001, fz + 0.011), (0.094, 0.027, 0.022), bevel=0.002)
    b.box("cavity", (-0.018, h / 2 - 0.001, fz + 0.021), (0.084, 0.019, 0.003))
    for p in range(14):
        px = -0.055 + p * 0.0057
        for py in (h / 2 - 0.005, h / 2, h / 2 + 0.005):
            b.box("gold", (px, py, fz + 0.020), (0.0012, 0.0012, 0.006))
    # Dual high-speed automotive FAKRA coaxial connectors (Water Blue & Crimson) on right of front face.
    for fx, fmat in ((0.046, "fakra_blue"), (0.068, "vector_red")):
        b.rounded_box(fmat, (fx, h / 2 - 0.001, fz + 0.010), (0.015, 0.016, 0.020), 0.002, axis="z")
        b.cylinder("chrome", (fx, h / 2 - 0.001, fz + 0.020), 0.0046, 0.003, axis="z", segments=14)
        b.cylinder("gold", (fx, h / 2 - 0.001, fz + 0.021), 0.0015, 0.004, axis="z", segments=10)
    if b.detail == "detail":
        for sx in (-1, 1):
            for z in (-0.050, 0.0, 0.050):
                _flush_screw(b, (sx * w / 2, 0.023, z), axis="x", sign=sx)
            for sy in (-1, 1):
                _flush_screw(b, (sx * 0.070, 0.019 + sy * 0.009, -d / 2), sign=-1)
        # Shrouded harness connector mounting screws, accessible with the plug removed.
        for x in (-0.062, 0.026):
            _flush_screw(b, (x, h / 2 + 0.008, fz + 0.022), radius=0.0019)
    return b


def usb_can_fd_interface() -> Builder:
    """Compact PCAN-USB FD style interface with metallic-blue shell, crisp faceplate, DB9 & status LEDs."""
    b = Builder()
    b.rounded_box("dark_blue", (0, 0.014, 0), (0.094, 0.022, 0.058), 0.005, axis="y", corner_segs=6)
    b.rounded_box("bezel_dark", (0, 0.014, 0), (0.095, 0.004, 0.059), 0.0052, axis="y", corner_segs=6)
    for x in (-0.034, 0.034):
        b.box("rubber", (x, 0.0015, 0), (0.010, 0.003, 0.038))
    # Front (+Z): Detailed DB9 male connector with metallic flange, dark insert, 9 gold pins & hex standoffs.
    b.rounded_box("aluminum_brushed", (0, 0.014, 0.0305), (0.038, 0.015, 0.004), 0.0022, axis="z")
    b.rounded_box("chrome", (0, 0.014, 0.0345), (0.024, 0.011, 0.0055), 0.002, axis="z")
    b.rounded_box("cavity", (0, 0.014, 0.0370), (0.020, 0.008, 0.0014), 0.0014, axis="z")
    for row, count in ((0.0124, 4), (0.0156, 5)):
        for pin in range(count):
            x = (pin - (count - 1) / 2) * 0.0034
            b.cylinder("gold", (x, row, 0.0376), 0.00055, 0.0032, axis="z", segments=8)
    for x in (-0.0165, 0.0165):
        b.cylinder("chrome", (x, 0.014, 0.034), 0.0028, 0.0075, axis="z", segments=6)
        b.cylinder("cavity", (x, 0.014, 0.0378), 0.0012, 0.0012, axis="z", segments=8)
    # Rear (-Z): Molded rubber strain-relief collar & USB receptacle.
    _usb_receptacle(b, 0, 0.014, -0.029, 0.011, 0.005, face=-1)
    b.cylinder("rubber", (0, 0.014, -0.0335), 0.0048, 0.007, axis="z", segments=14)
    # High-DPI top faceplate decal with CAN FD specs and LED legends.
    b.decal(
        "can-top",
        textures.tex_usb_can_fd_top(),
        (0, 0.0253, 0.0),
        0.082,
        0.048,
        face="+y",
        metallic=0.10,
        roughness=0.38,
    )
    if b.detail == "detail":
        _case_sides(b, 0.094, 0.019, 0, 0.038, grip=True)
    return b


def ble_development_kit() -> Builder:
    """BLE 5.3 radio evaluation kit with full silkscreen PCB, RF module shield, coin-cell holder & headers."""
    b = Builder()
    b.rounded_box("pcb_blue", (0, 0.0048, 0), (0.114, 0.0018, 0.072), 0.0028, axis="y", corner_segs=5)
    b.decal(
        "ble-board",
        textures.tex_ble_devkit_pcb(),
        (0, 0.0059, 0.0),
        0.110,
        0.068,
        face="+y",
        metallic=0.08,
        roughness=0.40,
    )
    for x in (-0.050, 0.050):
        for z in (-0.030, 0.030):
            b.cylinder("rubber", (x, 0.002, z), 0.0036, 0.004, segments=12)
            b.cylinder("gold", (x, 0.0060, z), 0.0022, 0.0004, segments=12)
            b.cylinder("cavity", (x, 0.0063, z), 0.0012, 0.0003, segments=10)
        b.box("chip_black", (x, 0.0080, 0), (0.0048, 0.0045, 0.044))
        for pin in range(14):
            b.box("gold", (x, 0.0106, (pin - 6.5) * 0.0030), (0.0010, 0.0016, 0.0010))
    # Removable RF daughterboard with metallic EMI shield can & meander PCB antenna.
    for x in (-0.015, 0.015):
        b.box("chip_black", (x, 0.0074, -0.008), (0.004, 0.0032, 0.034))
    b.rounded_box("pcb_green", (0, 0.0098, -0.008), (0.038, 0.0016, 0.038), 0.0015, axis="y")
    b.beveled_box("aluminum_brushed", (0, 0.0124, -0.004), (0.027, 0.0036, 0.022), 0.0006)
    for index in range(8):
        x = -0.0105 + index * 0.003
        b.box("copper", (x, 0.0108, -0.021), (0.0008, 0.0003, 0.007))
        if index < 7:
            b.box("copper", (x + 0.0015, 0.0108, -0.021 + (-1) ** index * 0.0032), (0.0038, 0.0003, 0.0008))
    # Edge SMA RF test connector on rear (-Z) + CR2032 chrome coin-cell holder on right.
    b.cylinder("gold", (0.0, 0.010, -0.039), 0.0036, 0.007, axis="z", segments=12)
    b.cylinder("cavity", (0.0, 0.010, -0.0426), 0.0020, 0.0008, axis="z", segments=10)
    b.cylinder("chrome", (0.031, 0.0078, -0.012), 0.0105, 0.0036, segments=18)
    b.box("bezel_dark", (0.031, 0.0074, -0.020), (0.014, 0.0032, 0.005))
    # Front USB-C port, tactile RESET/USER switches & status LEDs.
    _usb_receptacle(b, 0.026, 0.0082, 0.0355, 0.010, 0.0042)
    for x, cap_mat in ((-0.028, "rubber"), (-0.016, "usb_blue")):
        b.box("steel", (x, 0.0072, 0.025), (0.0062, 0.0026, 0.0062))
        b.cylinder(cap_mat, (x, 0.0092, 0.025), 0.0021, 0.0018, segments=12)
    for lx, mat in ((-0.036, "led_green"), (-0.030, "led_cyan")):
        b.box(mat, (lx, 0.0068, 0.014), (0.0024, 0.0014, 0.0024))
    if b.detail == "detail":
        _decoupling_caps(b, 0, 0.0059, 0.016, 10)
    return b


def current_profiler() -> Builder:
    """Open PPK2-style current-measurement board with full silkscreen, dual USB, shunts & logic headers."""
    b = Builder()
    b.rounded_box("pcb_green", (0, 0.005, 0), (0.090, 0.002, 0.058), 0.003, axis="y", corner_segs=5)
    b.decal(
        "profiler-board",
        textures.tex_current_profiler_pcb(),
        (0, 0.0062, 0.0),
        0.086,
        0.054,
        face="+y",
        metallic=0.08,
        roughness=0.40,
    )
    for x in (-0.039, 0.039):
        for z in (-0.024, 0.024):
            b.cylinder("rubber", (x, 0.002, z), 0.0034, 0.004, segments=12)
            b.cylinder("gold", (x, 0.0064, z), 0.0022, 0.0004, segments=12)
    for x in (-0.018, 0.018):
        _usb_receptacle(b, x, 0.0088, -0.029, 0.010, 0.0042, face=-1)
    # Main measurement ADC & MCU packages.
    b.beveled_box("chip_black", (0.016, 0.0080, -0.008), (0.014, 0.0036, 0.013), 0.0006)
    b.beveled_box("chip_black", (-0.004, 0.0076, -0.011), (0.009, 0.0028, 0.009), 0.0005)
    for pin in range(8):
        x = 0.011 + pin * 0.0015
        b.box("gold", (x, 0.0068, -0.015), (0.00065, 0.001, 0.0022))
    # Precision current-sense shunt bank.
    for offset in range(5):
        b.box("steel", (-0.033 + offset * 0.0052, 0.0074, -0.008), (0.0038, 0.0024, 0.0065))
        b.box("chrome", (-0.033 + offset * 0.0052, 0.0074, -0.0112), (0.0038, 0.0024, 0.0008))
        b.box("chrome", (-0.033 + offset * 0.0052, 0.0074, -0.0048), (0.0038, 0.0024, 0.0008))
    # Front shrouded 4-pin DUT power header & 10-pin logic analyzer header.
    for x, pins, material in ((-0.020, 4, "socket"), (0.014, 10, "bezel_dark")):
        b.rounded_collar(
            material,
            (x, 0.0100, 0.022),
            (pins * 0.0025 + 0.004, 0.0078, 0.008),
            0.001,
            0.0018,
            axis="y",
            corner_segs=3,
        )
        for pin in range(pins):
            px = x + (pin - (pins - 1) / 2) * 0.0025
            b.box("gold", (px, 0.0096, 0.022), (0.0007, 0.0070, 0.0007))
    # Power slide switch & status LEDs.
    b.box("chrome", (0.034, 0.0076, -0.014), (0.004, 0.0030, 0.009))
    b.box("bezel_dark", (0.034, 0.0096, -0.015), (0.0028, 0.0020, 0.0032))
    b.box("led_green", (0.034, 0.0070, 0.000), (0.0024, 0.0018, 0.0024))
    b.box("led_amber", (0.034, 0.0070, 0.006), (0.0024, 0.0018, 0.0024))
    if b.detail == "detail":
        _decoupling_caps(b, 0.016, 0.0062, 0.001, 7)
    return b


def industrial_usb_hub() -> Builder:
    """Seven-port metal bench/DIN hub with crisp numbered faceplate, mounting flanges & DC terminal block."""
    b = Builder()
    b.beveled_box("bezel_dark", (0, 0.0155, 0), (0.160, 0.027, 0.068), 0.002)
    for x in (-0.090, 0.090):
        b.rounded_box("steel", (x, 0.0015, 0), (0.024, 0.003, 0.062), 0.003, axis="y")
        for z in (-0.020, 0.020):
            b.cylinder("cavity", (x, 0.0031, z), 0.003, 0.0005, segments=14)
    # 7 front USB 3.2 ports with glowing port-power LEDs.
    for port in range(7):
        x = (port - 3) * 0.0205
        _usb_receptacle(b, x, 0.0125, 0.034, 0.015, 0.0062)
        b.box("led_green", (x, 0.0235, 0.0342), (0.0024, 0.0016, 0.0012))
    # Rear USB 3.0 Type-B host port + green Phoenix 2-pin 7-48V DC power terminal block + DIN bracket.
    _usb_receptacle(b, -0.044, 0.015, -0.034, 0.013, 0.0115, face=-1)
    b.rounded_box("phoenix_green", (0.046, 0.0145, -0.038), (0.022, 0.014, 0.012), 0.002)
    for x in (0.041, 0.051):
        b.cylinder("chrome", (x, 0.0220, -0.039), 0.0024, 0.0016, segments=12)
        b.box("cavity", (x, 0.0145, -0.0442), (0.0046, 0.0046, 0.0005))
    b.box("steel", (0.0, 0.014, -0.036), (0.032, 0.018, 0.004))  # DIN clip tab
    # Full-top crisp silkscreen decal aligned with ports 1..7.
    b.decal(
        "hub-top",
        textures.tex_industrial_usb_hub_top(),
        (0.0, 0.0294, 0.0),
        0.152,
        0.060,
        face="+y",
        metallic=0.18,
        roughness=0.42,
    )
    if b.detail == "detail":
        _case_sides(b, 0.160, 0.016, 0, 0.046)
    return b


def pcb_assembly_holder() -> Builder:
    """Weighted bench holder with sliding jaws, pivot knobs, and a populated silkscreened DUT PCB."""
    b = Builder()
    b.rounded_box("frame", (0, 0.007, 0), (0.252, 0.014, 0.152), 0.010, axis="y")
    for z in (-0.057, 0.057):
        b.box("rail", (0, 0.018, z), (0.222, 0.009, 0.009))
    for x in (-0.084, 0.084):
        b.beveled_box("panel", (x, 0.027, 0), (0.032, 0.027, 0.133), 0.003)
        b.beveled_box("accent", (x, 0.052, 0), (0.021, 0.040, 0.039), 0.002)
        side = -1 if x < 0 else 1
        b.cylinder("chrome", (x + side * 0.014, 0.061, 0), 0.005, 0.011, axis="x", segments=12)
        b.cylinder("rubber", (x + side * 0.022, 0.061, 0), 0.012, 0.010, axis="x", segments=16)
        b.box("chip_black", (x - side * 0.009, 0.071, 0), (0.019, 0.006, 0.060))
        b.box("chip_black", (x - side * 0.009, 0.079, 0), (0.019, 0.006, 0.036))
    b.rounded_box("pcb_green", (0, 0.075, 0), (0.155, 0.0018, 0.089), 0.003, axis="y")
    b.decal(
        "holder-pcb",
        textures.tex_pcb_holder_board(),
        (0, 0.0762, 0),
        0.148,
        0.082,
        face="+y",
        metallic=0.08,
        roughness=0.40,
    )
    b.beveled_box("chip_black", (-0.014, 0.0784, -0.004), (0.026, 0.0045, 0.026), 0.001)
    for x in (-0.050, 0.014, 0.048):
        b.box("aluminum_brushed", (x, 0.0802, 0.026), (0.014, 0.008, 0.012))
    for offset in range(10):
        x = -0.052 + offset * 0.0115
        b.box("gold", (x, 0.0765, -0.036), (0.003, 0.0005, 0.009))
    if b.detail == "detail":
        _decoupling_caps(b, -0.014, 0.0762, 0.012, 12)
        for x in (-0.084, 0.084):
            for z in (-0.057, 0.057):
                _flush_screw(b, (x, 0.0405, z), axis="y")
    return b


def differential_probe() -> Builder:
    """Active high-voltage differential probe head with crisp silkscreen, range slider & strain relief."""
    b = Builder()
    b.rounded_box("bezel_dark", (0, 0.0115, -0.006), (0.046, 0.019, 0.108), 0.006, axis="y", corner_segs=6)
    b.rounded_box("yellow_safety", (0, 0.0125, 0.045), (0.044, 0.021, 0.024), 0.006, axis="y", corner_segs=6)
    for x in (-0.013, 0.013):
        b.box("rubber", (x, 0.001, -0.006), (0.008, 0.002, 0.052))
    # Paired red (+) and black (-) 4mm shrouded probe input sockets at +Z nose.
    for x, material in ((-0.010, "red_safety"), (0.010, "frame")):
        b.cylinder(material, (x, 0.012, 0.058), 0.0062, 0.011, axis="z", segments=16)
        b.cylinder("cavity", (x, 0.012, 0.0636), 0.0032, 0.0008, axis="z", segments=14)
        b.cylinder("gold", (x, 0.012, 0.0628), 0.0012, 0.0022, axis="z", segments=10)
    # Flexible ribbed rubber output strain-relief boot at -Z.
    for i, z in enumerate((-0.061, -0.065, -0.069, -0.073)):
        b.cylinder("rubber", (0, 0.012, z), 0.0058 - i * 0.0005, 0.0045, axis="z", segments=14)
    b.cylinder("rubber", (0, 0.012, -0.078), 0.0028, 0.009, axis="z", segments=14)
    # Full-top crisp silkscreen decal with attenuation & +/- polarity markings.
    b.decal(
        "probe-top",
        textures.tex_differential_probe_top(),
        (0, 0.0213, -0.012),
        0.039,
        0.088,
        face="+y",
        metallic=0.08,
        roughness=0.40,
    )
    b.rounded_box("steel", (0, 0.0220, 0.004), (0.014, 0.0026, 0.007), 0.0012, axis="y")
    b.box("rubber", (0.0035, 0.0242, 0.004), (0.005, 0.003, 0.005))
    b.box("led_green", (-0.008, 0.0220, 0.018), (0.0032, 0.0016, 0.0032))
    if b.detail == "detail":
        _case_sides(b, 0.046, 0.0115, -0.012, 0.065, grip=True)
    return b


def open_frame_rack_12u() -> Builder:
    """Compact four-post 12U rack with floor feet, numbered unit scales, cage-nut holes and cable rings.

    The rails span exactly 12 × 44.45 mm, recorded in ``asset.extras.labmango_rack`` so the dashboard mounts
    units on them instead of guessing from the model height.
    """
    b = Builder()
    units, depth = 12, 0.660
    bottom = 0.045
    span = units * U_PITCH
    h = bottom + span + 0.0436
    rail_cy = bottom + span / 2
    b.extras["labmango_rack"] = rack_zone(units, bottom)
    for side in (-1, 1):
        x = side * 0.246
        b.beveled_box("frame", (x, 0.027, 0), (0.108, 0.036, depth), 0.003)
        b.box("panel", (x, h - 0.023, 0), (0.06, 0.046, depth - 0.018))
        for end in (-1, 1):
            z = end * 0.303
            b.cylinder("rubber", (x, 0.0045, z), 0.024, 0.009, segments=16)
            b.box("frame", (x, h / 2, z), (0.058, h - 0.076, 0.050))
            b.box("rail", (x, rail_cy, z + end * 0.026), (0.030, span, 0.006))
            b.decal(
                "scale",
                textures.rack_scale(units),
                (x - side * 0.004, rail_cy, z + end * 0.0292),
                0.02,
                span,
                face="+z" if end > 0 else "-z",
            )
            for index in range(units):
                for pitch in (0.00635, 0.022225, 0.0381):
                    y = bottom + index * U_PITCH + pitch
                    b.box("cavity", (x + side * 0.008, y, z + end * 0.0292), (0.009, 0.009, 0.0004))
        # Vertical cable rings on the rear posts.
        for i in range(3):
            y = bottom + 0.09 + i * (span - 0.18) / 2
            b.rounded_collar(
                "bezel_dark", (side * 0.3, y, -0.303), (0.05, 0.012, 0.05), 0.006, 0.02, axis="y", corner_segs=6
            )
    for y in (0.027, h - 0.023):
        for z in (-0.303, 0.303):
            b.beveled_box("frame", (0, y, z), (0.49, 0.038, 0.054), 0.002)
    b.box("panel", (0, 0.30, -0.309), (0.45, 0.035, 0.022))  # rear cable tie bar
    for x in (-0.17, -0.085, 0, 0.085, 0.17):
        b.box("cavity", (x, 0.30, -0.2978), (0.022, 0.010, 0.0004))
    if b.detail == "detail":
        for side in (-1, 1):
            for end in (-1, 1):
                _rail_cage_nuts(b, side * 0.254, end * 0.3292, bottom, units, end, step=2)
            # Base and top-frame bolts, and the levelling feet's lock nuts above each pad.
            for end in (-1, 1):
                for dz in (-0.015, 0.015):
                    b.cylinder("chrome", (side * 0.246, 0.0451, end * 0.303 + dz), 0.005, 0.0004, segments=12)
                b.cylinder("satin_alloy", (side * 0.29, 0.0128, end * 0.303), 0.0075, 0.0076, segments=6)
    return b


_ASSEMBLY_TABLE_SIZE = (1.600, 0.750, 0.900)  # width, depth, surface height in metres
_TIERED_BENCH_HEIGHT = 1.54
_STANDING_DESK_HEIGHT = 1.08
_ISOLATION_TABLE_HEIGHT = 0.86


def esd_assembly_table() -> Builder:
    """Open laboratory assembly table with a grounded mat and a clear work area."""
    b = Builder()
    w, d, top = _ASSEMBLY_TABLE_SIZE
    for x in (-0.72, 0.72):
        for z in (-0.315, 0.315):
            b.cylinder("rubber", (x, 0.014, z), 0.032, 0.028, segments=16)
            b.box("light_grey", (x, 0.444, z), (0.054, 0.844, 0.054))
            b.box("panel", (x, 0.084, z + 0.028), (0.032, 0.052, 0.004))
        b.box("light_grey", (x, 0.24, 0), (0.042, 0.048, 0.630))
    b.box("light_grey", (0, 0.24, -0.315), (1.44, 0.048, 0.042))
    b.box("panel", (0, 0.818, -0.275), (1.43, 0.085, 0.036))  # rear apron
    b.beveled_box("worktop", (0, top - 0.022, 0), (w, 0.036, d), 0.004)
    b.rounded_box("esd_mat", (0, top - 0.002, 0.017), (w - 0.10, 0.004, d - 0.12), 0.014, axis="y")
    b.cylinder("chrome", (w / 2 - 0.032, top - 0.002, -d / 2 + 0.08), 0.007, 0.004, segments=14)
    b.box("accent", (w / 2 - 0.031, top - 0.003, -d / 2 + 0.105), (0.025, 0.002, 0.013))
    if b.detail == "detail":
        _equipment_plate(b, "GROUND POINT", (0.62, top - 0.022, d / 2))
        for x in (-0.72, 0.72):
            for z in (-0.315, 0.315):
                for dy in (-0.017, 0.017):
                    _flush_screw(b, (x, 0.084 + dy, z + 0.030), radius=0.0035)
                b.cylinder("steel", (x, 0.029, z), 0.031, 0.002)
                for y in (0.231, 0.249):
                    _flush_screw(b, (x + math.copysign(0.027, x), y, z), axis="x", sign=-1 if x < 0 else 1)
        for x in (-0.72, 0.72):
            for z in (-0.315, 0.315):
                b.beveled_box("steel", (x, top - 0.052, z), (0.093, 0.028, 0.088), 0.003)
                for dx in (-0.033, 0.033):
                    for dz in (-0.029, 0.029):
                        _flush_screw(b, (x + dx, top - 0.066, z + dz), axis="y", sign=-1, radius=0.004)
    return b


def two_tier_instrument_bench() -> Builder:
    """Assembly worktop with two full-width instrument shelves above the rear edge."""
    b = esd_assembly_table()
    w, d, top = _ASSEMBLY_TABLE_SIZE
    shelf_depth = 0.262  # Bench layout uses 35% of the 750 mm worktop, rounded down to millimetres.
    shelf_z = (shelf_depth - d) / 2
    upright_height = _TIERED_BENCH_HEIGHT - top
    for x in (-0.755, 0.755):
        b.box("aluminum_brushed", (x, top + upright_height / 2, -0.351), (0.037, upright_height, 0.045))
        for index in range(10):
            b.box("cavity", (x, top + 0.070 + index * 0.052, -0.328), (0.009, 0.017, 0.001))
    for rise in (0.30, 0.60):
        y = top + rise
        # Place the deck 2 mm inside the procedural overlay's top and perimeter.
        b.box("light_grey", (0, y - 0.013, shelf_z), (w - 0.004, 0.022, shelf_depth - 0.004))
        b.box("panel", (0, y - 0.033, shelf_z + shelf_depth / 2 - 0.02), (w - 0.06, 0.018, 0.034))
        for x in (-0.71, 0.71):
            b.box("steel", (x, y - 0.036, shelf_z - 0.012), (0.035, 0.025, shelf_depth - 0.04))
    b.box("panel", (0, 1.00, -0.350), (1.42, 0.068, 0.042))
    for x in (-0.55, -0.4, -0.25, 0.25, 0.4, 0.55):
        b.box("socket", (x, 1.00, -0.327), (0.045, 0.039, 0.006))
        for slot in (-0.009, 0.009):
            b.box("cavity", (x + slot, 1.003, -0.3238), (0.004, 0.012, 0.0004))
    return b


def sit_stand_engineering_desk() -> Builder:
    """Engineering desk in a standing position with telescoping columns and cable tray."""
    b = Builder()
    top = _STANDING_DESK_HEIGHT
    for x in (-0.60, 0.60):
        b.beveled_box("frame", (x, 0.0225, 0), (0.092, 0.036, 0.67), 0.005)
        for z in (-0.289, 0.289):
            b.cylinder("rubber", (x, 0.005, z), 0.027, 0.010, segments=14)
        b.rounded_box("panel", (x, 0.25, -0.06), (0.083, 0.43, 0.12), 0.009, axis="y")
        b.rounded_box("steel", (x, 0.60, -0.06), (0.064, 0.42, 0.094), 0.006, axis="y")
        b.rounded_box("panel", (x, 0.89, -0.06), (0.049, 0.315, 0.071), 0.004, axis="y")
        b.box("frame", (x, 1.027, -0.04), (0.13, 0.038, 0.55))
    b.box("frame", (0, 1.02, -0.10), (1.20, 0.048, 0.07))
    b.rounded_box("wood_top", (0, top - 0.016, 0), (1.50, 0.032, 0.75), 0.025, axis="y")
    # Leave the rear cable channel open at both ends.
    b.box("panel", (0, 0.94, -0.28), (1.07, 0.017, 0.136))
    for z in (-0.343, -0.217):
        b.box("panel", (0, 0.97, z), (1.07, 0.065, 0.010))
    for x in (-0.52, 0.52):
        b.cylinder("rubber", (x, top - 0.001, -0.275), 0.032, 0.002, segments=20)
        b.box("cavity", (x, top + 0.00015, -0.275), (0.044, 0.0003, 0.009))
    b.rounded_box("frame", (0.57, 1.029, 0.351), (0.145, 0.037, 0.038), 0.006)
    b.box("screen", (0.531, 1.029, 0.3702), (0.034, 0.013, 0.0004))
    for x in (0.572, 0.593, 0.614):
        b.box("steel", (x, 1.029, 0.3708), (0.012, 0.012, 0.0014))
    if b.detail == "detail":
        _equipment_plate(b, "LIFT  /  1.08 m", (-0.57, top - 0.016, 0.375), 0.100)
        for x in (-0.60, 0.60):
            for z in (-0.289, 0.289):
                for dx in (-0.023, 0.023):
                    _flush_screw(b, (x + dx, 0.0405, z), axis="y", radius=0.004)
            for width, depth, y in ((0.083, 0.12, 0.465), (0.064, 0.094, 0.81)):
                b.rounded_collar("rubber", (x, y + 0.002, -0.06), (width, 0.004, depth), 0.006, 0.007, axis="y")
        for x in (-0.60, 0.60):
            for z in (-0.28, 0.20):
                b.beveled_box("steel", (x, 1.041, z), (0.146, 0.013, 0.047), 0.003)
                for dx in (-0.056, 0.056):
                    for dz in (-0.014, 0.014):
                        _flush_screw(b, (x + dx, 1.0345, z + dz), axis="y", sign=-1, radius=0.004)
    return b


def vibration_isolation_table() -> Builder:
    """Precision test table with a thick flat deck on four isolators."""
    b = Builder()
    for x in (-0.48, 0.48):
        for z in (-0.29, 0.29):
            b.cylinder("rubber", (x, 0.015, z), 0.058, 0.030, segments=16)
            b.cylinder("rail", (x, 0.047, z), 0.026, 0.038, segments=12)
            b.beveled_box("dark_blue", (x, 0.363, z), (0.112, 0.605, 0.112), 0.006)
            b.cylinder("steel", (x, 0.677, z), 0.070, 0.025, segments=20)
            b.cylinder("rubber", (x, 0.714, z), 0.060, 0.049, segments=20)
            b.cylinder("steel", (x, 0.747, z), 0.067, 0.018, segments=20)
        b.box("dark_blue", (x, 0.22, 0), (0.060, 0.072, 0.58))
    b.box("dark_blue", (0, 0.22, -0.29), (0.96, 0.072, 0.06))
    b.box("dark_blue", (0, 0.62, 0.29), (0.96, 0.090, 0.06))
    b.beveled_box("cast_aluminum", (0, _ISOLATION_TABLE_HEIGHT - 0.052, 0), (1.18, 0.104, 0.76), 0.007)
    b.box("panel", (0, 0.813, 0.381), (1.12, 0.073, 0.002))
    b.box("aluminum_brushed", (-0.42, 0.812, 0.383), (0.13, 0.034, 0.002))
    if b.detail == "detail":
        _equipment_plate(b, "ISOLATION TABLE", (-0.42, 0.812, 0.384), 0.105)
        # Radial bellows rings and plate bolts on the four pneumatic isolators.
        for x in (-0.48, 0.48):
            for z in (-0.29, 0.29):
                for y in (0.696, 0.708, 0.720, 0.732):
                    b.cylinder("rubber", (x, y, z), 0.064, 0.004, segments=28)
                for dx in (-0.036, 0.036):
                    for dz in (-0.036, 0.036):
                        _flush_screw(b, (x + dx, 0.6895, z + dz), axis="y", radius=0.004)
    return b


def esd_parts_bin() -> Builder:
    """Hollow, stackable parts container with a low pick lip and front label pocket."""
    b = Builder()
    w, d, h = 0.230, 0.355, 0.146
    b.beveled_box("panel", (0, 0.008, 0), (w - 0.01, 0.016, d - 0.008), 0.003)
    for x in (-0.108, 0.108):
        b.beveled_box("dark_blue", (x, 0.078, -0.048), (0.013, 0.125, 0.254), 0.002)
        b.box("dark_blue", (x, 0.048, 0.122), (0.013, 0.064, 0.085))
        b.box("panel", (x, h - 0.005, -0.046), (0.022, 0.010, 0.258))
        for z in (-0.126, -0.062, 0.002, 0.064):
            b.box("panel", (x, 0.065, z), (0.025, 0.087, 0.012))
    b.beveled_box("dark_blue", (0, 0.079, -0.168), (w, 0.134, 0.015), 0.002)
    b.beveled_box("dark_blue", (0, 0.039, 0.169), (w, 0.059, 0.017), 0.002)
    _storage_card(b, "ESD", 0, 0.039, 0.1775)
    for side in (-1, 1):
        x = side * 0.072
        b.beveled_box("dark_blue", (x, 0.128, -0.181), (0.038, 0.008, 0.011), 0.001)
        b.beveled_box("panel", (x, 0.118, -0.185), (0.038, 0.012, 0.003), 0.001)
        for z in (-0.141, 0.041):
            b.beveled_box("frame", (side * 0.107, 0.144, z), (0.013, 0.012, 0.035), 0.002)
            b.beveled_box("frame", (side * 0.104, 0.006, z), (0.018, 0.012, 0.040), 0.002)
        for z in (0.012, 0.044, 0.076, 0.108):
            # Reinforcing ribs tie the base into the side without intruding on the picking area.
            b.beveled_box("panel", (side * 0.112, 0.042, z), (0.014, 0.056, 0.009), 0.002)
        if b.detail == "detail":
            for z in (-0.137, 0.037):
                b.rounded_collar(
                    "cavity", (side * 0.105, 0.001, z), (0.012, 0.002, 0.023), 0.002, 0.004, axis="y", corner_segs=3
                )
            for i in range(9):
                b.beveled_box("dark_blue", (side * 0.115, 0.049, 0.085 + 0.009 * i), (0.003, 0.048, 0.004), 0.001)
            for z in (-0.126, -0.062, 0.002, 0.064):
                b.beveled_box("panel", (side * 0.117, 0.119, z), (0.006, 0.019, 0.012), 0.001)
    b.storage_spec = {
        "schema_version": 1,
        "compartments": [_storage_space("bin", "Picking bin", "tray", (0, 0.016, 0), (198, 120, 314))],
        "actuators": [],
    }
    return b


def instrument_transit_case() -> Builder:
    """514 × 220 × 402 mm transit case, typical of a medium instrument case."""
    b = Builder()
    b.rounded_box("panel", (0, 0.008, -0.011), (0.51, 0.016, 0.342), 0.024, axis="y")
    b.rounded_collar("panel", (0, 0.078, -0.011), (0.51, 0.124, 0.342), 0.012, 0.024, axis="y")
    b.rounded_collar("rubber", (0, 0.144, -0.011), (0.514, 0.008, 0.346), 0.014, 0.025, axis="y")
    # A removable 27 × 18 cube pad below the cut-outs for the instrument and probe.
    b.box("rubber", (0, 0.028, -0.011), (0.468, 0.024, 0.312))
    b.decal("pick_foam", textures.pick_foam(), (0, 0.0404, -0.011), 0.468, 0.312, face="+y", roughness=0.9)
    for sign in (-1, 1):
        b.box("rubber", (0, 0.082, -0.011 + sign * 0.136), (0.468, 0.084, 0.040))
        b.box("rubber", (0.213 * sign, 0.082, -0.011), (0.042, 0.084, 0.232))
    b.box("rubber", (0.117, 0.082, -0.011), (0.022, 0.084, 0.232))
    lid = b.part("lid", (0, 0.148, -0.184))
    lid.rounded_collar("dark_blue", (0, 0.026, 0.173), (0.514, 0.052, 0.346), 0.014, 0.025, axis="y")
    lid.rounded_box("dark_blue", (0, 0.058, 0.173), (0.514, 0.012, 0.346), 0.025, axis="y")
    lid.box("rubber", (0, 0.044, 0.173), (0.468, 0.016, 0.312))
    for x in (-0.198, -0.148, 0.148, 0.198):
        lid.rounded_box("panel", (x, 0.068, 0.173), (0.023, 0.008, 0.28), 0.007, axis="y")
    for x in (-0.178, 0.178):
        b.beveled_box("frame", (x, 0.117, 0.164), (0.058, 0.046, 0.008), 0.002)
        lid.beveled_box("steel", (x, 0.012, 0.350), (0.046, 0.024, 0.008), 0.002)
        b.cylinder("frame", (x, 0.148, -0.184), 0.009, 0.06, "x", segments=14)
        b.cylinder("chrome", (x, 0.119, 0.172), 0.008, 0.008, "z", segments=12)
        for sx in (-1, 1):
            b.rotated_box("chrome", (x + sx * 0.011, 0.119, 0.179), (0.018, 0.012, 0.006), rz=sx * 0.25)
        if b.detail == "detail":
            _chassis_screws(b, [(x + dx, 0.101, 0.168) for dx in (-0.022, 0.022)])
            for side in (-1, 1):
                lid.cylinder("steel", (x + side * 0.040, 0, 0), 0.009, 0.019, "x")
                lid.box("chrome", (x + side * 0.014, 0.010, 0.355), (0.004, 0.02, 0.003))
            b.rounded_collar("chrome", (x, 0.131, 0.171), (0.038, 0.031, 0.004), 0.003, 0.005)
    for x in (-0.060, 0.060):
        b.box("frame", (x, 0.074, 0.175), (0.026, 0.024, 0.030))
    b.rounded_box("rubber", (0, 0.074, 0.198), (0.145, 0.025, 0.022), 0.010)
    b.cylinder("panel", (0.106, 0.088, 0.163), 0.014, 0.006, "z", segments=14)
    b.cylinder("frame", (0.106, 0.088, 0.169), 0.011, 0.006, "z", segments=12)
    if b.detail == "detail":
        for i in range(6):
            b.box("cavity", (0.106, 0.083 + 0.002 * i, 0.1723), (0.014, 0.001, 0.0006))
        for i in range(23):
            lid.cylinder("rubber", (-0.22 + 0.02 * i, 0.036, 0.173), 0.009, 0.303, "z", segments=10)
        for i in range(11):
            b.cylinder("frame", (-0.04 + 0.008 * i, 0.074, 0.198), 0.011, 0.003, "x")
    b.storage_spec = {
        "schema_version": 1,
        "compartments": [
            _storage_space("tray", "Foam insert", "tray", (-0.043, 0.0404, -0.011), (296, 100, 230), "lid")
        ],
        "actuators": [_storage_hinge("lid", -95, "tray", "x")],
    }
    return b


def ventilated_equipment_locker() -> Builder:
    """Six individual steel compartments (3×2 grid) with individually hinged ventilated doors."""
    b = Builder()
    w, h, d = 0.90, 1.84, 0.455
    plinth_h = 0.075
    wall, back, bottom, top = 0.018, 0.016, 0.020, 0.020
    b.box("frame", (0.0, plinth_h / 2, 0.0), (0.86, plinth_h, 0.425))
    _hollow_carcass(b, "light_grey", w, h - plinth_h, d, plinth_h, wall=wall, back=back, bottom=bottom, top=top)

    inner_w = w - 2 * wall  # 0.864 m
    inner_h = h - plinth_h - bottom - top  # 1.725 m
    inner_d = d - back - 0.008  # 0.431 m
    # Two vertical internal dividers + one horizontal center shelf dividing into 6 compartments.
    mid_y = 0.960
    b.box("steel", (0.0, mid_y, back / 2 - 0.002), (inner_w, 0.016, inner_d))
    for vx in (-0.143, 0.143):
        b.box("steel", (vx, plinth_h + bottom + inner_h / 2, back / 2 - 0.002), (0.012, inner_h, inner_d))

    door_w = 0.276
    door_h = 0.848
    door_t = 0.015
    hinge_z = d / 2 + door_t / 2 + 0.002  # 0.237 m
    bay_centers_x = (-0.286, 0.0, 0.286)
    bay_rows = (
        ("Lower", 0.532, plinth_h + bottom, 850),
        ("Upper", 1.391, mid_y + 0.008, 845),
    )
    col_labels = ("Left", "Center", "Right")
    compartments = []
    actuators = []
    idx = 0
    for row_label, cy, floor_y, clear_h in bay_rows:
        for col_idx, cx in enumerate(bay_centers_x):
            idx += 1
            comp_id = f"locker_{idx}"
            door_name = f"door_{idx}"
            # Left-hinged door swings outward (-105 deg around Y).
            hinge_x = cx - door_w / 2
            dp = b.part(door_name, pivot=(round(hinge_x, 6), cy, round(hinge_z, 6)))
            dx = door_w / 2
            dp.beveled_box("dark_blue", (dx, 0.0, 0.0), (door_w, door_h, door_t), 0.003)
            for vent in range(5):
                vy = 0.245 + vent * 0.025
                dp.rounded_box("cavity", (dx, vy, door_t / 2 + 0.0005), (0.159, 0.010, 0.001), 0.004, corner_segs=3)
            if b.detail == "detail":
                for y in (-0.32, 0.0, 0.32):
                    _cabinet_hinge(dp, y, 1, door_t)
                dp.box("cavity", (dx + 0.092, -0.024, 0.0162), (0.002, 0.012, 0.0004))
            dp.decal(f"locker_{idx}", textures.storage_card(f"L{idx:02d}"), (dx, 0.163, 0.0107), 0.086, 0.019)
            dp.box("steel", (dx, 0.163, door_t / 2 + 0.001), (0.102, 0.037, 0.002))
            dp.box("socket", (dx, 0.163, door_t / 2 + 0.0023), (0.089, 0.025, 0.001))
            dp.rounded_box("frame", (dx + 0.092, 0.0, door_t / 2 + 0.002), (0.047, 0.106, 0.006), 0.006)
            dp.box("rail", (dx + 0.092, 0.016, door_t / 2 + 0.006), (0.021, 0.036, 0.005))
            dp.cylinder("chrome", (dx + 0.092, -0.024, door_t / 2 + 0.006), 0.009, 0.005, axis="z", segments=10)
            compartments.append(
                {
                    "id": comp_id,
                    "label": f"Locker {idx} ({row_label} {col_labels[col_idx]})",
                    "kind": "locker",
                    "width_mm": 264,
                    "depth_mm": 410,
                    "height_mm": clear_h,
                    "attach_to_node": None,
                    "surface_origin_m": [round(cx, 6), round(floor_y, 6), 0.004],
                    "door_nodes": [door_name],
                }
            )
            actuators.append(
                {
                    "node": door_name,
                    "kind": "hinge",
                    "axis": "y",
                    "open_angle_deg": -105.0,
                    "covers_compartments": [comp_id],
                }
            )

    b.storage_spec = {
        "schema_version": STORAGE_SPEC_SCHEMA_VERSION,
        "compartments": compartments,
        "actuators": actuators,
    }
    return b


def source_measure_unit() -> Builder:
    """255 × 106 × 425 mm Keithley 2450-style benchtop SourceMeter SMU with live touchscreen & 4-wire jacks."""
    b = Builder()
    w, h, d = 0.255, 0.106, 0.425
    b.rounded_box("light_grey", (0, h / 2, 0), (w - 0.014, h - 0.014, d - 0.014), 0.008, axis="z", corner_segs=6)
    for z in (-0.203, 0.203):
        b.rounded_collar("rubber", (0, h / 2, z), (w, h, 0.017), 0.009, 0.012, axis="z", corner_segs=6)
    b.rounded_box("bezel_dark", (0, h / 2, 0.206), (0.228, 0.088, 0.010), 0.005, axis="z")
    fz = 0.2116
    b.decal(
        "smu-display",
        textures.tex_smu_front(),
        (0.0, h / 2, fz),
        0.224,
        0.084,
        face="+z",
        metallic=0.06,
        roughness=0.34,
        emissive=0.42,
    )
    # 4-wire Force/Sense shrouded 4mm safety banana jacks (HI red, LO black) + green Guard jack.
    for row_y, colour in ((h / 2 + 0.012, "red_terminal"), (h / 2 - 0.012, "bezel_dark")):
        for col_x in (0.064, 0.092):
            b.cylinder("aluminum_brushed", (col_x, row_y, fz + 0.002), 0.0074, 0.003, axis="z", segments=14)
            b.cylinder(colour, (col_x, row_y, fz + 0.0065), 0.0064, 0.008, axis="z", segments=14)
            b.cylinder("cavity", (col_x, row_y, fz + 0.0108), 0.0032, 0.001, axis="z", segments=12)
            b.cylinder("gold", (col_x, row_y, fz + 0.0100), 0.0014, 0.0024, axis="z", segments=10)
    b.cylinder("green_terminal", (0.078, 0.023, fz + 0.005), 0.0054, 0.007, axis="z", segments=14)
    b.cylinder("cavity", (0.078, 0.023, fz + 0.0088), 0.0026, 0.001, axis="z", segments=10)
    # Navigation rotary encoder & tactile control keys.
    b.cylinder("rubber", (0.028, h / 2 + 0.011, fz + 0.0055), 0.0105, 0.010, axis="z", segments=18)
    b.cylinder("aluminum_brushed", (0.028, h / 2 + 0.011, fz + 0.011), 0.0078, 0.002, axis="z", segments=18)
    for ky in (0.027, 0.039):
        for kx in (0.019, 0.036):
            b.box("steel", (kx, ky, fz + 0.0025), (0.011, 0.006, 0.003))
    # Front power switch LED + USB host receptacle.
    b.box("led_green", (-0.098, 0.019, fz + 0.002), (0.010, 0.007, 0.003))
    _usb_receptacle(b, -0.074, 0.019, fz + 0.0015, 0.014, 0.006)
    # Side cooling louver array & rear IEC/LAN/GPIB/Interlock panel.
    for side in (-1, 1):
        for index in range(12):
            b.box("cavity", (side * (w / 2 - 0.0065), h / 2, -0.115 + index * 0.014), (0.0015, 0.034, 0.005))
    b.box("panel", (0, h / 2, -0.206), (0.225, 0.086, 0.010))
    for x, width, height in ((-0.086, 0.032, 0.024), (0.013, 0.017, 0.014), (0.05, 0.012, 0.010)):
        b.box("cavity", (x, 0.045, -0.212), (width, height, 0.003))
    for x in (0.047, 0.075, 0.103):
        b.cylinder("chrome", (x, 0.076, -0.212), 0.006, 0.006, axis="z", segments=12)
    return b


def rf_shielded_test_box() -> Builder:
    """490 × 225 × 465 mm Rohde & Schwarz TS7124-style bench RF shielded fixture with cam lock & bulkhead."""
    b = Builder()
    _hollow_carcass(b, "light_grey", 0.490, 0.212, 0.465, 0.013, wall=0.034, bottom=0.034, top=0.034)
    drawer = b.part("rf_drawer", (0, 0.052, 0))
    floor = _drawer_tray(drawer, tray_w=0.394, tray_d=0.414, tray_z=0.029, side_h=0.049)
    b.storage_spec = {
        "schema_version": 2,
        "compartments": [
            {
                "id": "dut",
                "kind": "drawer",
                "label": "Shielded DUT tray",
                "door_nodes": [],
                "width_mm": 370,
                "depth_mm": 400,
                "height_mm": 120,
                "attach_to_node": "rf_drawer",
                "surface_origin_m": [0.0, floor, 0.034],
            }
        ],
        "actuators": [{"node": "rf_drawer", "kind": "slide", "axis": "z", "travel_m": 0.38, "compartment_id": "dut"}],
    }
    for x in (-0.208, 0.208):
        for z in (-0.193, 0.193):
            b.cylinder("rubber", (x, 0.008, z), 0.024, 0.016, segments=16)
        b.box("panel", (x, 0.122, -0.231), (0.034, 0.161, 0.013))
    # Top EMI honeycomb ventilation grille strip.
    b.beveled_box("panel", (0, 0.226, -0.055), (0.260, 0.005, 0.110), 0.001)
    for i in range(9):
        b.box("cavity", (-0.108 + i * 0.027, 0.229, -0.055), (0.016, 0.002, 0.084))
    # Front RF EMI gasket surround + brushed aluminum drawer face + pull handle + cam lock.
    drawer.rounded_collar("rubber", (0, 0.067, 0.2345), (0.452, 0.172, 0.004), 0.012, 0.010)
    drawer.beveled_box("aluminum_brushed", (0, 0.067, 0.243), (0.432, 0.152, 0.013), 0.006)
    for x in (-0.074, 0.074):
        drawer.box("bezel_dark", (x, 0.052, 0.260), (0.028, 0.026, 0.034))
    drawer.rounded_box("chrome", (0, 0.052, 0.279), (0.188, 0.024, 0.016), 0.006, axis="z")
    drawer.cylinder("chrome", (0.154, 0.064, 0.254), 0.013, 0.011, axis="z", segments=18)
    drawer.box("bezel_dark", (0.154, 0.070, 0.262), (0.008, 0.024, 0.008))
    drawer.box("led_green", (0.184, 0.116, 0.251), (0.008, 0.008, 0.003))
    drawer.decal(
        "shield-box-panel",
        textures.tex_rf_shield_box_front(),
        (-0.110, 0.104, 0.2504),
        0.184,
        0.062,
        face="+z",
        metallic=0.14,
        roughness=0.40,
    )
    # Rear filtered RF/data feedthrough bulkhead plate aligned with rear silkscreen.
    b.beveled_box("bezel_dark", (0, 0.119, -0.235), (0.270, 0.104, 0.010), 0.002)
    b.decal(
        "shield-box-rear",
        textures.tex_rf_shield_box_rear(),
        (0, 0.119, -0.2408),
        0.260,
        0.096,
        face="-z",
        metallic=0.18,
        roughness=0.42,
    )
    for rx in (0.093, 0.058, 0.023, -0.012):
        b.cylinder("chrome", (rx, 0.120, -0.244), 0.0072, 0.006, axis="z", segments=6)
        b.cylinder("gold", (rx, 0.120, -0.250), 0.0052, 0.010, axis="z", segments=14)
        b.cylinder("cavity", (rx, 0.120, -0.2552), 0.0024, 0.001, axis="z", segments=10)
    _usb_receptacle(b, -0.055, 0.120, -0.243, 0.015, 0.007, face=-1)
    b.rounded_box("chrome", (-0.097, 0.120, -0.244), (0.018, 0.015, 0.007), 0.0015, axis="z")
    b.box("cavity", (-0.097, 0.120, -0.2478), (0.014, 0.011, 0.0016))
    if b.detail == "detail":
        for sx in (-1, 1):
            for i in range(8):
                _flush_screw(drawer, (sx * 0.206, 0.026, 0.19 - 0.046 * i), axis="x", sign=sx)
            for sy in (-1, 1):
                _flush_screw(drawer, (sx * 0.208, 0.067 + sy * 0.066, 0.2495))
    return b


def handheld_thermal_camera() -> Builder:
    """FLIR E8 Pro style thermal camera with sculpted pistol grip, germanium lens & high-DPI heatmap display."""
    b = Builder()
    b.rounded_box("rubber", (0, 0.010, -0.014), (0.062, 0.020, 0.078), 0.009, axis="y", corner_segs=6)
    b.rotated_box("bezel_dark", (0, 0.085, -0.011), (0.048, 0.143, 0.047), rx=-0.05)
    for y in (0.040, 0.054, 0.068, 0.082, 0.096):
        for x in (-0.024, 0.024):
            b.box("rubber", (x, y, -0.013), (0.003, 0.006, 0.030))
    b.rounded_box("panel", (0, 0.165, -0.005), (0.102, 0.108, 0.082), 0.016, axis="z", corner_segs=6)
    b.rounded_collar("bin_orange", (0, 0.165, 0.027), (0.106, 0.110, 0.016), 0.006, 0.016, axis="z", corner_segs=6)
    b.rounded_box("bezel_dark", (0, 0.164, 0.040), (0.082, 0.086, 0.016), 0.009, axis="z")
    # IR germanium objective lens + visible-light MSX camera + LED worklamp.
    b.cylinder("rubber", (0, 0.176, 0.053), 0.023, 0.013, axis="z", segments=22)
    b.cylinder("chrome", (0, 0.176, 0.060), 0.017, 0.004, axis="z", segments=22)
    b.cylinder("glass", (0, 0.176, 0.0626), 0.012, 0.002, axis="z", segments=20)
    b.cylinder("glass", (0, 0.141, 0.049), 0.006, 0.003, axis="z", segments=14)
    b.cylinder("led_white", (0.020, 0.141, 0.049), 0.0042, 0.002, axis="z", segments=12)
    # Trigger button on front of grip.
    b.rounded_box("bin_orange", (0, 0.114, 0.016), (0.022, 0.019, 0.012), 0.003, axis="x")
    # Rear high-DPI ironbow thermal display + D-pad & function keys.
    b.rounded_box("rubber", (0, 0.175, -0.047), (0.086, 0.070, 0.012), 0.006, axis="z")
    b.decal(
        "thermal-display",
        textures.tex_thermal_preview(),
        (0, 0.176, -0.0535),
        0.076,
        0.056,
        face="-z",
        metallic=0.05,
        roughness=0.22,
        emissive=0.45,
    )
    b.cylinder("rail", (0, 0.128, -0.048), 0.010, 0.005, axis="z", segments=16)
    b.cylinder("bezel_dark", (0, 0.128, -0.051), 0.0045, 0.002, axis="z", segments=12)
    for x in (-0.024, 0.024):
        b.box("steel", (x, 0.130, -0.048), (0.012, 0.007, 0.003))
    if b.detail == "detail":
        _case_sides(b, 0.102, 0.165, -0.005, 0.054, grip=True)
    return b


def perforated_cleanroom_table() -> Builder:
    """Stainless-steel work table with an open perforated deck and levelling feet."""
    b = Builder()
    for x in (-0.675, 0.675):
        for z in (-0.305, 0.305):
            b.cylinder("rubber", (x, 0.012, z), 0.035, 0.024, segments=16)
            b.cylinder("chrome", (x, 0.028, z), 0.018, 0.024, segments=14)
            b.rounded_box("aluminum_brushed", (x, 0.456, z), (0.048, 0.838, 0.048), 0.003, axis="y")
        b.box("steel", (x, 0.203, 0), (0.037, 0.040, 0.610))
        b.box("steel", (x, 0.883, 0), (0.150, 0.034, 0.750))
    b.box("steel", (0, 0.203, -0.305), (1.350, 0.040, 0.037))
    for z in (-0.34625, 0.34625):
        b.box("steel", (0, 0.883, z), (1.200, 0.034, 0.0575))
    # Solid strips and short crossbars leave the perforations open in the mesh.
    for row in range(12):
        z = (row - 5.5) * 0.055
        b.box("steel", (0, 0.894, z), (1.200, 0.012, 0.030))
    for row in range(11):
        z = (row - 5) * 0.055
        for column in range(20):
            x = (column - 9.5) * 0.06
            b.box("steel", (x, 0.894, z), (0.030, 0.012, 0.025))
    if b.detail == "detail":
        _equipment_plate(b, "CLEANROOM", (-0.48, 0.883, 0.375))
        # Bolted deck mounting plates tie each weldment to the uprights.
        for x in (-0.675, 0.675):
            for z in (-0.305, 0.305):
                b.beveled_box("aluminum_brushed", (x, 0.867, z), (0.082, 0.012, 0.078), 0.003)
                for dx in (-0.028, 0.028):
                    for dz in (-0.024, 0.024):
                        _flush_screw(b, (x + dx, 0.861, z + dz), axis="y", sign=-1, radius=0.004)
                b.cylinder("satin_alloy", (x, 0.035, z), 0.021, 0.008, segments=12)
    return b


def mobile_tool_drawer_cabinet() -> Builder:
    """Low rolling tool cabinet with six articulated full-width drawers and a recessed utility top."""
    b = Builder()
    w, h_body, d = 0.648, 0.684, 0.495
    y_bottom = 0.123  # matches bottom of original 0.465 - 0.684/2 = 0.123
    _hollow_carcass(b, "tool_cabinet_teal", w, h_body, d, y_bottom, wall=0.022, back=0.020, bottom=0.020, top=0.020)
    for x in (-0.265, 0.265):
        for z in (-0.181, 0.181):
            b.cylinder("rubber", (x, 0.044, z), 0.044, 0.036, axis="x", segments=18)
            b.cylinder("rail", (x + 0.02, 0.044, z), 0.022, 0.006, axis="x", segments=16)
            b.box("panel", (x, 0.100, z), (0.051, 0.045, 0.052))
    # Recessed utility rubber top (surface height = 0.839 m, rim top = 0.857 m).
    b.beveled_box("rubber", (0.0, 0.823, 0.0), (0.660, 0.032, 0.510), 0.006)
    for x in (-0.321, 0.321):
        b.box("frame", (x, 0.848, 0.0), (0.018, 0.018, 0.510))
    b.box("frame", (0.0, 0.848, -0.246), (0.624, 0.018, 0.018))
    # Side push handle & top-right lock cylinder.
    for z in (-0.150, 0.150):
        b.box("panel", (0.337, 0.745, z), (0.041, 0.025, 0.029))
    b.cylinder("rubber", (0.351, 0.746, 0.0), 0.014, 0.314, axis="z", segments=18)
    b.cylinder("chrome", (0.280, 0.779, 0.263), 0.009, 0.008, axis="z", segments=14)

    if b.detail == "detail":
        b.box("chrome", (0.280, 0.468, -0.222), (0.018, 0.638, 0.008))
        for i in range(24):
            b.cylinder("frame", (0.351, 0.746, -0.115 + 0.01 * i), 0.0143, 0.003, "z", segments=10)
        for x in (-0.265, 0.265):
            for z in (-0.181, 0.181):
                b.cylinder("chrome", (x, 0.044, z), 0.010, 0.056, "x")
                for sx in (-1, 1):
                    b.box("steel", (x + sx * 0.022, 0.065, z), (0.004, 0.052, 0.032))
                if z > 0:
                    b.beveled_box("red_safety", (x, 0.090, z + 0.037), (0.046, 0.008, 0.038), 0.002)

    # 6 full-width pull-out drawers (bottom tallest, top shallowest).
    heights = (0.148, 0.123, 0.101, 0.082, 0.074, 0.070)
    bottom = 0.148
    tray_w = 0.580
    tray_d = 0.436
    tray_z = 0.004
    compartments = []
    actuators = []
    for idx, dh in enumerate(heights):
        num = idx + 1
        node_name = f"drawer_{num}"
        dp = b.part(node_name, pivot=(0.0, round(bottom, 6), 0.0))
        surface_y = _drawer_tray(
            dp,
            tray_w=tray_w,
            tray_d=tray_d,
            tray_z=tray_z,
            side_h=min(dh - 0.018, 0.095),
            bottom_t=0.009,
            wall_t=0.009,
            tray_mat="steel",
            liner_mat="rubber",
        )
        _drawer_fittings(dp, num, tray_w, tray_d, tray_z, surface_y, 0.262)
        dp.box("steel", (0, 0.018, 0.236), (tray_w, 0.036, 0.028))
        dp.beveled_box("tool_cabinet_teal", (0.0, dh / 2, 0.256), (0.590, dh, 0.012), 0.003)
        dp.rounded_box("rail", (0.0, dh - 0.019, 0.267), (0.523, 0.018, 0.016), 0.003)
        suffix = " (Bottom)" if idx == 0 else " (Top)" if idx == len(heights) - 1 else ""
        compartments.append(
            {
                "id": node_name,
                "label": f"Drawer {num}{suffix}",
                "kind": "drawer",
                "width_mm": 556,
                "depth_mm": 412,
                "height_mm": round((dh - 0.016) * 1000),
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
                "travel_m": 0.34,
                "compartment_id": node_name,
            }
        )
        bottom += dh + 0.007

    compartments.append(
        {
            "id": "top_tray",
            "label": "Recessed Utility Top",
            "kind": "tray",
            "width_mm": 600,
            "depth_mm": 450,
            "height_mm": 320,
            "attach_to_node": None,
            "surface_origin_m": [0.0, 0.839, 0.0],
            "door_nodes": [],
        }
    )
    b.storage_spec = {
        "schema_version": STORAGE_SPEC_SCHEMA_VERSION,
        "compartments": compartments,
        "actuators": actuators,
    }
    return b


def electronics_dry_cabinet() -> Builder:
    """Two glazed ESD dry-storage compartments with hinged doors, 6 interior shelves, desiccant unit & digital RH% controller."""
    b = Builder()
    for x in (-0.414, 0.414):
        for z in (-0.233, 0.233):
            b.cylinder("rubber", (x, 0.026, z), 0.026, 0.022, axis="x", segments=16)
            b.box("panel", (x, 0.062, z), (0.037, 0.031, 0.039))
        b.box("light_grey", (x * 1.15, 0.925, 0.0), (0.026, 1.690, 0.600))
    b.box("light_grey", (0.0, 0.925, -0.287), (0.930, 1.690, 0.025))
    # Rear interior desiccant dehumidifier module visible through glazing: a flat 12 mm unit on the back wall
    # (front face at z = -0.2745) between the 1.185 m and 1.455 m shelves, behind the usable depth of shelf 5.
    b.beveled_box("panel", (0.0, 1.32, -0.2685), (0.26, 0.23, 0.012), 0.003)
    b.box("led_green", (0.08, 1.41, -0.2615), (0.014, 0.010, 0.002))
    for y in (0.098, 0.899, 1.754):
        b.box("light_grey", (0.0, y, 0.0), (0.930, 0.036, 0.592))
    # 4 removable steel shelves (2 per bay) creating 6 spacious dry-storage levels including the 2 deck floors.
    for y in (0.375, 0.635, 1.185, 1.455):
        b.beveled_box("steel", (0.0, y, -0.008), (0.924, 0.021, 0.530), 0.003)
        b.box("rail", (0.0, y, 0.257), (0.922, 0.029, 0.010))

    # Two left-hinged glazed doors pivoted at x = -0.4635 so they swing outward (-105 deg around Y).
    hinge_x = -0.4635
    door_w = 0.927
    for door_name, y, height in (("door_lower", 0.491, 0.771), ("door_upper", 1.303, 0.790)):
        dp = b.part(door_name, pivot=(hinge_x, y, 0.294))
        cx = door_w / 2  # +0.4635 in local hinge frame
        dp.rounded_collar("panel", (cx, 0.0, 0.0), (door_w, height, 0.027), 0.034, 0.009)
        dp.box("cabinet_glazing", (cx, 0.0, 0.001), (0.864, height - 0.063, 0.002))
        for hy in (-0.26, 0.26):
            dp.box("steel", (0.0025, hy, 0.017), (0.033, 0.056, 0.010))
        handle_x = 0.425 - hinge_x  # +0.8885
        for hy in (-0.074, 0.074):
            dp.box("panel", (handle_x, hy, 0.024), (0.026, 0.021, 0.028))
        dp.rounded_box("panel", (handle_x, 0.0, 0.042), (0.022, 0.167, 0.019), 0.004, axis="y")
        dp.cylinder("chrome", (handle_x, -0.120, 0.016), 0.011, 0.008, axis="z", segments=12)

        dp.rounded_collar("rubber", (cx, 0, 0.002), (0.858, height - 0.069, 0.006), 0.008, 0.010, corner_segs=3)
        if b.detail == "detail":
            for hy in (-0.26, 0.26):
                _cabinet_hinge(dp, hy, 1, 0.044)
            dp.box("cavity", (handle_x, -0.12, 0.0203), (0.002, 0.012, 0.0006))
    if b.detail == "detail":
        for y in (0.375, 0.635, 1.185, 1.455):
            for i in range(28):
                b.cylinder("cavity", (-0.432 + i * 0.032, y + 0.0107, 0.235), 0.005, 0.0004, segments=10)
        for i in range(16):
            b.box("cavity", (0, 1.235 + i * 0.01, -0.2623), (0.208, 0.004, 0.001))

    # Digital glowing RH% / °C humidity controller header.
    b.rounded_box("bezel_dark", (0.285, 1.742, 0.289), (0.310, 0.060, 0.024), 0.005, axis="z")
    b.decal(
        "humidity-display",
        textures.tex_dry_cabinet_controller(),
        (0.265, 1.742, 0.3016),
        0.220,
        0.052,
        face="+z",
        metallic=0.05,
        roughness=0.25,
        emissive=0.45,
    )
    for x in (0.394, 0.418):
        b.box("steel", (x, 1.742, 0.302), (0.012, 0.012, 0.004))

    levels = (
        ("shelf_1", "Lower bay — Shelf 1 (Bottom)", 0.116, 245, ["door_lower"]),
        ("shelf_2", "Lower bay — Shelf 2", 0.386, 235, ["door_lower"]),
        ("shelf_3", "Lower bay — Shelf 3", 0.646, 230, ["door_lower"]),
        ("shelf_4", "Upper bay — Shelf 4", 0.917, 255, ["door_upper"]),
        ("shelf_5", "Upper bay — Shelf 5", 1.196, 245, ["door_upper"]),
        ("shelf_6", "Upper bay — Shelf 6 (Top)", 1.466, 255, ["door_upper"]),
    )
    b.storage_spec = {
        "schema_version": STORAGE_SPEC_SCHEMA_VERSION,
        "compartments": [
            {
                "id": cid,
                "label": label,
                "kind": "shelf",
                "width_mm": 880,
                "depth_mm": 500,
                "height_mm": clear_h,
                "attach_to_node": None,
                "surface_origin_m": [0.0, top_y, -0.008],
                "door_nodes": doors,
            }
            for cid, label, top_y, clear_h, doors in levels
        ],
        "actuators": [
            {
                "node": "door_lower",
                "kind": "hinge",
                "axis": "y",
                "open_angle_deg": -105.0,
                "covers_compartments": ["shelf_1", "shelf_2", "shelf_3"],
            },
            {
                "node": "door_upper",
                "kind": "hinge",
                "axis": "y",
                "open_angle_deg": -105.0,
                "covers_compartments": ["shelf_4", "shelf_5", "shelf_6"],
            },
        ],
    }
    return b
