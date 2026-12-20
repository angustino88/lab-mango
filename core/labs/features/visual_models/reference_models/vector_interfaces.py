"""Studio-grade network interface family helpers and models."""

import math

from .. import textures
from .builder import Builder
from .parts import _usb_receptacle, _vector_rj45

# --- Studio-grade Vector network interface family helpers & models -----------------------------------------


def _vector_housing(
    w: float,
    h: float,
    d: float,
    *,
    collar_inset: float = 0.0085,
    collar_thick: float = 0.0095,
    corner_r: float = 0.0085,
) -> tuple[Builder, float, float]:
    """Matte-black rounded extruded aluminum Vector shell with hollow crimson silicone collars resting on y = 0."""
    b = Builder()
    collar_w, collar_h = w + 0.006, h + 0.004
    cy = collar_h / 2
    b.rounded_box("bezel_dark", (0, cy, 0), (w, h - 0.002, d), corner_r, axis="z", corner_segs=7)
    for sz in (-1, 1):
        bz = sz * (d / 2 - collar_inset)
        b.rounded_collar(
            "vector_red",
            (0, cy, bz),
            (collar_w, collar_h, collar_thick),
            0.0042,
            corner_r + 0.0015,
            axis="z",
            corner_segs=7,
        )
    top_y = cy + (h - 0.002) / 2 + 0.0005
    return b, cy, top_y


def _vector_db9(b: Builder, x: float, y: float, z: float, *, face: int = 1, compact: bool = False) -> None:
    """High-detail DB9 male connector matching VN1630A/VN5620 (flange, chrome shell, 9 gold pins, hex standoffs)."""
    s = 0.84 if compact else 1.0
    b.rounded_box("aluminum_brushed", (x, y, z + face * 0.0025), (0.030 * s, 0.0125 * s, 0.004), 0.0022 * s, axis="z")
    b.rounded_box("chrome", (x, y, z + face * 0.0062), (0.022 * s, 0.0095 * s, 0.0056), 0.0020 * s, axis="z")
    b.rounded_box("cavity", (x, y, z + face * 0.0088), (0.018 * s, 0.0068 * s, 0.0015), 0.0014 * s, axis="z")
    for p in range(5):
        b.cylinder(
            "gold",
            (x + (-0.0068 + p * 0.0034) * s, y + 0.0015 * s, z + face * 0.0094),
            0.00055 * s,
            0.0030,
            axis="z",
            segments=8,
        )
    for p in range(4):
        b.cylinder(
            "gold",
            (x + (-0.0051 + p * 0.0034) * s, y - 0.0015 * s, z + face * 0.0094),
            0.00055 * s,
            0.0030,
            axis="z",
            segments=8,
        )
    for stx in (-0.0170 * s, 0.0170 * s):
        b.cylinder("chrome", (x + stx, y, z + face * 0.0052), 0.0030 * s, 0.0085, axis="z", segments=6)
        b.cylinder("cavity", (x + stx, y, z + face * 0.0095), 0.0013 * s, 0.0014, axis="z", segments=8)


def _vector_binder_port(b: Builder, x: float, y: float, z: float, *, face: int = 1) -> None:
    """Knurled circular push-pull Binder/LEMO Sync or 12V Power connector matching VN1630A/VN5620."""
    b.cylinder("aluminum_brushed", (x, y, z + face * 0.0045), 0.0062, 0.0085, axis="z", segments=16)
    b.cylinder("chrome", (x, y, z + face * 0.0098), 0.0048, 0.0065, axis="z", segments=16)
    b.cylinder("cavity", (x, y, z + face * 0.0130), 0.0034, 0.0015, axis="z", segments=14)
    for ang in (0.0, 2.094, 4.189):
        b.cylinder(
            "gold",
            (x + 0.0015 * math.cos(ang), y + 0.0015 * math.sin(ang), z + face * 0.0128),
            0.00050,
            0.0026,
            axis="z",
            segments=8,
        )


