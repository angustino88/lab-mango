"""Embedded systems lab components."""

from .. import textures
from .builder import Builder, _hollow_carcass
from .core_models import _case_sides, _decoupling_caps, _flush_screw, _instrument_rear, _vent_bank
from .instrument_parts import _fan_grille

# --- Embedded systems lab components -----------------------------------------------------------------------


def dc_power_supply() -> Builder:
    """280 × 165 × 360 mm Keysight E36312A-style triple-output programmable benchtop DC power supply."""
    b = Builder()
    w, h, d = 0.28, 0.165, 0.36
    for x in (-1, 1):
        for z in (-1, 1):
            b.rounded_box(
                "rubber", (x * (w / 2 - 0.028), 0.006, z * (d / 2 - 0.036)), (0.028, 0.012, 0.034), 0.004, axis="y"
            )
    body_h = h - 0.012
    body_cy = 0.012 + body_h / 2
    b.rounded_box("light_grey", (0, body_cy, -0.004), (w, body_h, d - 0.008), 0.011, axis="z", corner_segs=6)
    b.rounded_collar(
        "panel", (0, body_cy, d / 2 - 0.004), (w + 0.006, body_h + 0.006, 0.022), 0.008, 0.013, axis="z", corner_segs=6
    )
    b.rounded_box("bezel_dark", (0, body_cy, d / 2 - 0.001), (w - 0.006, body_h - 0.006, 0.012), 0.008, axis="z")
    fz = d / 2 + 0.0055
    b.decal(
        "keysight_psu_front",
        textures.tex_keysight_psu_front(),
        (0, body_cy, fz),
        w - 0.010,
        body_h - 0.010,
        face="+z",
        metallic=0.08,
        roughness=0.40,
        emissive=0.40,
    )
    # Twin tactile Voltage & Current rotary encoders aligned with front decal rings.
    for kx in (0.044, 0.088):
        b.cylinder("rubber", (kx, body_cy + 0.024, fz + 0.008), 0.0135, 0.016, axis="z", segments=18)
        b.cylinder("aluminum_brushed", (kx, body_cy + 0.024, fz + 0.0165), 0.010, 0.003, axis="z", segments=18)
    # Lower-left mains switch & front USB port.
    b.box("led_green", (-0.114, 0.034, fz + 0.003), (0.014, 0.012, 0.005))
    b.box("chrome", (-0.090, 0.034, fz + 0.002), (0.011, 0.0055, 0.003))
    # 7 realistic 4mm binding posts (CH1 +/-, GND, CH2 +/-, CH3 +/-).
    post_specs = (
        (-0.062, "yellow_terminal"),
        (-0.038, "rubber"),
        (-0.010, "green_terminal"),
        (0.020, "red_terminal"),
        (0.044, "rubber"),
        (0.076, "accent"),
        (0.100, "rubber"),
    )
    for px, mat in post_specs:
        b.cylinder("aluminum_brushed", (px, 0.034, fz + 0.002), 0.008, 0.004, axis="z", segments=12)
        b.cylinder(mat, (px, 0.034, fz + 0.010), 0.007, 0.015, axis="z", segments=14)
        b.cylinder("gold", (px, 0.034, fz + 0.018), 0.0035, 0.0025, axis="z", segments=10)
    # Side cooling louver slots & top carry handle.
    for side in (-1, 1):
        for i in range(6):
            b.box("cavity", (side * (w / 2 + 0.0005), 0.046 + i * 0.015, -0.02), (0.002, 0.0055, 0.16))
    b.rounded_box("bezel_dark", (0, h + 0.012, 0.0), (0.145, 0.012, 0.022), 0.004, axis="x")
    for hx in (-0.066, 0.066):
        b.box("steel", (hx, h + 0.004, 0.0), (0.012, 0.014, 0.018))
    return b


def oscilloscope() -> Builder:
    """420 × 230 × 175 mm 4-channel mixed-signal oscilloscope (MSO) with live waveform TFT & BNC inputs."""
    b = Builder()
    w, h, d = 0.42, 0.23, 0.175
    for x in (-1, 1):
        for z in (-1, 1):
            b.rounded_box(
                "rubber", (x * (w / 2 - 0.036), 0.006, z * (d / 2 - 0.026)), (0.034, 0.012, 0.028), 0.004, axis="y"
            )
    # Rounded industrial benchtop housing + front rubber protective surround.
    b.rounded_box("light_grey", (0, h / 2 + 0.006, -0.004), (w, h - 0.012, d - 0.008), 0.014, axis="z")
    b.rounded_box("bezel_dark", (0, h / 2 + 0.006, d / 2 - 0.002), (w - 0.010, h - 0.022, 0.014), 0.010, axis="z")
    fz = d / 2 + 0.0055
    # Crisp 4-channel MSO display with embedded waveform & graticule PNG.
    b.box("cavity", (-0.064, 0.138, fz), (0.252, 0.148, 0.003))
    b.decal(
        "mso_screen",
        textures.tex_oscilloscope_screen(),
        (-0.064, 0.138, fz + 0.002),
        0.242,
        0.140,
        face="+z",
        metallic=0.05,
        roughness=0.22,
        emissive=0.52,
    )
    # Softkey row beneath screen.
    for i in range(6):
        b.box("aluminum_brushed", (-0.164 + i * 0.040, 0.055, fz + 0.002), (0.022, 0.007, 0.004))
    # Right control deck: multi-tiered rotary encoders (vertical / horizontal / trigger) & run/stop keys.
    b.box("led_green", (0.140, h - 0.026, fz + 0.002), (0.022, 0.011, 0.004))  # RUN/STOP
    b.box("led_amber", (0.172, h - 0.026, fz + 0.002), (0.022, 0.011, 0.004))  # SINGLE
    knob_positions = (
        (0.095, 0.172, 0.014, "aluminum_brushed"),
        (0.145, 0.172, 0.011, "aluminum_brushed"),
        (0.184, 0.172, 0.011, "aluminum_brushed"),
        (0.095, 0.126, 0.012, "yellow_terminal"),
        (0.142, 0.126, 0.012, "accent"),
        (0.184, 0.126, 0.012, "led_green"),
        (0.095, 0.082, 0.010, "aluminum_brushed"),
        (0.142, 0.082, 0.010, "aluminum_brushed"),
        (0.184, 0.082, 0.010, "aluminum_brushed"),
    )
    for kx, ky, kr, cap_mat in knob_positions:
        b.cylinder("rubber", (kx, ky, fz + 0.006), kr, 0.012, axis="z")
        b.cylinder(cap_mat, (kx, ky, fz + 0.013), kr * 0.72, 0.004, axis="z")
    # 4 detailed metallic BNC channel inputs with colored rings + 16-ch MSO digital pod port + USB host.
    bnc_colors = ("yellow_terminal", "accent", "red_terminal", "green_terminal")
    for idx, color in enumerate(bnc_colors):
        bx = -0.156 + idx * 0.056
        b.cylinder(color, (bx, 0.028, fz + 0.002), 0.0115, 0.004, axis="z")
        b.cylinder("chrome", (bx, 0.028, fz + 0.011), 0.0075, 0.016, axis="z")
        b.cylinder("cavity", (bx, 0.028, fz + 0.019), 0.0048, 0.002, axis="z")
        b.cylinder("gold", (bx, 0.028, fz + 0.018), 0.0014, 0.005, axis="z")
    b.box("chip_black", (0.118, 0.030, fz + 0.005), (0.056, 0.020, 0.010))  # 16-ch MSO logic pod header
    b.box("chrome", (0.172, 0.030, fz + 0.003), (0.016, 0.008, 0.004))  # front USB host
    # Side ventilation louvers + sculpted top carry handle.
    for side in (-1, 1):
        for i in range(6):
            b.box("cavity", (side * (w / 2 + 0.0005), 0.055 + i * 0.020, -0.01), (0.002, 0.007, 0.09))
    b.rounded_box("bezel_dark", (0, h + 0.013, 0.0), (0.185, 0.014, 0.026), 0.005, axis="x")
    for sx in (-0.084, 0.084):
        b.box("bezel_dark", (sx, h + 0.004, 0.0), (0.016, 0.016, 0.024))
    return b


