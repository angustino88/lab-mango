"""Additional automotive, RF, power, EV/BMS and IT lab hardware models."""

import math

from .. import textures
from .builder import Builder
from .core_models import _flush_screw, _instrument_rear
from .desk_peripherals import _keyboard_keycaps
from .instrument_parts import _fan_grille, _iec_inlet
from .parts import _usb_receptacle, _vector_rj45
from .vector_interfaces import _vector_db9, _vector_sma_port

# --- Additional automotive, RF, power, EV/BMS & IT lab hardware models -------------------------------------


def can_bus_breakout_box() -> Builder:
    """240 × 62 × 165 mm 32-channel automotive ECU harness breakout box with 4mm color-coded banana jack matrix."""
    b = Builder()
    w, h, d = 0.240, 0.056, 0.165
    for x in (-1, 1):
        for z in (-1, 1):
            b.cylinder("rubber", (x * (w / 2 - 0.018), 0.003, z * (d / 2 - 0.018)), 0.009, 0.006, segments=14)
    body_h = h - 0.006
    body_cy = 0.006 + body_h / 2
    b.beveled_box("bezel_dark", (0, body_cy, 0), (w, body_h, d), bevel=0.004)
    # Brushed aluminum top deck with 32-channel silkscreen decal.
    b.beveled_box("aluminum_brushed", (0, h + 0.0015, 0), (w - 0.008, 0.003, d - 0.008), bevel=0.001)
    b.decal(
        "breakout_top",
        textures.tex_breakout_box_top(),
        (0, h + 0.0034, 0),
        w - 0.014,
        d - 0.014,
        face="+y",
        metallic=0.16,
        roughness=0.40,
    )
    # 4 rows × 8 columns of 4mm shrouded banana test jacks (Red PWR, Yellow CAN, Blue LIN/ETH, Black GND).
    row_mats = ("red_terminal", "yellow_terminal", "fakra_blue", "bezel_dark")
    for r, mat in enumerate(row_mats):
        jz = -0.038 + r * 0.029
        for c in range(8):
            jx = -0.088 + c * 0.0252
            b.cylinder(mat, (jx, h + 0.0065, jz), 0.0048, 0.006, segments=12)
            b.cylinder("cavity", (jx, h + 0.0098, jz), 0.0022, 0.001, segments=10)
            b.cylinder("gold", (jx, h + 0.0090, jz), 0.0010, 0.002, segments=8)
    # Front (+Z) status LEDs & rear (-Z) heavy automotive TE bulkhead + DB25 harness ports.
    for lx, lmat in ((-0.072, "led_green"), (-0.056, "led_amber"), (-0.040, "led_cyan"), (-0.024, "led_red")):
        b.box(lmat, (lx, body_cy, d / 2 + 0.0012), (0.005, 0.005, 0.002))
    b.beveled_box("chip_black", (-0.042, body_cy, -d / 2 - 0.008), (0.078, 0.026, 0.016), bevel=0.002)
    b.box("cavity", (-0.042, body_cy, -d / 2 - 0.0162), (0.068, 0.018, 0.002))
    b.rounded_box("chrome", (0.052, body_cy, -d / 2 - 0.005), (0.054, 0.015, 0.010), 0.002, axis="z")
    b.box("cavity", (0.052, body_cy, -d / 2 - 0.0102), (0.046, 0.009, 0.0018))
    return b


