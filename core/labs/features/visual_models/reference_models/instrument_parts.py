"""Reusable high-resolution instrument sub-assemblies."""

import math

from .builder import Builder, Vec

# --- Reusable high-resolution instrument sub-assemblies ----------------------------------------------------


def _bnc_port(
    b: Builder,
    x: float,
    y: float,
    z: float,
    *,
    face: int = 1,
    ring_mat: str | None = None,
    compact: bool = False,
) -> None:
    """Precision 50-ohm BNC bulkhead jack with optional color ring, bayonet lugs, PTFE dielectric & gold center pin."""
    segs = 12 if compact else 20
    if ring_mat is not None:
        b.cylinder(ring_mat, (x, y, z + face * 0.0018), 0.0086, 0.0034, axis="z", segments=segs)
    b.cylinder("aluminum_brushed", (x, y, z + face * 0.0042), 0.0074, 0.0036, axis="z", segments=6)
    b.cylinder("chrome", (x, y, z + face * 0.0102), 0.0054, 0.0110, axis="z", segments=segs)
    for sx in (-0.0056, 0.0056):
        b.cylinder("chrome", (x + sx, y, z + face * 0.0116), 0.0011, 0.0020, axis="x", segments=6)
    b.cylinder("white_enclosure", (x, y, z + face * 0.0148), 0.0039, 0.0022, axis="z", segments=max(10, segs - 4))
    b.cylinder("cavity", (x, y, z + face * 0.0156), 0.0024, 0.0012, axis="z", segments=max(8, segs - 6))
    b.cylinder("gold", (x, y, z + face * 0.0150), 0.0010, 0.0032, axis="z", segments=8)


def _n_type_port(b: Builder, x: float, y: float, z: float, *, face: int = 1) -> None:
    """Precision stainless/gold RF N-type 50-ohm bulkhead jack with knurled collar, hex nut and tapered nose."""
    b.knurled_cylinder(
        "stainless_brushed", (x, y, z + face * 0.0030), 0.0130, 0.0056, axis="z", flutes=16, depth=0.0007
    )
    b.cylinder("chrome", (x, y, z + face * 0.0076), 0.0105, 0.0044, axis="z", segments=6)
    b.cylinder("chrome", (x, y, z + face * 0.0155), 0.0080, 0.0130, axis="z", segments=22)
    r0, r1 = (0.0080, 0.0072) if face > 0 else (0.0072, 0.0080)
    b.frustum("stainless_brushed", (x, y, z + face * 0.0230), r0, r1, 0.0024, axis="z", segments=22)
    b.cylinder("white_enclosure", (x, y, z + face * 0.0236), 0.0056, 0.0018, axis="z", segments=16)
    b.cylinder("cavity", (x, y, z + face * 0.0242), 0.0038, 0.0012, axis="z", segments=14)
    b.cylinder("gold", (x, y, z + face * 0.0235), 0.0015, 0.0034, axis="z", segments=10)


def _shrouded_banana_jack(b: Builder, x: float, y: float, z: float, color_mat: str, *, face: int = 1) -> None:
    """4 mm CAT-III safety shrouded banana terminal with flange, insulated collar, cavity & chrome sleeve."""
    b.cylinder("bezel_dark", (x, y, z + face * 0.0018), 0.0094, 0.0034, axis="z", segments=18)
    b.cylinder(color_mat, (x, y, z + face * 0.0078), 0.0076, 0.0102, axis="z", segments=18)
    b.cylinder("cavity", (x, y, z + face * 0.0126), 0.0052, 0.0018, axis="z", segments=14)
    b.cylinder("chrome", (x, y, z + face * 0.0112), 0.0025, 0.0034, axis="z", segments=10)


def _iec_inlet(b: Builder, x: float, y: float, z: float, *, face: int = -1) -> None:
    """Rear IEC 60320 C14 mains AC inlet module with 3 brass pins and fuse carrier."""
    b.rounded_box("bezel_dark", (x, y, z + face * 0.0032), (0.048, 0.028, 0.0064), 0.003, axis="z")
    b.box("cavity", (x - 0.008, y, z + face * 0.0060), (0.024, 0.016, 0.0020))
    for px, py in ((-0.014, -0.003), (-0.002, -0.003), (-0.008, 0.004)):
        b.box("gold", (x + px, y + py, z + face * 0.0052), (0.0024, 0.0044, 0.0032))
    b.box("red_safety", (x + 0.013, y, z + face * 0.0056), (0.010, 0.014, 0.0036))