def logic_analyzer_debugger() -> Builder:
    """160 × 28 × 124 mm Saleae Logic Pro 16 CNC-anodized 16-channel logic analyzer & protocol debugger."""
    b = Builder()
    w, h, d = 0.160, 0.028, 0.124
    # Flush silicone base pad standing on y = 0.
    b.rounded_box("rubber", (0, 0.002, 0), (w - 0.014, 0.004, d - 0.014), 0.009, axis="y", corner_segs=6)
    # Sleek CNC-machined anodized charcoal aluminum rounded body with machined chamfer rim.
    body_h = h - 0.004
    body_cy = 0.004 + body_h / 2
    b.rounded_box("bezel_dark", (0, body_cy, 0), (w, body_h, d), 0.012, axis="y", corner_segs=7)
    b.rounded_box("aluminum_brushed", (0, h - 0.001, 0), (w - 0.004, 0.002, d - 0.004), 0.011, axis="y", corner_segs=7)
    # High-DPI Saleae Logic Pro 16 top decal with channel callouts & status indicator.
    b.decal(
        "saleae_top",
        textures.tex_saleae_logic_top(),
        (0, h + 0.0005, 0),
        w - 0.012,
        d - 0.012,
        face="+y",
        metallic=0.22,
        roughness=0.42,
    )
    # Front (+Z): Dual 2×8 shrouded 0.1" pin headers (CH 0-7 & CH 8-15) with gold pin rows.
    fz = d / 2
    for bank_x in (-0.036, 0.036):
        b.beveled_box("chip_black", (bank_x, body_cy - 0.001, fz + 0.0045), (0.058, 0.015, 0.010), bevel=0.001)
        b.box("cavity", (bank_x, body_cy - 0.001, fz + 0.0092), (0.050, 0.010, 0.002))
        for p in range(8):
            px = bank_x - 0.021 + p * 0.006
            for dy in (-0.0024, 0.0024):
                b.box("gold", (px, body_cy - 0.001 + dy, fz + 0.0098), (0.0014, 0.0014, 0.005))
    # Rear (-Z): Recessed USB 3.0 Type-C / Micro-B host port.
    b.rounded_box("chrome", (0, body_cy, -d / 2 - 0.001), (0.014, 0.007, 0.005), 0.002, axis="z")
    b.box("cavity", (0, body_cy, -d / 2 - 0.0036), (0.010, 0.004, 0.0015))
    if b.detail == "detail":
        _case_sides(b, w, body_cy, 0, 0.078)
        for connector_x in (-0.036, 0.036):
            for sign in (-1, 1):
                _flush_screw(b, (connector_x + sign * 0.0272, body_cy + 0.0045, fz + 0.0096), radius=0.0015)
                b.beveled_box(
                    "chip_black",
                    (connector_x + sign * 0.025, body_cy - 0.001, fz + 0.0103),
                    (0.003, 0.006, 0.004),
                    0.0004,
                )
    return b