def _vector_sma_port(b: Builder, x: float, y: float, z: float, *, face: int = 1) -> None:
    """Gold-plated RF SMA coaxial antenna jack with hex nut, threaded barrel and center contact."""
    b.cylinder("chrome", (x, y, z + face * 0.0026), 0.0056, 0.0048, axis="z", segments=6)
    b.cylinder("gold", (x, y, z + face * 0.0085), 0.0040, 0.0105, axis="z", segments=16)
    b.cylinder("cavity", (x, y, z + face * 0.0136), 0.0026, 0.0014, axis="z", segments=12)
    b.cylinder("gold", (x, y, z + face * 0.0132), 0.0009, 0.0030, axis="z", segments=10)


def _vector_usb_b(b: Builder, x: float, y: float, z: float, *, face: int = -1) -> None:
    """Metallic USB Type-B host receptacle with dark insert and tongue."""
    b.rounded_box("chrome", (x, y, z + face * 0.0032), (0.0135, 0.0115, 0.0062), 0.0014, axis="z")
    b.box("cavity", (x, y, z + face * 0.0060), (0.0092, 0.0078, 0.0018))
    b.box("white_enclosure", (x, y, z + face * 0.0056), (0.0052, 0.0034, 0.0014))


def _vector_usb_c(b: Builder, x: float, y: float, z: float, *, face: int = -1) -> None:
    """Compact metallic USB-C host receptacle."""
    b.rounded_box("chrome", (x, y, z + face * 0.0030), (0.013, 0.0065, 0.006), 0.0024, axis="z")
    b.rounded_box("cavity", (x, y, z + face * 0.0058), (0.0095, 0.0038, 0.0014), 0.0014, axis="z")


def vector_vn1640a() -> Builder:
    """120 × 46 × 116 mm Vector VN1640A 4-channel CAN FD/LIN interface matching VN1630A studio detail."""
    w, h, d = 0.120, 0.046, 0.116
    b, cy, top_y = _vector_housing(w, h, d, collar_inset=0.008)
    b.decal(
        "vn1640a_top",
        textures.tex_vn1640a_top(),
        (0, top_y, 0),
        w - 0.018,
        d - 0.025,
        face="+y",
        metallic=0.04,
        roughness=0.42,
    )
    # Front plate (+Z): 4 separate single-channel DB9 connectors (CH1..CH4) + recessed corner screw plugs.
    fz = d / 2 + 0.0006
    b.decal(
        "vn1640a_front",
        textures.tex_vn1640a_front(),
        (0, cy, fz),
        w - 0.016,
        h - 0.010,
        face="+z",
        metallic=0.25,
        roughness=0.48,
    )
    for sx in (-w / 2 + 0.007, w / 2 - 0.007):
        b.cylinder("rubber", (sx, cy, fz + 0.001), 0.0036, 0.002, axis="z", segments=12)
    for db_x in (-0.021, 0.021):
        for db_y in (cy + 0.0075, cy - 0.0075):
            _vector_db9(b, db_x, db_y, fz, face=1, compact=True)
    # Rear plate (-Z): USB-B host receptacle & circular push-pull Sync port aligned with rear labels.
    rz = -d / 2 - 0.0006
    b.decal(
        "vn1640a_rear",
        textures.tex_vn1640a_rear(),
        (0, cy, rz),
        w - 0.016,
        h - 0.010,
        face="-z",
        metallic=0.25,
        roughness=0.48,
    )
    _vector_usb_b(b, 0.020, cy - 0.003, rz, face=-1)
    _vector_binder_port(b, -0.020, cy - 0.003, rz, face=-1)
    return b


