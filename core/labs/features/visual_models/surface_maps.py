"""Tiling surface maps for the close-up ("detail") level of the reference models.

Each surface kind is a small, seamless height field turned into a tangent-space normal map and an
occlusion/roughness/metallic (ORM) map. Plain materials of the same kind share one pair of maps,
projected in metres along the face's main axis, so a powder-coated door and a cast housing read as
different finishes up close. The room level never uses these maps and keeps its bytes.

Everything is generated with a seeded PRNG, so the PNG bytes are the same on every build.
"""

from __future__ import annotations

import functools
import io
import math
import random
from dataclasses import dataclass

from PIL import Image


@dataclass(frozen=True)
class Surface:
    """How a finish looks: lattice sizes and weights of its noise, relief and roughness spread."""

    seed: int
    size: int
    # (lattice cells across the tile, weight) per octave.
    octaves: tuple[tuple[int, float], ...]
    # Normal strength: how steep the relief reads.
    relief: float
    # Roughness multiplier range (low, high): the map scales the material's roughness factor.
    roughness: tuple[float, float]
    # Ambient occlusion in the pits (0 = none).
    occlusion: float
    # Metres one tile covers on the model.
    tile_m: float
    # Streaks along U (brushed metal): cells across V only.
    streaked: bool = False


SURFACES: dict[str, Surface] = {
    # Fine orange-peel texture of a powder-coated sheet (bumps of about half a millimetre).
    "powder_coat": Surface(11, 128, ((32, 0.6), (64, 0.4)), 0.35, (0.9, 1.0), 0.03, 0.02),
    # Straight brushing lines on aluminium and stainless sheet, and extruded heatsinks.
    "brushed": Surface(23, 128, ((64, 0.5), (128, 0.5)), 0.18, (0.8, 1.0), 0.0, 0.04, streaked=True),
    # Sand-cast grain of cast housings.
    "cast": Surface(37, 128, ((16, 0.4), (32, 0.35), (64, 0.25)), 0.28, (0.88, 1.0), 0.04, 0.03),
    # Moulded stipple of instrument housings and bezels.
    "textured_plastic": Surface(41, 128, ((32, 0.5), (64, 0.5)), 0.45, (0.9, 1.0), 0.03, 0.012),
    # Low, wide relief of laminate worktops and mats.
    "laminate": Surface(53, 128, ((8, 0.5), (32, 0.5)), 0.2, (0.92, 1.0), 0.02, 0.1),
}

# Plain materials that take a surface in the detail level. Glass, LEDs, screens and PCBs stay smooth.
SURFACE_OF_MATERIAL: dict[str, str] = {
    "frame": "powder_coat",
    "panel": "powder_coat",
    "rail": "brushed",
    "steel": "brushed",
    "light_grey": "powder_coat",
    "worktop": "laminate",
    "esd_mat": "laminate",
    "esd_mat_green": "laminate",
    "rubber": "textured_plastic",
    "accent": "powder_coat",
    "bin_blue": "textured_plastic",
    "bin_orange": "textured_plastic",
    "socket": "textured_plastic",
    "satin_alloy": "brushed",
    "heatsink": "brushed",
    "white_enclosure": "textured_plastic",
    "dark_blue": "powder_coat",
    "wood_top": "laminate",
    "mesh_dark": "powder_coat",
    "bezel_dark": "textured_plastic",
    "aluminum_brushed": "brushed",
    "rack_beige": "powder_coat",
    "cast_aluminum": "cast",
    "tool_cabinet_teal": "powder_coat",
    "stainless_brushed": "brushed",
    "embedded_rack_grey": "powder_coat",
    "yellow_safety": "powder_coat",
    "red_safety": "powder_coat",
    "test_rack_frame": "powder_coat",
    "safety_orange": "textured_plastic",
    "powder_graphite": "powder_coat",
    "powder_light_grey": "powder_coat",
    "powder_white": "powder_coat",
    "plastic_matte_black": "textured_plastic",
    "plastic_matte_grey": "textured_plastic",
}


def _lattice(rng: random.Random, cells_u: int, cells_v: int) -> list[list[float]]:
    return [[rng.random() for _ in range(cells_u)] for _ in range(cells_v)]


def _smooth(t: float) -> float:
    return t * t * (3.0 - 2.0 * t)