def embedded_dev_kit() -> Builder:
    """260 × 92 × 200 mm automotive/embedded SoC evaluation board (NXP S32G / AURIX TriBoard style)."""
    b = Builder()
    w, d = 0.26, 0.20
    # ESD matte carrier plate with rubber feet and brass hex standoffs.
    for x in (-1, 1):
        for z in (-1, 1):
            b.cylinder("rubber", (x * (w / 2 - 0.022), 0.004, z * (d / 2 - 0.022)), 0.011, 0.008, segments=12)
            b.cylinder("gold", (x * (w / 2 - 0.026), 0.021, z * (d / 2 - 0.026)), 0.0045, 0.014, segments=6)
    b.rounded_box("bezel_dark", (0, 0.011, 0), (w, 0.006, d), 0.008, axis="y")
    # Rounded multi-layer emerald PCB + silkscreen/trace top decal.
    pcb_y = 0.030
    b.rounded_box("pcb_green", (0, pcb_y, 0), (w - 0.02, 0.004, d - 0.02), 0.006, axis="y")
    b.decal(
        "eval_pcb",
        textures.tex_eval_board_pcb(),
        (0, pcb_y + 0.0024, 0),
        w - 0.024,
        d - 0.024,
        face="+y",
        metallic=0.14,
        roughness=0.42,
    )
    # Central automotive BGA SoC with black anodized 8-fin heatsink.
    b.box("chip_black", (-0.018, pcb_y + 0.006, -0.004), (0.056, 0.007, 0.056))
    b.beveled_box("bezel_dark", (-0.018, pcb_y + 0.013, -0.004), (0.050, 0.007, 0.050), bevel=0.001)
    for i in range(8):
        b.box("heatsink", (-0.040 + i * 0.0063, pcb_y + 0.027, -0.004), (0.0024, 0.022, 0.048))
    # Companion LPDDR4 RAM, QSPI Flash & PMIC power inductors.
    b.beveled_box("chip_black", (-0.082, pcb_y + 0.005, -0.030), (0.026, 0.005, 0.034), bevel=0.001)
    b.beveled_box("chip_black", (-0.082, pcb_y + 0.005, 0.024), (0.022, 0.005, 0.022), bevel=0.001)
    for ix in (-0.078, -0.058):
        b.beveled_box("panel", (ix, pcb_y + 0.007, 0.056), (0.012, 0.008, 0.012), bevel=0.001)  # SMD chokes
    # Tilted diagnostic OLED daughterboard with live AUTOSAR telemetry screen.
    b.rotated_box("pcb_blue", (0.072, pcb_y + 0.029, -0.012), (0.074, 0.052, 0.007), rx=-0.22)
    b.decal(
        "eval_oled",
        textures.tex_eval_board_oled(),
        (0.072, pcb_y + 0.030, -0.007),
        0.064,
        0.042,
        face="+z",
        rx=-0.22,
        metallic=0.05,
        roughness=0.22,
        emissive=0.58,
    )
    # Rear 40-pin GPIO expansion header + shrouded 20-pin ARM JTAG header.
    b.box("bezel_dark", (-0.026, pcb_y + 0.007, -0.072), (0.125, 0.010, 0.009))
    for i in range(16):
        b.box("gold", (-0.082 + i * 0.0075, pcb_y + 0.015, -0.072), (0.0018, 0.008, 0.0018))
    b.box("bezel_dark", (0.078, pcb_y + 0.008, -0.072), (0.042, 0.012, 0.012))
    b.box("cavity", (0.078, pcb_y + 0.013, -0.072), (0.034, 0.004, 0.008))
    # Front-edge real connectors: RJ45 Ethernet, USB-C, DB9 CAN-FD with hex standoffs, gold SMA RF, 12V DC barrel.
    b.beveled_box("aluminum_brushed", (-0.086, pcb_y + 0.011, d / 2 - 0.018), (0.021, 0.017, 0.022), bevel=0.001)
    b.box("cavity", (-0.086, pcb_y + 0.010, d / 2 - 0.0065), (0.015, 0.012, 0.002))
    b.rounded_box("chrome", (-0.048, pcb_y + 0.006, d / 2 - 0.014), (0.012, 0.006, 0.012), 0.002, axis="z")
    # DB9 CAN-FD connector.
    b.rounded_box("chrome", (0.002, pcb_y + 0.010, d / 2 - 0.012), (0.032, 0.013, 0.014), 0.002, axis="z")
    b.box("cavity", (0.002, pcb_y + 0.010, d / 2 - 0.0045), (0.022, 0.008, 0.002))
    for stx in (-0.019, 0.019):
        b.cylinder("steel", (0.002 + stx, pcb_y + 0.010, d / 2 - 0.007), 0.0028, 0.008, axis="z", segments=6)
    # Gold SMA RF connector + 12V DC barrel jack.
    b.cylinder("gold", (0.056, pcb_y + 0.009, d / 2 - 0.010), 0.0055, 0.016, axis="z", segments=12)
    b.box("bezel_dark", (0.092, pcb_y + 0.009, d / 2 - 0.016), (0.014, 0.013, 0.016))
    b.cylinder("cavity", (0.092, pcb_y + 0.009, d / 2 - 0.0075), 0.0042, 0.002, axis="z", segments=12)
    # Status LEDs & tactile reset button.
    b.box("led_green", (-0.104, pcb_y + 0.004, 0.052), (0.006, 0.003, 0.006))
    b.box("led_amber", (-0.092, pcb_y + 0.004, 0.052), (0.006, 0.003, 0.006))
    b.cylinder("red_terminal", (0.098, pcb_y + 0.006, 0.044), 0.005, 0.006, segments=12)
    if b.detail == "detail":
        _decoupling_caps(b, -0.018, 0.0324, 0.029, 23)
        for sx in (-1, 1):
            for sz in (-1, 1):
                _flush_screw(b, (sx * (w / 2 - 0.026), 0.0324, sz * (d / 2 - 0.026)), axis="y")
    return b