def programmable_ac_source() -> Builder:
    """442 × 178 × 460 mm 4U Chroma/Keysight-style programmable AC/DC power source with OLED & test outlet."""
    b = Builder()
    w, h, d = 0.442, 0.178, 0.460
    for x in (-1, 1):
        for z in (-1, 1):
            b.rounded_box(
                "rubber", (x * (w / 2 - 0.036), 0.006, z * (d / 2 - 0.046)), (0.032, 0.012, 0.036), 0.004, axis="y"
            )
    body_h = h - 0.012
    body_cy = 0.012 + body_h / 2
    b.beveled_box("panel", (0, body_cy, -0.004), (w, body_h, d - 0.008), bevel=0.004)
    # 4U rack ears & brushed aluminum pull handles.
    for side in (-1, 1):
        b.beveled_box(
            "aluminum_brushed",
            (side * (w / 2 + 0.010), body_cy, d / 2 - 0.008),
            (0.020, body_h - 0.006, 0.008),
            bevel=0.001,
        )
        b.rounded_box(
            "aluminum_brushed",
            (side * (w / 2 + 0.010), body_cy, d / 2 + 0.022),
            (0.010, body_h - 0.042, 0.010),
            0.003,
            axis="y",
        )
        for hy in (0.038, h - 0.028):
            b.box("aluminum_brushed", (side * (w / 2 + 0.010), hy, d / 2 + 0.010), (0.010, 0.012, 0.018))
    fz = d / 2 + 0.0012
    b.decal(
        "ac_source_front",
        textures.tex_ac_source_front(),
        (0, body_cy, fz),
        w - 0.012,
        body_h - 0.010,
        face="+z",
        metallic=0.10,
        roughness=0.38,
        emissive=0.42,
    )
    # Precision rotary dial + numeric keypad + front universal AC test outlet + L/N/PE shrouded posts.
    b.cylinder("rubber", (0.056, body_cy + 0.018, fz + 0.008), 0.018, 0.016, axis="z", segments=20)
    b.cylinder("aluminum_brushed", (0.056, body_cy + 0.018, fz + 0.0165), 0.0135, 0.003, axis="z", segments=20)
    for r in range(3):
        for c in range(3):
            b.box("socket", (0.036 + c * 0.018, 0.058 + r * 0.016, fz + 0.0025), (0.012, 0.010, 0.004))
    # Universal AC test outlet receptacle on upper right.
    b.beveled_box("bezel_dark", (0.148, body_cy + 0.016, fz + 0.005), (0.058, 0.054, 0.010), bevel=0.002)
    b.box("cavity", (0.148, body_cy + 0.016, fz + 0.0102), (0.040, 0.036, 0.002))
    # Shrouded L / N / PE high-current output binding posts + power breaker switch.
    for px, mat in ((0.118, "red_terminal"), (0.148, "fakra_blue"), (0.178, "green_terminal")):
        b.cylinder(mat, (px, 0.052, fz + 0.008), 0.0095, 0.014, axis="z", segments=14)
        b.cylinder("cavity", (px, 0.052, fz + 0.0155), 0.0042, 0.0016, axis="z", segments=10)
    b.box("led_green", (-0.184, 0.032, fz + 0.003), (0.018, 0.014, 0.005))
    # Rear heavy exhaust fan grilles.
    for fx in (-0.11, 0.0, 0.11):
        if b.detail == "detail":
            _fan_grille(b, fx, body_cy, -d / 2 + 0.0012, 0.052)
        else:
            b.cylinder("cavity", (fx, body_cy, -d / 2 - 0.001), 0.052, 0.004, axis="z", segments=20)
    if b.detail == "detail":
        for sx in (-1, 1):
            for sz in (-1, 1):
                _flush_screw(b, (sx * (w / 2 - 0.016), h, sz * d * 0.34), axis="y")
    return b