def vector_vn5610a() -> Builder:
    """124 × 43 × 114 mm Vector VN5610A Ethernet/CAN interface (2x RJ45 + 100BASE-T1 DB9 + rear CAN/USB/Sync)."""
    w, h, d = 0.124, 0.043, 0.114
    b, cy, top_y = _vector_housing(w, h, d, collar_inset=0.008)
    b.decal(
        "vn5610a_top",
        textures.tex_vn5610a_top(),
        (0, top_y, 0),
        w - 0.018,
        d - 0.025,
        face="+y",
        metallic=0.04,
        roughness=0.42,
    )
    # Front plate (+Z, Ethernet side): ETH 1 RJ45, center 100BASE-T1 DB9, ETH 2 RJ45 + corner plugs.
    fz = d / 2 + 0.0006
    b.decal(
        "vn5610a_front",
        textures.tex_vn5610a_front(),
        (0, cy, fz),
        w - 0.016,
        h - 0.010,
        face="+z",
        metallic=0.25,
        roughness=0.48,
    )
    for sx in (-w / 2 + 0.007, w / 2 - 0.007):
        b.cylinder("rubber", (sx, cy - 0.003, fz + 0.001), 0.0035, 0.002, axis="z", segments=12)
    _vector_rj45(b, -0.0325, cy - 0.0035, fz, face=1)
    _vector_db9(b, 0.0, cy - 0.0035, fz, face=1, compact=True)
    _vector_rj45(b, 0.0325, cy - 0.0035, fz, face=1)
    # Rear plate (-Z, USB/CAN side): USB-B (+x), CAN 1/2 DB9 (0), Binder Sync/Pwr (-x) aligned with -z decal.
    rz = -d / 2 - 0.0006
    b.decal(
        "vn5610a_rear",
        textures.tex_vn5610a_rear(),
        (0, cy, rz),
        w - 0.016,
        h - 0.010,
        face="-z",
        metallic=0.25,
        roughness=0.48,
    )
    _vector_usb_b(b, 0.032, cy - 0.0035, rz, face=-1)
    _vector_db9(b, 0.0, cy - 0.0035, rz, face=-1, compact=True)
    _vector_binder_port(b, -0.032, cy - 0.0035, rz, face=-1)
    return b


def vector_vn7640() -> Builder:
    """130 × 46 × 126 mm Vector VN7640 FlexRay/CAN FD/LIN multi-bus interface with DAIO & Ethernet host."""
    w, h, d = 0.130, 0.046, 0.126
    b, cy, top_y = _vector_housing(w, h, d, collar_inset=0.0085)
    b.decal(
        "vn7640_top",
        textures.tex_vn7640_top(),
        (0, top_y, 0),
        w - 0.018,
        d - 0.026,
        face="+y",
        metallic=0.04,
        roughness=0.42,
    )
    # Front plate (+Z, Bus side): 4 Piggyback DB9 connectors (CH1/FR, CH2, CH3, CH4) + corner screws.
    fz = d / 2 + 0.0006
    b.decal(
        "vn7640_front",
        textures.tex_vn7640_front(),
        (0, cy, fz),
        w - 0.016,
        h - 0.010,
        face="+z",
        metallic=0.25,
        roughness=0.48,
    )
    for sx in (-w / 2 + 0.007, w / 2 - 0.007):
        b.cylinder("rubber", (sx, cy, fz + 0.001), 0.0036, 0.002, axis="z", segments=12)
    for db_x in (-0.022, 0.022):
        for db_y in (cy + 0.0075, cy - 0.0075):
            _vector_db9(b, db_x, db_y, fz, face=1, compact=True)
    # Rear plate (-Z, Host/IO side): USB-B & CH5 DAIO DB9 (+x), ETH Host RJ45, paired Sync & 12V Power (-x).
    rz = -d / 2 - 0.0006
    b.decal(
        "vn7640_rear",
        textures.tex_vn7640_rear(),
        (0, cy, rz),
        w - 0.016,
        h - 0.010,
        face="-z",
        metallic=0.25,
        roughness=0.48,
    )
    _vector_usb_b(b, 0.030, cy + 0.0068, rz, face=-1)
    _vector_db9(b, 0.030, cy - 0.0075, rz, face=-1, compact=True)
    _vector_rj45(b, -0.006, cy - 0.002, rz, face=-1)
    _vector_binder_port(b, -0.036, cy + 0.0072, rz, face=-1)
    _vector_binder_port(b, -0.036, cy - 0.0072, rz, face=-1)
    return b