def network_switch() -> Builder:
    """482 × 44 × 320 mm 1U managed 24-port Gigabit Ethernet switch with 4×10G SFP+ uplinks.

    Typical of 24-port 1U access switches: 44 mm high, 442 mm body plus ears, 250-350 mm deep; SFP+ cages
    per SFF-8431/SFF-8432 (13.7 mm wide, 9.8 mm aperture).
    """
    b = Builder()
    w, h, d = 0.442, 0.044, 0.32
    b.beveled_box("steel", (0, h / 2, 0), (w, h, d), bevel=0.0025)
    # 19-inch rack mounting ears with screw slots.
    for side in (-1, 1):
        b.beveled_box(
            "aluminum_brushed", (side * (w / 2 + 0.010), h / 2, d / 2 - 0.005), (0.020, h - 0.004, 0.006), bevel=0.001
        )
        for hy in (0.011, 0.033):
            b.cylinder("cavity", (side * (w / 2 + 0.012), hy, d / 2 - 0.005), 0.0032, 0.007, axis="z", segments=10)
    # Front silkscreened Catalyst faceplate decal.
    fz = d / 2 + 0.0006
    b.decal(
        "switch_front",
        textures.tex_switch_front(),
        (0, h / 2, fz),
        w - 0.006,
        h - 0.004,
        face="+z",
        metallic=0.18,
        roughness=0.40,
        emissive=0.18,
    )
    # 24 RJ45 ports (2 banks × 6 stacked pairs) with chrome shield rim, gold pins & link LEDs.
    for bank in range(2):
        for col in range(6):
            px = -0.145 + bank * 0.116 + col * 0.0176
            for row in range(2):
                py = 0.014 + row * 0.016
                b.box("chrome", (px, py, fz + 0.0015), (0.0145, 0.013, 0.003))
                b.box("cavity", (px, py, fz + 0.0030), (0.0115, 0.010, 0.0015))
                b.box("gold", (px, py - 0.0025, fz + 0.0034), (0.008, 0.0018, 0.0015))
            b.box("led_green", (px - 0.004, 0.0365, fz + 0.0018), (0.0035, 0.0022, 0.0015))
            b.box("led_amber", (px + 0.004, 0.0365, fz + 0.0018), (0.0035, 0.0022, 0.0015))
    # 4× 10G SFP+ metallic optical uplink cages with cyan activity LEDs.
    for i in range(4):
        sx = 0.090 + i * 0.0235
        b.box("chrome", (sx, h / 2 - 0.001, fz + 0.0025), (0.0165, 0.0135, 0.005))
        b.box("cavity", (sx, h / 2 - 0.001, fz + 0.0048), (0.013, 0.0098, 0.0018))
        b.box("led_cyan", (sx, 0.036, fz + 0.0018), (0.005, 0.0025, 0.0015))
    # Blue RJ45 console port on far right & system LEDs on left.
    b.box("usb_blue", (0.195, h / 2 - 0.001, fz + 0.002), (0.0145, 0.013, 0.0035))
    b.box("cavity", (0.195, h / 2 - 0.001, fz + 0.0036), (0.011, 0.0095, 0.0015))
    b.box("led_green", (-0.174, 0.030, fz + 0.0018), (0.005, 0.0035, 0.0015))
    b.box("led_cyan", (-0.174, 0.018, fz + 0.0018), (0.005, 0.0035, 0.0015))
    # Side cooling perforation slots.
    for side in (-1, 1):
        for i in range(6):
            b.box("cavity", (side * (w / 2 + 0.0005), h / 2, -0.10 + i * 0.038), (0.002, 0.022, 0.016))
    if b.detail == "detail":
        # SFP+ cages: EMI spring fingers round the mouth, the latch tab inside and a dust plug in two of them.
        for i in range(4):
            sx = 0.090 + i * 0.0235
            cy = h / 2 - 0.001
            for k in range(5):
                fx = sx - 0.006 + k * 0.003
                for dy in (-1, 1):
                    b.box("steel", (fx, cy + dy * 0.0071, fz + 0.0049), (0.0018, 0.0012, 0.0012))
            if i >= 2:
                b.rounded_box("rubber", (sx, cy, fz + 0.0058), (0.0122, 0.0092, 0.0004), 0.001, axis="z")
            else:
                b.box("satin_alloy", (sx, cy - 0.0035, fz + 0.0058), (0.005, 0.0015, 0.0004))
        # Individual gold contacts above the retaining edge of each RJ45 socket.
        for bank in range(2):
            for col in range(6):
                px = -0.145 + bank * 0.116 + col * 0.0176
                for row in range(2):
                    py = 0.014 + row * 0.016
                    b.box("cavity", (px, py + 0.0055, fz + 0.00385), (0.006, 0.0018, 0.0002))
                    for pin in range(8):
                        x = px + (pin - 3.5) * 0.001
                        b.box("gold", (x, py - 0.001, fz + 0.004), (0.00045, 0.002, 0.0004))
        # Rear: C14 inlet, earthing stud, two fan grilles and the lid screws.
        rz = -d / 2
        b.rounded_box("bezel_dark", (0.17, h / 2, rz - 0.0001), (0.031, 0.024, 0.0002), 0.003, axis="z")
        for dx in (-0.007, 0.0, 0.007):
            b.box("gold", (0.17 + dx, h / 2 + (0.003 if dx == 0 else -0.002), rz - 0.0003), (0.0016, 0.006, 0.0002))
        b.cylinder("gold", (0.2, 0.01, rz - 0.0002), 0.003, 0.0004, "z", segments=10)
        b.decal(
            "switch_rear",
            textures.tex_rear_compliance_plate("SW-24G", "L2+ · 4 × SFP+", "100–240 V~ 50/60 Hz", "AC · EARTH"),
            (0.04, h / 2, rz - 0.0003),
            0.104,
            0.036,
            face="-z",
        )
        for fx in (-0.15, -0.09):
            b.cylinder("cavity", (fx, h / 2, rz - 0.0001), 0.016, 0.0002, "z", segments=24)
            for radius in (0.006, 0.011, 0.016):
                b.rounded_collar(
                    "steel", (fx, h / 2, rz - 0.0003), (2 * radius, 2 * radius, 0.0002), 0.001, radius, axis="z"
                )
        for x in (-0.2, 0.0, 0.2):
            for z in (-0.14, 0.14):
                b.cylinder("chrome", (x, h + 0.0001, z), 0.0022, 0.0003, segments=10)
    return b