def vector_network_analyzer() -> Builder:
    """430 × 210 × 390 mm 2-port RF Vector Network Analyzer (VNA) with Smith Chart screen & precision 3.5mm ports."""
    b = Builder()
    w, h, d = 0.430, 0.210, 0.390
    for x in (-1, 1):
        for z in (-1, 1):
            b.rounded_box(
                "rubber", (x * (w / 2 - 0.036), 0.006, z * (d / 2 - 0.040)), (0.032, 0.012, 0.036), 0.004, axis="y"
            )
    body_h = h - 0.012
    body_cy = 0.012 + body_h / 2
    b.rounded_box("light_grey", (0, body_cy, -0.004), (w, body_h, d - 0.008), 0.012, axis="z", corner_segs=6)
    b.rounded_box("bezel_dark", (0, body_cy, d / 2 - 0.001), (w - 0.010, body_h - 0.014, 0.012), 0.009, axis="z")
    fz = d / 2 + 0.0055
    # Crisp Smith Chart + S11/S21 log-magnitude VNA screen.
    b.box("cavity", (-0.062, body_cy + 0.012, fz), (0.252, 0.148, 0.003))
    b.decal(
        "vna_screen",
        textures.tex_vna_screen(),
        (-0.062, body_cy + 0.012, fz + 0.002),
        0.244,
        0.140,
        face="+z",
        metallic=0.05,
        roughness=0.20,
        emissive=0.52,
    )
    # Precision Port 1 & Port 2 RF test ports (stainless bulkhead + gold 3.5mm/N-type connector) below screen.
    for px in (-0.120, -0.004):
        b.cylinder("aluminum_brushed", (px, 0.034, fz + 0.004), 0.0155, 0.006, axis="z", segments=18)
        b.cylinder("chrome", (px, 0.034, fz + 0.014), 0.0105, 0.016, axis="z", segments=18)
        b.cylinder("gold", (px, 0.034, fz + 0.023), 0.0065, 0.006, axis="z", segments=14)
        b.cylinder("cavity", (px, 0.034, fz + 0.0262), 0.0038, 0.0012, axis="z", segments=12)
        b.cylinder("gold", (px, 0.034, fz + 0.0258), 0.0012, 0.003, axis="z", segments=10)
    # Right control deck: softkeys, heavy rotary encoder, 3x4 keypad & front USB calibration port.
    for i in range(6):
        b.box("aluminum_brushed", (0.072, 0.062 + i * 0.020, fz + 0.002), (0.012, 0.009, 0.004))
    b.cylinder("bezel_dark", (0.120, 0.146, fz + 0.008), 0.024, 0.016, axis="z", segments=24)
    b.cylinder("aluminum_brushed", (0.120, 0.146, fz + 0.017), 0.020, 0.004, axis="z", segments=24)
    for r in range(4):
        for c in range(3):
            b.box("socket", (0.158 + c * 0.014, 0.104 + r * 0.017, fz + 0.002), (0.0095, 0.0095, 0.004))
    _usb_receptacle(b, 0.124, 0.036, fz + 0.001, 0.016, 0.007)
    b.box("led_green", (-0.184, 0.034, fz + 0.002), (0.016, 0.012, 0.004))
    # Sculpted brushed-aluminum front handles & side vents.
    for side in (-1, 1):
        b.rounded_box(
            "aluminum_brushed",
            (side * (w / 2 - 0.014), body_cy, d / 2 + 0.028),
            (0.012, body_h - 0.05, 0.012),
            0.004,
            axis="y",
        )
        for hy in (0.046, h - 0.036):
            b.box("aluminum_brushed", (side * (w / 2 - 0.014), hy, d / 2 + 0.016), (0.012, 0.014, 0.022))
        for i in range(6):
            b.box("cavity", (side * (w / 2 + 0.0005), 0.052 + i * 0.020, -0.02), (0.002, 0.007, 0.18))
    if b.detail == "detail":
        _instrument_rear(b, w, body_h, d, body_cy)
    return b


def hot_air_rework_station() -> Builder:
    """280 × 175 × 230 mm digital hot-air SMD rework station with wand cradle & ceramic IR PCB preheater."""
    b = Builder()
    # Left: Main 1000W brushless hot-air controller console.
    cx = -0.042
    w, h, d = 0.155, 0.128, 0.195
    for x in (-1, 1):
        for z in (-1, 1):
            b.cylinder("rubber", (cx + x * 0.058, 0.004, z * 0.074), 0.010, 0.008, segments=12)
    b.rounded_box(
        "weller_teal", (cx, 0.008 + (h - 0.008) / 2, -0.008), (w, h - 0.008, d), 0.010, axis="z", corner_segs=6
    )
    b.rotated_box("bezel_dark", (cx, 0.070, d / 2 - 0.004), (w - 0.010, h - 0.022, 0.012), rx=-0.16)
    b.decal(
        "hot_air_front",
        textures.tex_hot_air_front(),
        (cx, 0.072, d / 2 + 0.003),
        w - 0.016,
        h - 0.028,
        face="+z",
        rx=-0.16,
        metallic=0.06,
        roughness=0.36,
        emissive=0.45,
    )
    # Side stainless-steel magnetic wand cradle + angled hot-air gun wand with chrome nozzle.
    wx = cx - w / 2 - 0.022
    b.box("steel", (wx + 0.012, 0.088, 0.010), (0.024, 0.014, 0.048))
    b.cylinder("chrome", (wx, 0.088, 0.010), 0.018, 0.032, segments=16)
    b.rotated_cylinder("bezel_dark", (wx, 0.105, 0.018), 0.013, 0.115, rx=0.22, segments=16)
    b.rotated_cylinder("chrome", (wx, 0.162, 0.032), 0.008, 0.048, rx=0.22, segments=14)
    b.rotated_cylinder("steel", (wx, 0.184, 0.038), 0.0045, 0.016, rx=0.22, segments=12)
    # Right: Compact ceramic IR PCB preheater pad with protective stainless wire grille & warm IR glow.
    px = 0.088
    for x in (-1, 1):
        for z in (-1, 1):
            b.cylinder("rubber", (px + x * 0.044, 0.003, z * 0.056), 0.008, 0.006, segments=12)
    b.beveled_box("panel", (px, 0.030, 0.012), (0.112, 0.048, 0.142), bevel=0.005)
    b.beveled_box("red_safety", (px, 0.056, 0.012), (0.084, 0.005, 0.096), bevel=0.001)
    for i in range(6):
        b.box("chrome", (px, 0.060, -0.028 + i * 0.016), (0.086, 0.002, 0.002))
    b.box("led_amber", (px - 0.032, 0.032, 0.084), (0.010, 0.006, 0.002))
    b.cylinder("rubber", (px + 0.024, 0.032, 0.088), 0.011, 0.010, axis="z", segments=16)
    if b.detail == "detail":
        _instrument_rear(b, w, h - 0.008, d, 0.008 + (h - 0.008) / 2, cx=cx, cz=-0.008)
    return b