def vector_vn4610() -> Builder:
    """126 × 46 × 157 mm Vector VN4610 V2X / 802.11p / GNSS interface with 3 gold SMA jacks & dual CAN FD."""
    w, h, d = 0.126, 0.046, 0.157
    b, cy, top_y = _vector_housing(w, h, d, collar_inset=0.009)
    b.decal(
        "vn4610_top",
        textures.tex_vn4610_top(),
        (0, top_y, 0),
        w - 0.018,
        d - 0.028,
        face="+y",
        metallic=0.04,
        roughness=0.42,
    )
    # Front plate (+Z): 3 gold RF/GNSS SMA antenna jacks on left + 2 stacked CAN FD DB9 connectors on right.
    fz = d / 2 + 0.0006
    b.decal(
        "vn4610_front",
        textures.tex_vn4610_front(),
        (0, cy, fz),
        w - 0.016,
        h - 0.010,
        face="+z",
        metallic=0.25,
        roughness=0.48,
    )
    for sx in (-w / 2 + 0.007, w / 2 - 0.007):
        b.cylinder("rubber", (sx, cy, fz + 0.001), 0.0036, 0.002, axis="z", segments=12)
    for sma_x in (-0.036, -0.0185, -0.001):
        _vector_sma_port(b, sma_x, cy - 0.003, fz, face=1)
    for db_y in (cy + 0.0075, cy - 0.0075):
        _vector_db9(b, 0.029, db_y, fz, face=1, compact=True)
    # Rear plate (-Z): USB-B & DAIO DB9 (+x), ETH RJ45, Binder Sync/Power (-x).
    rz = -d / 2 - 0.0006
    b.decal(
        "vn4610_rear",
        textures.tex_vn4610_rear(),
        (0, cy, rz),
        w - 0.016,
        h - 0.010,
        face="-z",
        metallic=0.25,
        roughness=0.48,
    )
    _vector_usb_b(b, 0.029, cy + 0.0068, rz, face=-1)
    _vector_db9(b, 0.029, cy - 0.0075, rz, face=-1, compact=True)
    _vector_rj45(b, -0.007, cy - 0.002, rz, face=-1)
    _vector_binder_port(b, -0.035, cy - 0.002, rz, face=-1)
    return b


def vector_vn8914() -> Builder:
    """172 × 60 × 188 mm Vector VN8914 modular real-time base with extruded fins, VN8970 blade & keypad."""
    w, h, d = 0.172, 0.060, 0.188
    b, cy, top_y = _vector_housing(w, h, d, collar_inset=0.010, collar_thick=0.011, corner_r=0.009)
    # Sculpted anodized extruded cooling fins across the rear half of the top deck.
    for i in range(11):
        fx = -0.060 + i * 0.012
        b.beveled_box("heatsink", (fx, top_y + 0.0020, -0.038), (0.0055, 0.0042, 0.072), 0.0008)
    # Signature Vector white top faceplate seated on the front half of the top deck.
    b.decal(
        "vn8914_top",
        textures.tex_vn8914_top(),
        (0, top_y, 0.042),
        w - 0.020,
        0.072,
        face="+y",
        metallic=0.04,
        roughness=0.42,
    )
    # Front plate (+Z): upper brushed VN8970 5-channel plug-in blade + lower operator keypad & status LEDs.
    fz = d / 2 + 0.0006
    b.decal(
        "vn8914_front",
        textures.tex_vn8914_front(),
        (0, cy, fz),
        w - 0.016,
        h - 0.010,
        face="+z",
        metallic=0.22,
        roughness=0.42,
    )
    # Knurled thumbscrews securing the VN8970 plug-in module.
    for tx in (-w / 2 + 0.013, w / 2 - 0.013):
        b.cylinder("chrome", (tx, cy + 0.012, fz + 0.004), 0.0036, 0.007, axis="z", segments=12)
    for i in range(5):
        _vector_db9(b, -0.055 + i * 0.0275, cy + 0.0055, fz, face=1, compact=True)
    # 4 sculpted standalone operator keypad buttons + 4 glowing status LEDs along lower strip.
    for i in range(4):
        bx = -0.056 + i * 0.0195
        b.rounded_box("aluminum_brushed", (bx, 0.017, fz + 0.0024), (0.0135, 0.0072, 0.004), 0.0016, axis="z")
    for lx, lmat in ((0.027, "led_green"), (0.039, "led_cyan"), (0.051, "led_amber"), (0.063, "led_green")):
        b.box(lmat, (lx, 0.017, fz + 0.0018), (0.0042, 0.0036, 0.002))
    # Rear plate (-Z): dual RJ45 ETH host, USB-B device, 3x USB-A host, Binder Sync & 12V Power.
    rz = -d / 2 - 0.0006
    b.decal(
        "vn8914_rear",
        textures.tex_vn8914_rear(),
        (0, cy, rz),
        w - 0.016,
        h - 0.010,
        face="-z",
        metallic=0.25,
        roughness=0.48,
    )
    _vector_rj45(b, 0.054, cy - 0.002, rz, face=-1, compact=True)
    _vector_rj45(b, 0.033, cy - 0.002, rz, face=-1, compact=True)
    _vector_usb_b(b, -0.007, cy + 0.0085, rz, face=-1)
    for ux in (0.010, -0.007, -0.024):
        _usb_receptacle(b, ux, cy - 0.009, rz - 0.001, 0.013, 0.006, face=-1)
    _vector_binder_port(b, -0.044, cy - 0.002, rz, face=-1)
    _vector_binder_port(b, -0.061, cy - 0.002, rz, face=-1)
    return b