def hil_test_rack() -> Builder:
    """800 × 2070 × 900 mm Hardware-in-the-Loop (HIL) simulator cabinet on casters.

    Typical of mobile HIL cabinets (800 mm wide 19-inch cabinets, 900 mm deep, about 2 m with casters; vendor
    HIL rack datasheets): stacked 3U real-time and load chassis, a fault-injection patch panel, a DUT shelf on
    full-extension slides and a rear service door.
    """
    b = Builder()
    w, h, d = 0.80, 1.95, 0.90
    # Heavy locking swivel casters standing on y = 0 & industrial extruded corner posts.
    for x in (-1, 1):
        for z in (-1, 1):
            b.cylinder("rubber", (x * (w / 2 - 0.08), 0.035, z * (d / 2 - 0.08)), 0.035, 0.032, axis="x")
            b.box("steel", (x * (w / 2 - 0.08), 0.06, z * (d / 2 - 0.08)), (0.042, 0.04, 0.042))
            b.beveled_box(
                "bezel_dark",
                (x * (w / 2 - 0.03), h / 2 + 0.04, z * (d / 2 - 0.03)),
                (0.056, h - 0.16, 0.056),
                bevel=0.006,
            )
    b.beveled_box("bezel_dark", (0, 0.11, 0), (w, 0.08, d), bevel=0.006)
    b.beveled_box("bezel_dark", (0, h - 0.04, 0), (w, 0.08, d), bevel=0.006)
    for side in (-1, 1):
        b.box("light_grey", (side * (w / 2 - 0.012), h / 2 + 0.04, 0), (0.022, h - 0.22, d - 0.12))
    # Rear service door on three hinges (left), opening outward 110 degrees onto the cabling bay.
    rear = b.part("door_rear", (-0.34, 1.01, -d / 2))
    rear.beveled_box("panel", (0.34, 0, 0.010), (0.680, 1.716, 0.020), 0.002)
    rear.rounded_box("bezel_dark", (0.63, 0.0, -0.004), (0.03, 0.22, 0.008), 0.01)
    if b.detail == "detail":
        for y in (-0.7, 0.0, 0.7):
            rear.cylinder("satin_alloy", (0.0, y, 0.0), 0.006, 0.08, "y", segments=16)
        rear.cylinder("chrome", (0.63, 0.07, -0.0081), 0.0055, 0.0004, "z", segments=16)
        rear.box("cavity", (0.63, 0.07, -0.0083), (0.0012, 0.006, 0.0002))
        for row in range(30):
            for col in range(12):
                rear.box("cavity", (0.05 + col * 0.05, -0.75 + row * 0.052, -0.0002), (0.03, 0.004, 0.0006))
    # Lower 4× 3U real-time SCALEXIO / programmable load & power bank chassis with brushed aluminum faceplates.
    for idx in range(4):
        uy = 0.24 + idx * 0.17
        b.beveled_box("bezel_dark", (0, uy, 0.04), (w - 0.12, 0.145, d - 0.14), bevel=0.004)
        b.box("aluminum_brushed", (0, uy + 0.062, d / 2 - 0.027), (w - 0.14, 0.008, 0.006))
        b.box("mesh_dark", (-0.06, uy - 0.005, d / 2 - 0.026), (w - 0.30, 0.095, 0.008))
        b.box("led_green", (w / 2 - 0.12, uy + 0.03, d / 2 - 0.024), (0.018, 0.008, 0.004))
        b.box("led_cyan", (w / 2 - 0.12, uy + 0.01, d / 2 - 0.024), (0.018, 0.006, 0.004))
        for hx in (-w / 2 + 0.09, w / 2 - 0.09):
            b.box("chrome", (hx, uy, d / 2 - 0.014), (0.012, 0.085, 0.010))
    # Pull-out keyboard/DUT shelf at y = 0.96 m (ESD mat top = 0.983 m, preserving exact surface fraction). It runs on
    # two full-extension slides and pulls out 0.35 m (typical of HIL cabinet DUT shelves, 350-400 mm travel).
    dut = b.part("tray_dut")
    dut.beveled_box("aluminum_brushed", (0, 0.96, 0.07), (0.662, 0.035, 0.72), bevel=0.003)
    dut.box("esd_mat", (0, 0.98, 0.14), (w - 0.16, 0.006, 0.38))
    for sx in (-1, 1):
        b.box("rail", (sx * 0.339, 0.96, 0.07), (0.006, 0.028, 0.72))
        dut.box("steel", (sx * 0.3325, 0.96, 0.07), (0.003, 0.02, 0.72))
    dut.rounded_box("aluminum_brushed", (0, 0.955, d / 2 - 0.014), (0.30, 0.012, 0.012), 0.004, axis="x")
    if b.detail == "detail":
        # ESD earthing press studs on the mat, a wrist-strap jack and the slides' ball retainers.
        for sx in (-1, 1):
            dut.cylinder("chrome", (sx * 0.30, 0.9845, 0.32), 0.005, 0.003, segments=14)
            for i in range(10):
                dut.cylinder("chrome", (sx * 0.335, 0.96, -0.2 + i * 0.05), 0.002, 0.002, "x", segments=8)
        dut.cylinder("bezel_dark", (0.31, 0.955, 0.432), 0.006, 0.004, "z", segments=14)
    # Mid Fault-Injection Unit (FIU) & ECU Breakout Patch Panel with crisp silkscreen + 24 gold/color banana jacks.
    b.box("light_grey", (0, 1.24, 0.05), (w - 0.12, 0.34, d - 0.16))
    b.decal(
        "hil_patch",
        textures.tex_hil_patch_panel(),
        (0, 1.24, d / 2 - 0.024),
        w - 0.16,
        0.30,
        face="+z",
        metallic=0.18,
        roughness=0.45,
    )
    row_mats = ("yellow_terminal", "accent", "red_terminal")
    for r, rmat in enumerate(row_mats):
        for c in range(8):
            bx = -0.24 + c * 0.068
            by = 1.13 + r * 0.078
            b.cylinder(rmat if c < 6 else "rubber", (bx, by, d / 2 - 0.016), 0.0085, 0.014, axis="z", segments=12)
            b.cylinder("gold", (bx, by, d / 2 - 0.008), 0.0036, 0.003, axis="z", segments=10)
    # Upper recessed HIL ControlDesk real-time telemetry display.
    b.beveled_box("bezel_dark", (0, 1.66, 0.04), (w - 0.12, 0.38, d - 0.16), bevel=0.005)
    b.decal(
        "hil_screen",
        textures.tex_hil_screen(),
        (0, 1.66, d / 2 - 0.034),
        0.58,
        0.31,
        face="+z",
        metallic=0.05,
        roughness=0.22,
        emissive=0.48,
    )
    # Front-right Emergency Stop mushroom button on OSHA yellow collar.
    b.beveled_box("fluke_yellow", (w / 2 - 0.036, 1.05, d / 2 + 0.010), (0.066, 0.066, 0.022), bevel=0.004)
    b.cylinder("red_terminal", (w / 2 - 0.036, 1.05, d / 2 + 0.026), 0.022, 0.016, axis="z", segments=16)
    b.cylinder("red_safety", (w / 2 - 0.036, 1.05, d / 2 + 0.035), 0.024, 0.008, axis="z", segments=16)
    # Top 3-tier industrial Andon signal beacon tower (top at y = 2.070 m).
    b.cylinder("aluminum_brushed", (w / 2 - 0.12, h + 0.03, 0.0), 0.018, 0.06, segments=16)
    b.cylinder("led_green", (w / 2 - 0.12, h + 0.072, 0.0), 0.024, 0.028, segments=16)
    b.cylinder("led_amber", (w / 2 - 0.12, h + 0.103, 0.0), 0.024, 0.034, segments=16)
    if b.detail == "detail":
        # Caster axles, brake pedals and swivel plates; an earthing stud and cable glands in the base.
        for x in (-1, 1):
            for z in (-1, 1):
                cx, cz = x * (w / 2 - 0.08), z * (d / 2 - 0.08)
                b.cylinder("chrome", (cx, 0.035, cz), 0.008, 0.04, axis="x", segments=14)
                b.box("rail", (cx, 0.081, cz), (0.06, 0.003, 0.06))
                b.box("red_safety", (cx, 0.03, cz + z * 0.03), (0.026, 0.006, 0.012))
        b.cylinder("gold", (-(w / 2 - 0.1), 0.13, -d / 2 + 0.0005), 0.006, 0.012, "z", segments=12)
        for gx in (-0.15, 0.0, 0.15):
            b.cylinder("rubber", (gx, h - 0.0005 + 0.0003, -0.25), 0.018, 0.001, segments=18)
            b.cylinder("cavity", (gx, h + 0.0006, -0.25), 0.008, 0.0004, segments=14)
        for side in (-1, 1):
            for row in range(16):
                b.box("cavity", (side * (w / 2 - 0.0005), 0.35 + row * 0.08, 0.0), (0.0006, 0.006, 0.45))
    b.storage_spec = {
        "schema_version": 2,
        "compartments": [
            {
                "id": "tray_dut",
                "label": "DUT shelf",
                "kind": "drawer",
                # Keep clear of the earthing studs and the underside of the patch panel at 1.070 m.
                "width_mm": 580,
                "depth_mm": 380,
                "height_mm": 85,
                "attach_to_node": "tray_dut",
                "surface_origin_m": [0.0, 0.983, 0.14],
                "door_nodes": [],
            },
        ],
        "actuators": [
            {"node": "tray_dut", "kind": "slide", "axis": "z", "travel_m": 0.35, "compartment_id": "tray_dut"},
            {
                "node": "door_rear",
                "kind": "hinge",
                "axis": "y",
                "open_angle_deg": 110.0,
                # The 70 mm cabling space behind the door holds harnesses, not equipment: it is no compartment.
                "covers_compartments": [],
            },
        ],
    }
    return b