def battery_cell_simulator() -> Builder:
    """442 × 94 × 380 mm 2U 12-channel EV/BMS isolated battery cell simulator with Phoenix cell taps."""
    b = Builder()
    w, h, d = 0.442, 0.094, 0.380
    for x in (-1, 1):
        for z in (-1, 1):
            b.cylinder("rubber", (x * (w / 2 - 0.032), 0.003, z * (d / 2 - 0.036)), 0.014, 0.006, segments=12)
    body_h = h - 0.006
    body_cy = 0.006 + body_h / 2
    b.beveled_box("bezel_dark", (0, body_cy, 0), (w, body_h, d), bevel=0.003)
    for side in (-1, 1):
        b.beveled_box(
            "aluminum_brushed",
            (side * (w / 2 + 0.010), body_cy, d / 2 - 0.006),
            (0.020, body_h - 0.004, 0.008),
            bevel=0.001,
        )
        b.rounded_box(
            "aluminum_brushed",
            (side * (w / 2 + 0.010), body_cy, d / 2 + 0.020),
            (0.009, body_h - 0.024, 0.009),
            0.003,
            axis="y",
        )
        for hy in (0.022, h - 0.016):
            b.box("aluminum_brushed", (side * (w / 2 + 0.010), hy, d / 2 + 0.009), (0.009, 0.010, 0.016))
    fz = d / 2 + 0.0008
    b.decal(
        "bms_front",
        textures.tex_bms_simulator_front(),
        (0, body_cy, fz),
        w - 0.010,
        body_h - 0.006,
        face="+z",
        metallic=0.14,
        roughness=0.38,
        emissive=0.42,
    )
    # 6 twin-channel green Phoenix cell-tap blocks (C1/2..C11/12) across right side of front panel.
    for i in range(6):
        bx = -0.024 + i * 0.039
        b.beveled_box("phoenix_green", (bx, 0.034, fz + 0.005), (0.031, 0.024, 0.010), bevel=0.001)
        for p in range(4):
            b.cylinder("chrome", (bx - 0.0105 + p * 0.007, 0.034, fz + 0.0102), 0.0018, 0.0014, axis="z", segments=8)
        b.box("led_green", (bx, 0.050, fz + 0.002), (0.004, 0.003, 0.002))
    # Rear fans & LAN/CAN/IEC bay.
    for fx in (-0.12, 0.0, 0.12):
        b.cylinder("cavity", (fx, body_cy, -d / 2 - 0.001), 0.032, 0.004, axis="z", segments=16)
    return b