def _rotary_encoder(
    b: Builder,
    x: float,
    y: float,
    z: float,
    *,
    radius: float = 0.019,
    depth: float = 0.016,
    accent_mat: str = "aluminum_brushed",
    halo_mat: str | None = "led_cyan",
) -> None:
    """Machined fluted rotary encoder dial with optional illuminated ring halo, knurled grip & cap index tick."""
    if halo_mat is not None:
        b.cylinder(halo_mat, (x, y, z + 0.0012), radius * 1.18, 0.0022, axis="z", segments=24)
    b.cylinder(accent_mat, (x, y, z + 0.0026), radius * 1.10, 0.0034, axis="z", segments=24)
    b.knurled_cylinder("bezel_dark", (x, y, z + 0.0042 + depth / 2), radius, depth, axis="z", flutes=18, depth=0.0010)
    b.cylinder(accent_mat, (x, y, z + 0.0042 + depth + 0.0014), radius * 0.78, 0.0028, axis="z", segments=22)
    b.box("white_enclosure", (x, y + radius * 0.44, z + 0.0042 + depth + 0.0029), (0.0022, radius * 0.40, 0.0010))


def _tubular_handle(
    b: Builder,
    x: float,
    y0: float,
    y1: float,
    z: float,
    *,
    radius: float = 0.0052,
    reach: float = 0.028,
    material: str = "stainless_brushed",
) -> None:
    """Smooth curved U-shaped machined aluminum rack/instrument pull handle with bolted flange ferrules."""
    bend = min(0.011, (y1 - y0) * 0.25, reach * 0.55)
    pts: list[Vec] = [(x, y0, z), (x, y0, z + reach - bend)]
    for k in range(1, 5):
        ang = (math.pi / 2) * (k / 4)
        pts.append((x, y0 + bend * (1.0 - math.cos(ang)), z + reach - bend + bend * math.sin(ang)))
    for k in range(5):
        ang = (math.pi / 2) * (k / 4)
        pts.append((x, y1 - bend + bend * math.sin(ang), z + reach - bend + bend * math.cos(ang)))
    pts.append((x, y1, z))
    b.tube(material, pts, radius, segments=12, capped=False)
    for hy in (y0, y1):
        b.cylinder("bezel_dark", (x, hy, z + 0.0025), radius * 1.45, 0.005, axis="z", segments=12)


def _rack_ear(b: Builder, x: float, cy: float, z: float, height: float) -> None:
    """19-inch brushed-aluminum rack mounting ear with elongated EIA oval mounting slots."""
    b.beveled_box("aluminum_brushed", (x, cy, z), (0.020, height, 0.008), bevel=0.001)
    for sy in (cy - height * 0.36, cy - height * 0.14, cy + height * 0.14, cy + height * 0.36):
        b.rounded_box("cavity", (x, sy, z + 0.0042), (0.0085, 0.0055, 0.0012), 0.0025, axis="z", corner_segs=4)


def _chassis_screws(b: Builder, coords: list[Vec], *, face: str = "+z", radius: float = 0.0024) -> None:
    """Subtle stainless pan-head Torx chassis screws for crisp close-up realism."""
    axis = face[1]
    sign = 1.0 if face[0] == "+" else -1.0
    for cx, cy, cz in coords:
        off = (
            cx + (sign * 0.0008 if axis == "x" else 0.0),
            cy + (sign * 0.0008 if axis == "y" else 0.0),
            cz + (sign * 0.0008 if axis == "z" else 0.0),
        )
        b.cylinder("chrome", off, radius, 0.0016, axis=axis, segments=8)


def _fan_grille(
    b: Builder, x: float, y: float, z: float, radius: float, *, face: int = -1, compact: bool = False
) -> None:
    """Circular instrument cooling fan bay with dark recess, motor hub, radial struts & chrome finger rings."""
    segs = 16 if compact else 22
    c_segs = 3 if compact else 5
    b.cylinder("cavity", (x, y, z + face * 0.0014), radius, 0.0028, axis="z", segments=segs)
    b.cylinder(
        "bezel_dark", (x, y, z + face * 0.0028), radius * 0.28, 0.0022, axis="z", segments=10 if compact else 14
    )
    for ang in (0.0, math.pi / 4, math.pi / 2, 3 * math.pi / 4):
        b.rotated_box("chrome", (x, y, z + face * 0.0034), (radius * 1.92, 0.0022, 0.0016), rz=ang)
    for frac in (0.52, 0.80, 0.98):
        r_ring = radius * frac
        b.rounded_collar(
            "chrome",
            (x, y, z + face * 0.0036),
            (r_ring * 2, r_ring * 2, 0.0018),
            0.0016,
            r_ring,
            axis="z",
            corner_segs=c_segs,
        )