def soldering_rework_station() -> Builder:
    """280 × 190 × 230 mm Weller WT2M-style ESD digital soldering & hot-air rework station."""
    b = Builder()
    # Rubber feet at y = 0 under main Weller console.
    for x in (-0.115, 0.035):
        for z in (-0.085, 0.085):
            b.cylinder("rubber", (x, 0.005, z), 0.011, 0.010, segments=12)
    # Authentic Weller teal-blue rounded desktop console with dark charcoal faceplate.
    b.rounded_box("weller_teal", (-0.04, 0.074, 0), (0.185, 0.128, 0.21), 0.014, axis="z", corner_segs=6)
    b.rounded_box("bezel_dark", (-0.04, 0.074, 0.104), (0.168, 0.112, 0.010), 0.010, axis="z", corner_segs=6)
    # Crisp glowing dual-channel temperature readout decal (350°C Iron / 380°C Hot Air).
    b.decal(
        "weller_front",
        textures.tex_soldering_front(),
        (-0.04, 0.074, 0.110),
        0.160,
        0.104,
        face="+z",
        metallic=0.06,
        roughness=0.38,
        emissive=0.45,
    )
    # Metallic 5-pin DIN iron & hot-air front umbilical connector collars.
    for cx in (-0.092, 0.016):
        b.cylinder("chrome", (cx, 0.032, 0.115), 0.0085, 0.012, axis="z", segments=14)
        b.cylinder("cavity", (cx, 0.032, 0.121), 0.0055, 0.002, axis="z", segments=12)
    # Heavy weighted safety rest stand on right with sponge recess, brass wool tip cleaner & round angled iron.
    b.beveled_box("bezel_dark", (0.100, 0.014, 0.005), (0.088, 0.028, 0.155), bevel=0.004)
    b.box("yellow_terminal", (0.100, 0.029, 0.048), (0.056, 0.006, 0.046))  # damp cleaning sponge
    b.cylinder("bezel_dark", (0.100, 0.032, -0.028), 0.026, 0.022, segments=16)
    b.cylinder("gold", (0.100, 0.042, -0.028), 0.020, 0.008, segments=16)  # brass wool cleaner dome
    # Angled cylindrical soldering iron holder + ergonomic Weller blue soldering pen & copper tip.
    b.rotated_cylinder("steel", (0.100, 0.072, -0.012), 0.014, 0.095, rx=-0.52, segments=16)
    b.rotated_cylinder("weller_teal", (0.100, 0.128, -0.044), 0.0105, 0.115, rx=-0.52, segments=16)
    b.rotated_cylinder("rubber", (0.100, 0.102, -0.029), 0.012, 0.042, rx=-0.52, segments=16)
    b.rotated_cylinder("chrome", (0.100, 0.068, -0.009), 0.0045, 0.055, rx=-0.52, segments=12)
    b.rotated_cylinder("copper", (0.100, 0.042, 0.006), 0.0026, 0.024, rx=-0.52, segments=10)
    # Side magnetic hot-air wand cradle & cylindrical hot-air gun with stainless nozzle on left.
    b.box("aluminum_brushed", (-0.138, 0.092, 0.0), (0.022, 0.022, 0.038))
    b.rotated_cylinder("bezel_dark", (-0.142, 0.128, 0.0), 0.0145, 0.125, rz=0.14, segments=16)
    b.rotated_cylinder("chrome", (-0.151, 0.055, 0.0), 0.0075, 0.058, rz=0.14, segments=14)
    if b.detail == "detail":
        _instrument_rear(b, 0.185, 0.128, 0.21, 0.074, cx=-0.04)
    return b