def esd_fume_extractor() -> Builder:
    """320 × 680 × 320 mm benchtop/under-bench ESD HEPA solder fume extractor with articulated arm & hood."""
    b = Builder()
    w, h, d = 0.320, 0.390, 0.320
    # 4 low ESD swivel casters resting on y = 0.
    for x in (-1, 1):
        for z in (-1, 1):
            cx, cz = x * 0.115, z * 0.115
            b.cylinder("rubber", (cx, 0.018, cz), 0.018, 0.016, axis="x", segments=14)
            b.box("steel", (cx, 0.036, cz), (0.024, 0.016, 0.024))
    # Main ESD filter tower housing.
    b.rounded_box("weller_teal", (0, 0.044 + (h - 0.044) / 2, 0), (w, h - 0.044, d), 0.016, axis="y", corner_segs=6)
    b.rounded_box("bezel_dark", (0, h + 0.008, 0), (w - 0.012, 0.016, d - 0.012), 0.014, axis="y", corner_segs=6)
    # Recessed side filter latches & rear exhaust louver grille.
    for side in (-1, 1):
        b.box("chrome", (side * (w / 2 + 0.003), 0.270, 0.0), (0.008, 0.050, 0.028))
    for i in range(6):
        b.box("cavity", (0, 0.105 + i * 0.024, -d / 2 - 0.001), (0.20, 0.010, 0.003))
    # Front digital filter-life & airflow control panel.
    b.beveled_box("bezel_dark", (0, 0.315, d / 2 + 0.004), (0.172, 0.088, 0.010), bevel=0.003)
    b.decal(
        "fume_ext_panel",
        textures.tex_fume_extractor_panel(),
        (0, 0.315, d / 2 + 0.0096),
        0.160,
        0.078,
        face="+z",
        metallic=0.06,
        roughness=0.30,
        emissive=0.40,
    )
    # Top intake flange + segmented articulated flexible ESD extraction arm arching forward with funnel hood.
    b.cylinder("bezel_dark", (0, h + 0.026, -0.020), 0.046, 0.024, segments=20)
    b.cylinder("chrome", (0, h + 0.042, -0.020), 0.036, 0.014, segments=18)
    # Vertical corrugated segment rising up, elbow joint, angled reach arm, and wide capture nozzle facing +Z.
    for k in range(5):
        b.cylinder("rubber", (0, h + 0.064 + k * 0.032, -0.020), 0.031, 0.024, segments=16)
    b.cylinder("panel", (0, h + 0.214, -0.012), 0.034, 0.044, axis="x", segments=16)
    for k in range(4):
        b.rotated_cylinder("rubber", (0, h + 0.236 + k * 0.012, 0.016 + k * 0.032), 0.029, 0.024, rx=1.22, segments=16)
    b.rotated_cylinder("bezel_dark", (0, h + 0.244, 0.148), 0.056, 0.044, rx=1.78, segments=20)
    b.rotated_cylinder("cavity", (0, h + 0.236, 0.168), 0.048, 0.008, rx=1.78, segments=18)
    return b