def _value_noise(lattice: list[list[float]], u: float, v: float) -> float:
    """Seamless value noise: the lattice wraps at the tile edge."""
    rows, cols = len(lattice), len(lattice[0])
    x, y = u * cols, v * rows
    x0, y0 = int(x), int(y)
    tx, ty = _smooth(x - x0), _smooth(y - y0)
    x0 %= cols
    y0 %= rows
    x1, y1 = (x0 + 1) % cols, (y0 + 1) % rows
    top = lattice[y0][x0] * (1 - tx) + lattice[y0][x1] * tx
    bottom = lattice[y1][x0] * (1 - tx) + lattice[y1][x1] * tx
    return top * (1 - ty) + bottom * ty


def height_field(surface: Surface) -> list[list[float]]:
    """Height in 0..1 for every pixel of the tile."""
    rng = random.Random(surface.seed)
    size = surface.size
    layers = [(_lattice(rng, 1 if surface.streaked else cells, cells), weight) for cells, weight in surface.octaves]
    total = sum(weight for _, weight in layers)
    field = [
        [
            sum(_value_noise(lattice, (x + 0.5) / size, (y + 0.5) / size) * weight for lattice, weight in layers)
            / total
            for x in range(size)
        ]
        for y in range(size)
    ]
    low = min(min(row) for row in field)
    high = max(max(row) for row in field)
    span = (high - low) or 1.0
    return [[(value - low) / span for value in row] for row in field]


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


@functools.lru_cache(maxsize=len(SURFACES))
def surface_maps(kind: str) -> tuple[bytes, bytes]:
    """PNG bytes of the normal map and the ORM map of one surface kind."""
    surface = SURFACES[kind]
    field = height_field(surface)
    size = surface.size
    normal = Image.new("RGB", (size, size))
    orm = Image.new("RGB", (size, size))
    normal_px = normal.load()
    orm_px = orm.load()
    assert normal_px is not None and orm_px is not None
    low, high = surface.roughness
    for y in range(size):
        for x in range(size):
            dx = (field[y][(x + 1) % size] - field[y][(x - 1) % size]) * surface.relief
            dy = (field[(y + 1) % size][x] - field[(y - 1) % size][x]) * surface.relief
            # Image rows run down, glTF normal maps point +Y up: flip the V slope.
            nx, ny, nz = -dx, dy, 1.0
            length = math.sqrt(nx * nx + ny * ny + nz * nz)
            normal_px[x, y] = tuple(round((c / length * 0.5 + 0.5) * 255) for c in (nx, ny, nz))
            h = field[y][x]
            occlusion = 1.0 - surface.occlusion * (1.0 - h)
            roughness = low + (high - low) * (1.0 - h)
            orm_px[x, y] = (round(occlusion * 255), round(roughness * 255), 255)
    return _png(normal), _png(orm)


def planar_uv(
    position: tuple[float, float, float], normal: tuple[float, float, float], tile_m: float
) -> tuple[float, float]:
    """Project a vertex on the plane its normal faces most, in tiles."""
    ax, ay, az = (abs(c) for c in normal)
    x, y, z = position
    if ax >= ay and ax >= az:
        u, v = z, y
    elif ay >= az:
        u, v = x, z
    else:
        u, v = x, y
    return (round(u / tile_m, 5), round(-v / tile_m, 5))


def planar_tangent(normal: tuple[float, float, float]) -> tuple[float, float, float, float]:
    """Tangent (+U direction) and handedness matching ``planar_uv``, made orthogonal to the normal."""
    nx, ny, nz = normal
    ax, ay, az = abs(nx), abs(ny), abs(nz)
    if ax >= ay and ax >= az:
        t, b = (0.0, 0.0, 1.0), (0.0, -1.0, 0.0)
    elif ay >= az:
        t, b = (1.0, 0.0, 0.0), (0.0, 0.0, -1.0)
    else:
        t, b = (1.0, 0.0, 0.0), (0.0, -1.0, 0.0)
    dot = nx * t[0] + ny * t[1] + nz * t[2]
    tx, ty, tz = t[0] - nx * dot, t[1] - ny * dot, t[2] - nz * dot
    length = math.sqrt(tx * tx + ty * ty + tz * tz) or 1.0
    tx, ty, tz = tx / length, ty / length, tz / length
    # Bitangent = cross(normal, tangent) * w must point along +V.
    cx, cy, cz = ny * tz - nz * ty, nz * tx - nx * tz, nx * ty - ny * tx
    w = 1.0 if cx * b[0] + cy * b[1] + cz * b[2] >= 0 else -1.0
    return (round(tx, 6), round(ty, 6), round(tz, 6), w)