def thermal_chamber() -> Builder:
    """900 × 1750 × 1050 mm ESPEC / Weiss Technik environmental climatic test chamber."""
    b = Builder()
    w, h, d = 0.90, 1.75, 1.05
    # Heavy locking casters standing on y = 0.
    for x in (-1, 1):
        for z in (-1, 1):
            b.cylinder("rubber", (x * (w / 2 - 0.09), 0.04, z * (d / 2 - 0.10)), 0.04, 0.036, axis="x")
            b.box("steel", (x * (w / 2 - 0.09), 0.065, z * (d / 2 - 0.10)), (0.045, 0.04, 0.045))
    # Insulated beveled white powder-coated shell with subtle blue brand trim stripe.
    _hollow_carcass(b, "white_enclosure", w, h - 0.08, d, 0.08, wall=0.08, back=0.08, bottom=0.66, top=0.19)
    b.box("steel", (0, 0.745, -0.277), (0.74, 0.010, 0.336))
    b.box("steel", (0, 1.155, -0.361), (0.74, 0.810, 0.168))
    b.box("rubber", (0, 0.745, 0.124), (0.730, 0.010, 0.796))
    b.box("dark_blue", (0, h - 0.032, d / 2 + 0.002), (w - 0.04, 0.032, 0.008))
    # Lower slatted compressor intake louver panel.
    b.beveled_box("bezel_dark", (0, 0.36, d / 2 + 0.004), (w - 0.12, 0.44, 0.010), bevel=0.004)
    for i in range(9):
        b.box("aluminum_brushed", (0, 0.18 + i * 0.045, d / 2 + 0.010), (w - 0.16, 0.007, 0.005))
    # Front-offset hinge pin clears the insulated door slab at full swing.
    door = b.part("chamber_door", (-0.418, 1.15, d / 2 + 0.068))
    door.beveled_box("light_grey", (0.418, 0, -0.034), (0.82, 0.88, 0.068), bevel=0.010)
    door.rounded_box("bezel_dark", (0.368, 0.02, -0.002), (0.46, 0.50, 0.014), 0.014)
    door.box("cavity", (0.368, 0.02, 0.0055), (0.41, 0.45, 0.001))
    door.box("glass", (0.368, 0.02, 0.0075), (0.41, 0.45, 0.003))
    door.beveled_box("chrome", (0.748, 0, 0.013), (0.036, 0.24, 0.026), 0.004)
    door.rounded_collar("rubber", (0.418, 0, -0.0695), (0.785, 0.835, 0.003), 0.012, 0.022)
    for hy in (-0.300, 0.300):
        b.box("steel", (-0.432, 1.15 + hy, d / 2 + 0.034), (0.027, 0.11, 0.068))
        door.cylinder("aluminum_brushed", (0, hy, 0), 0.013, 0.108)
        if b.detail == "detail":
            for sign in (-1, 1):
                b.cylinder("chrome", (-0.418, 1.15 + hy + sign * 0.064, d / 2 + 0.068), 0.011, 0.020)
                _flush_screw(door, (0.032, hy + sign * 0.026, 0), radius=0.004)
    b.box("led_white", (0, 1.546, 0.124), (0.42, 0.028, 0.050))
    if b.detail == "detail":
        for y in (0.86, 1.18, 1.46):
            _vent_bank(b, (0, y, -0.277), 0.56, 0.072, 26, sign=1)
    b.storage_spec = {
        "schema_version": 2,
        "compartments": [
            {
                "id": "chamber",
                "label": "Test chamber",
                "kind": "locker",
                "width_mm": 730,
                "depth_mm": 796,
                "height_mm": 780,
                "surface_origin_m": [0.0, 0.75, 0.124],
                "attach_to_node": None,
                "door_nodes": ["chamber_door"],
            }
        ],
        "actuators": [
            {
                "node": "chamber_door",
                "kind": "hinge",
                "axis": "y",
                "open_angle_deg": -105,
                "covers_compartments": ["chamber"],
            }
        ],
    }
    # Top-right PID touchscreen controller decal (-40°C / 65% RH + ramp curve) & E-Stop.
    b.beveled_box("bezel_dark", (0.24, 1.655, d / 2 + 0.010), (0.30, 0.145, 0.020), bevel=0.004)
    b.decal(
        "thermal_pid",
        textures.tex_thermal_controller(),
        (0.22, 1.655, d / 2 + 0.021),
        0.23,
        0.128,
        face="+z",
        metallic=0.05,
        roughness=0.22,
        emissive=0.50,
    )
    b.cylinder("red_terminal", (0.365, 1.655, d / 2 + 0.024), 0.015, 0.012, axis="z", segments=14)
    # Side 100mm silicone cable feedthrough port.
    b.cylinder("rubber", (w / 2 + 0.008, 1.16, 0.05), 0.056, 0.022, axis="x", segments=18)
    b.cylinder("chrome", (w / 2 + 0.016, 1.16, 0.05), 0.044, 0.008, axis="x", segments=18)
    return b