def rack_kvm_console() -> Builder:
    """1U rackmount LCD console drawer: 482.6 mm flange, 43.65 mm high closed, 17-inch screen folded flat.

    Size and mechanism typical of the class (1U 17-inch LCD consoles: 482.6 mm wide with ears, 43.65-44 mm high,
    about 560-610 mm deep; datasheets of single-rail 17-inch console drawers; the fold-flat lid of US 6,142,590):
    the drawer slides out of the fixed sleeve on ball-bearing slides (about 480 mm), then the 17-inch 4:3 LCD,
    hinged at the rear of the drawer and lying face down over the keyboard, lifts to about 105 degrees. The
    tenkeyless keyboard (19.05 mm key pitch) and the touchpad sit in the drawer. Freestanding model,
    centred on z; the flange is at the front.
    """
    b = Builder()
    w, h, d = 0.4826, 0.04365, 0.56
    body_w, sheet = 0.430, 0.0012
    front = d / 2
    detail = b.detail == "detail"
    # Fixed sleeve: floor, side walls and lid in powder-coated steel, rear panel, rack ears at the front.
    # The cover sits 0.4 mm below the ear tops so its fasteners stay inside a single U.
    lid_top = h - 0.0004
    b.box("powder_graphite", (0, sheet / 2, -0.005), (body_w, sheet, d - 0.01))
    b.box("powder_graphite", (0, lid_top - sheet / 2, -0.015), (body_w, sheet, d - 0.03))
    for sx in (-1, 1):
        b.beveled_box("powder_graphite", (sx * (body_w / 2 - sheet / 2), h / 2, -0.01), (sheet, h, d - 0.04), 0.0004)
        # Rack ear with two elongated mounting holes on the nominal 465 mm centres.
        b.beveled_box("powder_graphite", (sx * (w / 2 - 0.0263 / 2), h / 2, front - 0.016), (0.0263, h, 0.0025), 0.0005)
        b.box("powder_graphite", (sx * (body_w / 2 + 0.002), h / 2, front - 0.03), (0.004, h, 0.03))
        for y in (h / 2 - 0.015875, h / 2 + 0.015875):
            b.rounded_box("cavity", (sx * 0.2325, y, front - 0.0146), (0.0103, 0.0071, 0.0005), 0.0035)
        # Ball-bearing slide: outer member on the sleeve wall.
        b.box("rail", (sx * (body_w / 2 - 0.004), 0.022, -0.02), (0.0035, 0.012, d - 0.08))
    b.box("powder_graphite", (0, h / 2, -d / 2 + sheet / 2), (body_w, h, sheet))
    rear_z = -d / 2
    b.decal(
        "kvm_rear",
        textures.tex_rear_compliance_plate(
            "KVM-1U17", "17-inch LCD · 8-PORT KVM", "100-240V~ 50/60Hz 30W", "CAT 6 · USB · LAN"
        ),
        (0.062, h / 2, rear_z - 0.0003),
        0.108,
        0.034,
        face="-z",
    )
    _iec_inlet(b, 0.15, h / 2, rear_z, face=-1)
    # Eight remote console links, service USB and the dedicated management port.
    for i in range(9):
        x = -0.194 + i * 0.021
        b.box("usb_blue" if i == 8 else "chrome", (x, h / 2, rear_z - 0.001), (0.016, 0.014, 0.002))
        b.box("cavity", (x, h / 2, rear_z - 0.0022), (0.013, 0.010, 0.0005))
        if detail:
            b.box("led_green", (x - 0.005, h / 2 + 0.0058, rear_z - 0.0022), (0.002, 0.001, 0.0005))
            for pin in range(8):
                px = x + (pin - 3.5) * 0.001
                b.box("gold", (px, h / 2 - 0.0035, rear_z - 0.0025), (0.00045, 0.002, 0.0002))
    b.box("chrome", (-0.005, h / 2, rear_z - 0.001), (0.015, 0.007, 0.002))
    b.box("cavity", (-0.005, h / 2, rear_z - 0.0022), (0.013, 0.005, 0.0005))
    if detail:
        for sx in (-1, 1):
            for z in (-0.16, 0.0, 0.2):
                b.cylinder("chrome", (sx * 0.15, lid_top + 0.0002, z), 0.0024, 0.0004, "y", segments=10)
        for i in range(18):
            b.box("cavity", (-0.17 + i * 0.02, lid_top + 0.0001, -0.22), (0.004, 0.0002, 0.05))

    # The drawer: tray, front bezel with handle and latch, keyboard and touchpad; slides 480 mm.
    drawer = b.part("drawer")
    tray_d = d - 0.05
    tray_z = front - tray_d / 2
    drawer.box("powder_graphite", (0, 0.0035, tray_z), (body_w - 0.02, 0.002, tray_d))
    for sx in (-1, 1):
        drawer.box("powder_graphite", (sx * (body_w / 2 - 0.011), 0.016, tray_z), (0.002, 0.024, tray_d))
        drawer.box("aluminum_brushed", (sx * (body_w / 2 - 0.0075), 0.022, tray_z), (0.003, 0.009, tray_d - 0.02))
    drawer.beveled_box("plastic_matte_black", (0, h / 2, front - 0.006), (body_w - 0.004, h - 0.004, 0.012), 0.002)
    drawer.rounded_box("aluminum_brushed", (0, 0.009, front + 0.004), (0.18, 0.008, 0.008), 0.003, axis="x")
    for sx in (-1, 1):
        drawer.rounded_box("aluminum_brushed", (sx * 0.19, h / 2, front + 0.002), (0.012, 0.03, 0.004), 0.002)
        drawer.box("led_green" if sx < 0 else "led_amber", (sx * 0.16, 0.034, front + 0.0004), (0.003, 0.003, 0.001))
    # Low-profile keys clear the folded screen by 4 mm, including the printed legends.
    drawer.box("plastic_matte_black", (0, 0.006, 0), (0.36, 0.003, 0.14))
    _keyboard_keycaps(drawer, compact=True, deck_y=0.0075, height=0.005, row_step=0.0)
    drawer.rounded_box("plastic_matte_grey", (0, 0.006, 0.13), (0.09, 0.003, 0.06), 0.003, axis="y")
    for bx in (-0.023, 0.023):
        drawer.beveled_box("plastic_matte_black", (bx, 0.0065, 0.168), (0.044, 0.004, 0.012), 0.0008)
    if detail:
        # Drawer latch and the slide's inner member with its ball retainer.
        drawer.box("cavity", (0, 0.034, front + 0.0002), (0.04, 0.004, 0.0004))
        for sx in (-1, 1):
            for i in range(12):
                drawer.cylinder("chrome", (sx * (body_w / 2 - 0.0075), 0.022, -0.2 + i * 0.04), 0.0018, 0.003, "x", segments=8)
    # 17-inch 4:3 LCD lid on two friction hinges at the rear of the tray. Drawn standing, face +z; it rests folded
    # flat, face down over the keyboard, and lifts 105 degrees to lean 15 degrees back.
    hinge_y, hinge_z = 0.0175, -0.20
    for sx in (-1, 1):
        drawer.cylinder("satin_alloy", (sx * 0.16, hinge_y, hinge_z), 0.006, 0.03, "x", segments=14)
    lid = drawer.part("drawer_screen", (0, hinge_y, hinge_z), rotation_deg=(90.0, 0.0, 0.0))
    lid_w, lid_h, lid_t = 0.402, 0.33, 0.011
    lid.beveled_box("plastic_matte_black", (0, lid_h / 2 + 0.004, -lid_t / 2), (lid_w, lid_h, lid_t), 0.0025)
    lid.decal(
        "kvm_screen",
        textures.tex_kvm_screen(),
        (0, lid_h / 2 + 0.008, 0.0004),
        0.3456,
        0.2592,
        metallic=0.05,
        roughness=0.22,
        emissive=0.46,
    )
    if detail:
        lid.box("led_white", (0.17, 0.012, 0.0004), (0.004, 0.002, 0.0006))
        for x in (-0.12, 0.0, 0.12):
            lid.box("cavity", (x, 0.015, 0.0003), (0.012, 0.004, 0.0004))
    b.storage_spec = {
        "schema_version": 2,  # the screen lifts only once the drawer is out, and with it
        "compartments": [],
        "actuators": [
            {"node": "drawer", "kind": "slide", "axis": "z", "travel_m": 0.48},
            {
                "node": "drawer_screen",
                "kind": "hinge",
                "axis": "x",
                "open_angle_deg": -105.0,
                "covers_compartments": [],
                "requires": ["drawer"],
                "linked": True,
            },
        ],
    }
    return b