def vector_vn5650() -> Builder:
    """250 × 44 × 216 mm Vector VN5650 flagship 12-channel Automotive Ethernet & CAN FD interface."""
    w, h, d = 0.250, 0.044, 0.216
    b, cy, top_y = _vector_housing(w, h, d, collar_inset=0.010, collar_thick=0.0105, corner_r=0.009)
    b.decal(
        "vn5650_top",
        textures.tex_vn5650_top(),
        (0, top_y, 0),
        w - 0.020,
        d - 0.030,
        face="+y",
        metallic=0.04,
        roughness=0.42,
    )
    # Front plate (+Z): 2 rows of 6 Automotive Ethernet cages (ETH 1..12) + 2 stacked CAN FD DB9 ports.
    fz = d / 2 + 0.0006
    b.decal(
        "vn5650_front",
        textures.tex_vn5650_front(),
        (0, cy, fz),
        w - 0.018,
        h - 0.010,
        face="+z",
        metallic=0.25,
        roughness=0.48,
    )
    for i in range(6):
        px = -0.089 + i * 0.026
        _vector_rj45(b, px, cy + 0.0068, fz, face=1, compact=True)
        _vector_rj45(b, px, cy - 0.0068, fz, face=1, compact=True)
    _vector_db9(b, 0.082, cy + 0.0070, fz, face=1, compact=True)
    _vector_db9(b, 0.082, cy - 0.0070, fz, face=1, compact=True)
    # Rear plate (-Z): 10G Host RJ45, SFP+ cage, USB-C, DAIO DB9, Binder Sync & 12V DC Power.
    rz = -d / 2 - 0.0006
    b.decal(
        "vn5650_rear",
        textures.tex_vn5650_rear(),
        (0, cy, rz),
        w - 0.018,
        h - 0.010,
        face="-z",
        metallic=0.25,
        roughness=0.48,
    )
    _vector_rj45(b, 0.083, cy - 0.003, rz, face=-1)
    b.rounded_box("chrome", (0.046, cy - 0.003, rz - 0.004), (0.016, 0.011, 0.008), 0.0012, axis="z")
    b.box("cavity", (0.046, cy - 0.003, rz - 0.0082), (0.013, 0.008, 0.0016))
    _vector_usb_c(b, 0.010, cy - 0.003, rz, face=-1)
    _vector_db9(b, -0.038, cy - 0.003, rz, face=-1, compact=True)
    _vector_binder_port(b, -0.075, cy - 0.003, rz, face=-1)
    _vector_binder_port(b, -0.096, cy - 0.003, rz, face=-1)
    return b