def rack_ups_pdu() -> Builder:
    """482 × 132 × 520 mm 3 kVA 3U rack/bench Uninterruptible Power Supply.

    Sizes follow typical 3 kVA line-interactive rack UPS datasheets: 3U (132 mm), 432-482 mm wide with ears,
    about 520 mm deep, C20 inlet, C13/C19 outputs and a network management card slot at the rear.
    """
    dx: float
    b = Builder()
    w, h, d = 0.442, 0.132, 0.52
    b.beveled_box("bezel_dark", (0, h / 2, 0), (w, h, d), bevel=0.003)
    for side in (-1, 1):
        b.beveled_box(
            "aluminum_brushed", (side * (w / 2 + 0.010), h / 2, d / 2 - 0.005), (0.020, h - 0.006, 0.008), bevel=0.001
        )
    # Sculpted curved-look front matte bezel with left intake louver bank.
    b.rounded_box("panel", (0, h / 2, d / 2 + 0.004), (w - 0.008, h - 0.008, 0.010), 0.005, axis="z")
    fz = d / 2 + 0.0095
    for i in range(6):
        b.box("cavity", (-0.125, 0.024 + i * 0.0168, fz), (0.165, 0.008, 0.003))
    # Signature backlit blue APC Smart-UPS status LCD screen.
    b.beveled_box("bezel_dark", (0.042, 0.074, fz), (0.128, 0.076, 0.004), bevel=0.002)
    b.decal(
        "ups_lcd",
        textures.tex_ups_lcd(),
        (0.042, 0.074, fz + 0.0025),
        0.118,
        0.068,
        face="+z",
        metallic=0.05,
        roughness=0.25,
        emissive=0.58,
    )
    # Status LED indicators & tactile menu navigation pad on right.
    for i, mat in enumerate(("led_green", "led_green", "led_amber", "led_red")):
        b.box(mat, (0.126 + i * 0.016, 0.104, fz + 0.001), (0.009, 0.006, 0.002))
    b.cylinder("aluminum_brushed", (0.150, 0.056, fz + 0.003), 0.016, 0.007, axis="z", segments=16)
    b.cylinder("bezel_dark", (0.150, 0.056, fz + 0.007), 0.010, 0.002, axis="z", segments=14)
    b.box("led_green", (0.194, 0.056, fz + 0.002), (0.016, 0.016, 0.004))  # power key
    # Four C13 outputs and two higher-current C19 outlets with horizontal slots.
    for i in range(6):
        x = -0.155 + i * 0.052
        large = i >= 4
        width, height = (0.037, 0.029) if large else (0.031, 0.024)
        b.rounded_box("socket", (x, 0.072, -d / 2 - 0.003), (width, height, 0.006), 0.002, corner_segs=3)
        slot = (0.008, 0.0024, 0.0006) if large else (0.0024, 0.008, 0.0006)
        for dx in (-1, 0, 1):
            px = x + dx * (0.009 if large else 0.007)
            b.box("cavity", (px, 0.075 if dx else 0.068, -d / 2 - 0.0063), slot)
    if b.detail == "detail":
        rz = -d / 2 - 0.0004
        # Rear: C20 inlet with its retainer, input breaker, management-card slot, EPO terminal and two fans.
        b.rounded_box("bezel_dark", (0.17, 0.11, rz), (0.034, 0.024, 0.0008), 0.003, axis="z")
        for dx in (-0.007, 0.0, 0.007):
            b.box("cavity", (0.17 + dx, 0.11, rz - 0.0005), (0.0024, 0.009, 0.0002))
        b.box("bezel_dark", (0.12, 0.11, rz), (0.016, 0.022, 0.0008))
        b.box("socket", (0.12, 0.113, rz - 0.0005), (0.008, 0.01, 0.0002))
        b.box("frame", (-0.06, 0.112, rz), (0.09, 0.03, 0.0008))
        b.box("cavity", (-0.075, 0.112, rz - 0.0005), (0.016, 0.013, 0.0002))
        b.box("led_green", (-0.04, 0.12, rz - 0.0005), (0.003, 0.003, 0.0002))
        b.box("led_amber", (-0.034, 0.12, rz - 0.0005), (0.003, 0.003, 0.0002))
        b.box("socket", (-0.15, 0.112, rz), (0.03, 0.012, 0.0008))
        for fx in (-0.17, 0.17):
            _fan_grille(b, fx, 0.03, -d / 2, 0.026, compact=True)
        for x in (-0.2, 0.2):
            for y in (0.012, 0.12):
                b.cylinder("chrome", (x, y, rz - 0.0003), 0.0025, 0.0003, "z", segments=10)
        # Front: bezel screws, ear screws and the battery-door seam.
        for side in (-1, 1):
            for y in (0.03, 0.102):
                b.cylinder("chrome", (side * (w / 2 + 0.010), y, d / 2 - 0.0008), 0.004, 0.0004, "z", segments=12)
        b.box("cavity", (-0.03, h / 2, d / 2 + 0.0092), (0.001, h - 0.02, 0.0004))
        # Lid screws and side vents.
        for x in (-0.18, 0.0, 0.18):
            for z in (-0.22, 0.22):
                b.cylinder("chrome", (x, h + 0.0001, z), 0.0024, 0.0003, segments=10)
        for side in (-1, 1):
            for i in range(10):
                b.box("cavity", (side * (w / 2 + 0.0001), h / 2, -0.2 + i * 0.02), (0.0003, 0.07, 0.008))
    return b


def rf_signal_analyzer() -> Builder:
    """430 × 210 × 410 mm Rohde & Schwarz FSVA / Keysight EXA RF spectrum & vector signal analyzer."""
    b = Builder()
    w, h, d = 0.43, 0.21, 0.41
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
    # High-DPI RF spectrum trace display (2.442 GHz carrier + marker M1 + max-hold).
    b.box("cavity", (-0.068, body_cy + 0.008, fz), (0.244, 0.152, 0.003))
    b.decal(
        "rf_spectrum",
        textures.tex_rf_spectrum_screen(),
        (-0.068, body_cy + 0.008, fz + 0.002),
        0.236,
        0.144,
        face="+z",
        metallic=0.05,
        roughness=0.22,
        emissive=0.52,
    )
    # Vertical softkeys next to screen.
    for i in range(6):
        b.box("aluminum_brushed", (0.064, 0.058 + i * 0.021, fz + 0.002), (0.012, 0.009, 0.004))
    # Heavy knurled brushed-aluminum frequency tuning wheel & 3x4 keypad.
    b.cylinder("bezel_dark", (0.112, 0.142, fz + 0.008), 0.025, 0.016, axis="z", segments=24)
    b.cylinder("aluminum_brushed", (0.112, 0.142, fz + 0.017), 0.021, 0.004, axis="z", segments=24)
    for r in range(4):
        for c in range(3):
            b.box("socket", (0.154 + c * 0.015, 0.104 + r * 0.017, fz + 0.002), (0.010, 0.010, 0.004))
    # Precision gold 50-Ohm N-Type & SMA RF input ports on lower right + front USB.
    for rx, rad in ((0.098, 0.0115), (0.152, 0.0075)):
        b.cylinder("chrome", (rx, 0.048, fz + 0.004), rad * 1.25, 0.006, axis="z", segments=16)
        b.cylinder("gold", (rx, 0.048, fz + 0.015), rad, 0.018, axis="z", segments=16)
        b.cylinder("cavity", (rx, 0.048, fz + 0.024), rad * 0.55, 0.002, axis="z", segments=12)
        b.cylinder("gold", (rx, 0.048, fz + 0.023), 0.0018, 0.005, axis="z", segments=10)
    b.box("led_green", (-0.184, 0.032, fz + 0.002), (0.016, 0.012, 0.004))
    # Sculpted metallic front instrument handles.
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
    # Side ventilation louvers.
    for side in (-1, 1):
        for i in range(6):
            b.box("cavity", (side * (w / 2 + 0.0005), 0.052 + i * 0.020, -0.02), (0.002, 0.007, 0.18))
    if b.detail == "detail":
        _instrument_rear(b, w, body_h, d, body_cy)
    return b