def industrial_edge_gateway() -> Builder:
    """210 × 68 × 165 mm fanless rugged anodized industrial edge PC with deep heatsink fins, 4x PoE & 5G antennas."""
    b = Builder()
    w, d = 0.210, 0.165
    # Side aluminum mounting brackets resting flush on y = 0.
    for side in (-1, 1):
        b.rounded_box("steel", (side * (w / 2 + 0.011), 0.002, 0), (0.022, 0.004, d - 0.020), 0.003, axis="y")
        for mz in (-0.052, 0.052):
            b.cylinder("cavity", (side * (w / 2 + 0.014), 0.0042, mz), 0.0035, 0.001, segments=12)
    # Main rugged chassis block + 13 deep extruded heatsink cooling fins along top.
    body_h = 0.052
    body_cy = 0.004 + body_h / 2
    b.beveled_box("bezel_dark", (0, body_cy, 0), (w, body_h, d), bevel=0.003)
    for i in range(13):
        fx = -0.090 + i * 0.015
        b.beveled_box("heatsink", (fx, body_h + 0.004 + 0.0075, 0), (0.0055, 0.015, d - 0.008), bevel=0.001)
    # Front plate (+Z) with crisp silkscreen + 4x PoE RJ45, dual stacked USB 3.2, DB9 CAN/COM & green DC terminal.
    fz = d / 2 + 0.0008
    b.decal(
        "edge_gw_front",
        textures.tex_edge_gateway_front(),
        (0, body_cy, fz),
        w - 0.010,
        body_h - 0.006,
        face="+z",
        metallic=0.20,
        roughness=0.44,
    )
    for i in range(4):
        _vector_rj45(b, -0.077 + i * 0.022, body_cy - 0.003, fz, face=1, compact=True)
    for uy in (body_cy + 0.004, body_cy - 0.008):
        _usb_receptacle(b, 0.014, uy, fz + 0.001, 0.014, 0.006)
    _vector_db9(b, 0.048, body_cy - 0.003, fz, face=1, compact=True)
    b.rounded_box("phoenix_green", (0.084, body_cy - 0.003, fz + 0.005), (0.020, 0.014, 0.010), 0.0015, axis="z")
    for sx in (0.079, 0.089):
        b.cylinder("chrome", (sx, body_cy + 0.0045, fz + 0.005), 0.0022, 0.0015, segments=10)
    # Rear (-Z) dual articulated 5G/Wi-Fi whip antennas on gold SMA jacks.
    for ax in (-0.068, 0.068):
        _vector_sma_port(b, ax, body_cy + 0.006, -d / 2, face=-1)
        b.cylinder("bezel_dark", (ax, body_cy + 0.068, -d / 2 - 0.014), 0.0048, 0.120, segments=12)
        b.cylinder("rubber", (ax, body_cy + 0.128, -d / 2 - 0.014), 0.0042, 0.012, segments=12)
    return b


def automotive_radar_lidar_sensor() -> Builder:
    """240 × 270 × 180 mm ADAS LiDAR & 77 GHz mmWave radar sensor DUT rig on anodized bench calibration mount."""
    z: float
    b = Builder()
    # Weighted anodized aluminum calibration baseplate standing on 4 rubber feet at y = 0.
    bw, bd = 0.240, 0.180
    for x in (-1, 1):
        for z in (-1, 1):
            b.cylinder("rubber", (x * (bw / 2 - 0.022), 0.004, z * (bd / 2 - 0.022)), 0.011, 0.008, segments=14)
    b.beveled_box("aluminum_brushed", (0, 0.016, 0), (bw, 0.016, bd), bevel=0.003)
    b.decal(
        "adas_rig_label",
        textures.tex_lidar_radar_label(),
        (0, 0.0245, 0.044),
        0.130,
        0.066,
        face="+y",
        metallic=0.14,
        roughness=0.40,
    )
    # Dual vertical extrusion posts + horizontal sensor bar with boresight tilt knobs.
    for px in (-0.078, 0.078):
        b.box("frame", (px, 0.095, -0.020), (0.022, 0.145, 0.022))
        b.cylinder("rubber", (px + (0.018 if px > 0 else -0.018), 0.152, -0.020), 0.013, 0.012, axis="x", segments=16)
    b.beveled_box("aluminum_brushed", (0, 0.152, -0.020), (0.195, 0.022, 0.026), bevel=0.002)
    # Left sensor: Cylindrical 128-channel automotive LiDAR dome with dark optical window & cyan laser emitter band.
    lx = -0.052
    b.cylinder("cast_aluminum", (lx, 0.172, -0.012), 0.044, 0.018, segments=28)
    b.cylinder("cavity", (lx, 0.208, -0.012), 0.042, 0.054, segments=28)
    b.cylinder("glass", (lx, 0.208, -0.012), 0.0432, 0.048, segments=28)
    b.cylinder("led_cyan", (lx, 0.208, -0.012), 0.0435, 0.004, segments=28)
    b.cylinder("cast_aluminum", (lx, 0.244, -0.012), 0.044, 0.018, segments=28)
    for i in range(6):
        ang = i * math.pi / 3
        b.box("heatsink", (lx + 0.024 * math.cos(ang), 0.255, -0.012 + 0.024 * math.sin(ang)), (0.022, 0.006, 0.005))
    # Right sensor: 77 GHz 4D mmWave automotive radar module (beveled dark radome + aluminum finned rear body).
    rx = 0.056
    b.beveled_box("cast_aluminum", (rx, 0.204, -0.024), (0.088, 0.068, 0.024), bevel=0.003)
    b.beveled_box("bezel_dark", (rx, 0.204, -0.006), (0.084, 0.064, 0.014), bevel=0.004)
    b.box("accent", (rx, 0.204, 0.0015), (0.064, 0.004, 0.002))  # radome boresight line
    # Automotive FAKRA & MATEnet pigtails mounted on baseplate front edge.
    for fx, fmat in ((-0.092, "fakra_blue"), (-0.072, "vector_red")):
        b.rounded_box(fmat, (fx, 0.032, 0.052), (0.014, 0.014, 0.018), 0.002, axis="z")
        b.cylinder("chrome", (fx, 0.032, 0.062), 0.0042, 0.004, axis="z", segments=12)
    if b.detail == "detail":
        # M5 tapped holes for additional alignment fixtures on the two sides of the base.
        for sx in (-1, 1):
            for i in range(6):
                z = (i - 2.5) * 0.025
                b.cylinder("steel", (sx * 0.101, 0.02409, z), 0.005, 0.00018)
                b.cylinder("cavity", (sx * 0.101, 0.02422, z), 0.0025, 0.00008)
    return b
