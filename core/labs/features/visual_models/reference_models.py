"""Reference 3D models built in code: original, license-free GLB files used as catalog defaults.

Models face +Z, stand on y = 0 and use metres. Freestanding models are centred on x and z.
Rack devices are centred on x with the front flange at z = 0. Deterministic bytes allow seeding
to find the same asset by its sha256.
"""

import json
import math
import struct
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import partial
from typing import Any

from . import surface_maps, textures
from .storage_spec import STORAGE_SPEC_SCHEMA_VERSION, validate_storage_spec

# name: (base colour RGBA, metallic, roughness, emissive RGB)
MATERIALS: dict[str, tuple[tuple[float, float, float, float], float, float, tuple[float, float, float]]] = {
    "frame": ((0.05, 0.06, 0.08, 1), 0.7, 0.45, (0, 0, 0)),
    "panel": ((0.10, 0.12, 0.15, 1), 0.6, 0.5, (0, 0, 0)),
    "cavity": ((0.02, 0.025, 0.03, 1), 0.2, 0.9, (0, 0, 0)),
    "rail": ((0.55, 0.58, 0.62, 1), 0.9, 0.3, (0, 0, 0)),
    "chrome": ((0.8, 0.82, 0.85, 1), 1.0, 0.2, (0, 0, 0)),
    "steel": ((0.62, 0.66, 0.7, 1), 0.8, 0.4, (0, 0, 0)),
    "light_grey": ((0.78, 0.8, 0.82, 1), 0.3, 0.55, (0, 0, 0)),
    "worktop": ((0.86, 0.85, 0.8, 1), 0.0, 0.6, (0, 0, 0)),
    "esd_mat": ((0.18, 0.32, 0.42, 1), 0.0, 0.85, (0, 0, 0)),
    "rubber": ((0.04, 0.04, 0.04, 1), 0.0, 0.95, (0, 0, 0)),
    "glass": ((0.2, 0.32, 0.4, 1), 0.1, 0.1, (0.02, 0.04, 0.05)),
    "screen": ((0.02, 0.08, 0.1, 1), 0.0, 0.25, (0.05, 0.45, 0.5)),
    "led_green": ((0.1, 0.9, 0.5, 1), 0.0, 0.4, (0.1, 0.9, 0.5)),
    "led_white": ((0.95, 0.95, 0.9, 1), 0.0, 0.4, (0.9, 0.9, 0.85)),
    "accent": ((0.15, 0.55, 0.85, 1), 0.2, 0.5, (0, 0, 0)),
    "bin_blue": ((0.2, 0.45, 0.8, 1), 0.0, 0.6, (0, 0, 0)),
    "bin_orange": ((0.9, 0.5, 0.15, 1), 0.0, 0.6, (0, 0, 0)),
    "socket": ((0.92, 0.92, 0.9, 1), 0.0, 0.6, (0, 0, 0)),
    # Satin surfaces retain their tint under the dashboard's direct and ambient lighting.
    "satin_alloy": ((0.58, 0.66, 0.76, 1), 0.42, 0.34, (0, 0, 0)),
    "header_pin": ((0.97, 0.58, 0.11, 1), 0.38, 0.3, (0, 0, 0)),
    "logic_mask": ((0.1, 0.025, 0.25, 1), 0.12, 0.43, (0, 0, 0)),
    "motor_mask": ((0.4, 0.025, 0.05, 1), 0.12, 0.43, (0, 0, 0)),
    "sensor_mask": ((0.01, 0.1, 0.35, 1), 0.12, 0.43, (0, 0, 0)),
    "pcb_green": ((0.06, 0.36, 0.16, 1), 0.15, 0.45, (0, 0, 0)),
    "pcb_blue": ((0.08, 0.22, 0.48, 1), 0.15, 0.45, (0, 0, 0)),
    "copper": ((0.78, 0.45, 0.24, 1), 0.95, 0.28, (0, 0, 0)),
    "gold": ((0.88, 0.72, 0.25, 1), 0.95, 0.25, (0, 0, 0)),
    "chip_black": ((0.04, 0.045, 0.055, 1), 0.15, 0.55, (0, 0, 0)),
    "heatsink": ((0.18, 0.2, 0.24, 1), 0.85, 0.35, (0, 0, 0)),
    "yellow_safety": ((0.92, 0.74, 0.08, 1), 0.25, 0.45, (0, 0, 0)),
    "red_safety": ((0.84, 0.14, 0.14, 1), 0.2, 0.45, (0.06, 0.01, 0.01)),
    "led_amber": ((0.98, 0.65, 0.1, 1), 0.0, 0.35, (0.95, 0.55, 0.05)),
    "led_cyan": ((0.12, 0.85, 0.95, 1), 0.0, 0.35, (0.1, 0.78, 0.9)),
    "led_red": ((0.95, 0.18, 0.18, 1), 0.0, 0.35, (0.9, 0.12, 0.12)),
    "white_enclosure": ((0.88, 0.9, 0.92, 1), 0.2, 0.45, (0, 0, 0)),
    "dark_blue": ((0.08, 0.2, 0.38, 1), 0.35, 0.45, (0, 0, 0)),
    "wood_top": ((0.68, 0.52, 0.35, 1), 0.0, 0.65, (0, 0, 0)),
    "mesh_dark": ((0.07, 0.08, 0.1, 1), 0.5, 0.75, (0, 0, 0)),
    "vector_red": ((0.56, 0.014, 0.028, 1), 0.04, 0.58, (0.02, 0.0, 0.004)),
    "bezel_dark": ((0.032, 0.036, 0.044, 1), 0.32, 0.42, (0, 0, 0)),
    "lauterbach_white": ((0.84, 0.85, 0.87, 1), 0.06, 0.36, (0, 0, 0)),
    "aluminum_brushed": ((0.70, 0.73, 0.77, 1), 0.88, 0.30, (0, 0, 0)),
    "rack_beige": ((0.58, 0.57, 0.53, 1), 0.10, 0.56, (0, 0, 0)),
    "ecu_blue": ((0.44, 0.54, 0.74, 1), 0.58, 0.36, (0, 0, 0)),
    "usb_blue": ((0.015, 0.22, 0.72, 1), 0.08, 0.38, (0, 0, 0)),
    "green_terminal": ((0.03, 0.44, 0.11, 1), 0.12, 0.44, (0, 0, 0)),
    "yellow_terminal": ((0.82, 0.60, 0.02, 1), 0.12, 0.44, (0, 0, 0)),
    "red_terminal": ((0.54, 0.015, 0.02, 1), 0.12, 0.44, (0, 0, 0)),
    "fluke_yellow": ((0.86, 0.54, 0.012, 1), 0.03, 0.62, (0, 0, 0)),
    "segger_green": ((0.02, 0.44, 0.14, 1), 0.08, 0.42, (0, 0, 0)),
    "weller_teal": ((0.018, 0.22, 0.36, 1), 0.14, 0.44, (0, 0, 0)),
    "cast_aluminum": ((0.54, 0.58, 0.62, 1), 0.80, 0.40, (0, 0, 0)),
    "nucleo_white": ((0.90, 0.91, 0.92, 1), 0.06, 0.42, (0, 0, 0)),
    "phoenix_green": ((0.04, 0.38, 0.12, 1), 0.08, 0.48, (0, 0, 0)),
    "fakra_blue": ((0.03, 0.22, 0.64, 1), 0.08, 0.40, (0, 0, 0)),
    "cabinet_glazing": ((0.37, 0.55, 0.62, 0.20), 0.0, 0.18, (0, 0, 0)),
    "tool_cabinet_teal": ((0.045, 0.27, 0.30, 1), 0.26, 0.50, (0, 0, 0)),
    "stainless_brushed": ((0.76, 0.78, 0.80, 1), 0.92, 0.24, (0, 0, 0)),
    "smoked_glass": ((0.12, 0.16, 0.20, 0.34), 0.08, 0.12, (0, 0, 0)),
    "ir_glow": ((0.95, 0.38, 0.08, 1), 0.0, 0.30, (0.95, 0.34, 0.04)),
    "pei_gold": ((0.72, 0.54, 0.18, 1), 0.35, 0.55, (0, 0, 0)),
    "water_bath": ((0.36, 0.72, 0.84, 0.30), 0.05, 0.08, (0.01, 0.04, 0.06)),
    "embedded_rack_grey": ((0.17, 0.18, 0.185, 1), 0.22, 0.56, (0, 0, 0)),
    "esd_mat_green": ((0.002, 0.052, 0.020, 1), 0.0, 0.88, (0, 0, 0)),
    "test_rack_frame": ((0.34, 0.33, 0.29, 1), 0.12, 0.58, (0, 0, 0)),
    "safety_orange": ((0.80, 0.15, 0.005, 1), 0.03, 0.58, (0, 0, 0)),
    "start_green": ((0.01, 0.32, 0.07, 1), 0.05, 0.30, (0.0, 0.08, 0.015)),
    "caster_red": ((0.56, 0.014, 0.028, 1), 0.04, 0.58, (0.02, 0.0, 0.004)),
    "estop_red": ((0.50, 0.010, 0.010, 1), 0.05, 0.32, (0.015, 0.0, 0.0)),
    # Library finishes (quality-pass brief, section 7): use these instead of a new colour per model. Base colours
    # are the brief's sRGB values in linear light. Safety colours, brushed metals, glazing and most status LEDs
    # are the existing yellow_safety / red_safety / start_green, stainless_brushed / aluminum_brushed,
    # cabinet_glazing / smoked_glass and led_* entries above.
    "powder_graphite": ((0.024, 0.028, 0.037, 1), 0.3, 0.55, (0, 0, 0)),  # #2b2f36: rack frames, instrument cases
    "powder_light_grey": ((0.584, 0.604, 0.631, 1), 0.2, 0.6, (0, 0, 0)),  # #c9ccd0: cabinets, lockers, shelving
    "powder_white": ((0.791, 0.807, 0.823, 1), 0.15, 0.6, (0, 0, 0)),  # #e6e8ea: cleanroom and lab furniture
    "moulded_slate": ((0.055, 0.063, 0.075, 1), 0.0, 0.56, (0, 0, 0)),
    "moulded_charcoal": ((0.025, 0.029, 0.036, 1), 0.0, 0.48, (0, 0, 0)),
    "coated_lens": ((0.013, 0.035, 0.052, 1), 0.18, 0.25, (0, 0, 0)),
    "plastic_matte_black": ((0.011, 0.012, 0.015, 1), 0.0, 0.65, (0, 0, 0)),  # #1b1d21: peripherals, bezels
    "plastic_matte_grey": ((0.102, 0.114, 0.133, 1), 0.0, 0.65, (0, 0, 0)),  # #5a5f66: peripherals, bezels
    "led_blue": ((0.05, 0.25, 0.98, 1), 0.0, 0.35, (0.04, 0.2, 0.9)),  # identify
}

Vec = tuple[float, float, float]
UV = tuple[float, float]


@dataclass
class _Mesh:
    positions: list[Vec] = field(default_factory=list)
    normals: list[Vec] = field(default_factory=list)
    indices: list[int] = field(default_factory=list)


@dataclass
class _TexturedMesh:
    png_bytes: bytes
    metallic: float = 0.05
    roughness: float = 0.45
    emissive: float = 0.0
    positions: list[Vec] = field(default_factory=list)
    normals: list[Vec] = field(default_factory=list)
    uvs: list[UV] = field(default_factory=list)
    indices: list[int] = field(default_factory=list)


def _rounded_rect_loop(w: float, h: float, r: float, corner_segs: int = 6) -> list[tuple[float, float, float, float]]:
    """Return CCW 2D loop of (u, v, nu, nv) points for a rounded rectangle centred at (0, 0)."""
    r = max(1e-5, min(r, w / 2 - 1e-5, h / 2 - 1e-5))
    hw, hh = w / 2 - r, h / 2 - r
    corners = (
        (hw, hh, 0.0, math.pi / 2),
        (-hw, hh, math.pi / 2, math.pi),
        (-hw, -hh, math.pi, 3 * math.pi / 2),
        (hw, -hh, 3 * math.pi / 2, 2 * math.pi),
    )
    pts: list[tuple[float, float, float, float]] = []
    for cx, cy, a0, a1 in corners:
        for s in range(corner_segs + 1):
            ang = a0 + (a1 - a0) * (s / corner_segs)
            ca, sa = math.cos(ang), math.sin(ang)
            pts.append((cx + r * ca, cy + r * sa, ca, sa))
    return pts


def _axis_frame(
    centre: Vec, axis: str
) -> tuple[Callable[[float, float, float], Vec], Callable[[float, float, float], Vec]]:
    """Right-handed (u, v, b) frame along axis ('x', 'y', or 'z') so CCW in (u, v) faces +b."""
    cx, cy, cz = centre
    if axis == "z":
        return (lambda u, v, b: (cx + u, cy + v, cz + b)), (lambda u, v, b: (u, v, b))
    if axis == "y":
        return (lambda u, v, b: (cx + u, cy + b, cz - v)), (lambda u, v, b: (u, b, -v))
    return (lambda u, v, b: (cx + b, cy + u, cz + v)), (lambda u, v, b: (b, u, v))


DETAIL_LEVELS = ("room", "detail")
# How far a straight facet may sit inside the true circle in the "detail" level, in metres.
DETAIL_CHORD_TOLERANCE = 0.00005
DETAIL_MAX_SEGMENTS = 64
_DETAIL_LEVEL: ContextVar[str] = ContextVar("labmango_detail_level", default="room")


@contextmanager
def detail_level(level: str) -> Iterator[None]:
    """Build every Builder in this block at ``level``; "room" keeps today's exact geometry."""
    if level not in DETAIL_LEVELS:
        raise ValueError(f"Unknown detail level: {level}")
    token = _DETAIL_LEVEL.set(level)
    try:
        with textures.decal_level(level):
            yield
    finally:
        _DETAIL_LEVEL.reset(token)


def adaptive_segments(segments: int, radius: float, level: str) -> int:
    """Segments for a circle: the given count in "room", enough for a smooth outline in "detail"."""
    if level == "room" or radius <= DETAIL_CHORD_TOLERANCE:
        return segments
    needed = math.ceil(math.pi / math.acos(1.0 - DETAIL_CHORD_TOLERANCE / radius))
    return max(segments, min(DETAIL_MAX_SEGMENTS, needed + needed % 2))


def _float32(value: float) -> float:
    return struct.unpack("<f", struct.pack("<f", value))[0]


def _quaternion_xyz(degrees: Vec) -> list[float]:
    """glTF rotation [x, y, z, w] for turns about x, then y, then z (three.js Euler order "XYZ")."""
    hx, hy, hz = (math.radians(a) / 2 for a in degrees)
    cx, sx, cy, sy, cz, sz = math.cos(hx), math.sin(hx), math.cos(hy), math.sin(hy), math.cos(hz), math.sin(hz)
    return [
        round(sx * cy * cz + cx * sy * sz, 9),
        round(cx * sy * cz - sx * cy * sz, 9),
        round(cx * cy * sz + sx * sy * cz, 9),
        round(cx * cy * cz - sx * sy * sz, 9),
    ]


# Room files that write exact float32 accessor bounds (the glTF validator's rule). Every other room file keeps the
# legacy 6-decimal rounding so its pinned bytes stay put; a model joins this set when it is re-pinned on purpose.
EXACT_ROOM_BOUNDS = frozenset(
    {
        "vector-vt-system",
        "segger-jlink",
        "battery-test-cabinet",
        "compact-keyboard",
        "electronics-dry-cabinet",
        "embedded-test-rack",
        "esd-stackable-tote",
        "full-size-keyboard",
        "hil-test-rack",
        "lithium-battery-safe-cabinet",
        "optical-mouse",
        "smd-reel-tower",
        "wall-mount-rack-9u",
    }
)


class Builder:
    """Collects boxes, rounded extrusions, collars, cylinders and textured decals into a single GLB v2."""

    def __init__(self) -> None:
        self.meshes: dict[str, _Mesh] = {}
        self.textured: dict[str, _TexturedMesh] = {}
        self.parts: list[tuple[str, Vec, Builder]] = []
        # Rest rotation of this part's node (degrees about x, y, z, applied in that order), when it has one.
        self.rest_rotation_deg: Vec | None = None
        self.storage_spec: dict[str, Any] | None = None
        # Extra ``asset.extras`` entries besides ``labmango_storage``, e.g. ``labmango_rack``.
        self.extras: dict[str, Any] = {}
        # Detail level, read once from the context so model functions need no change.
        self.detail = _DETAIL_LEVEL.get()

    def _segments(self, segments: int, radius: float) -> int:
        return adaptive_segments(segments, radius, self.detail)

    def part(self, name: str, pivot: Vec = (0.0, 0.0, 0.0), rotation_deg: Vec | None = None) -> "Builder":
        """Create an independently articulated child glTF node positioned at ``pivot``.

        A part of a part is a node inside it, moving with it (a monitor that tilts on its sliding carriage).
        ``rotation_deg`` is the node's rest rotation: its geometry is drawn as when the part is upright, and it
        rests turned by it (a monitor folded flat), so a hinge opening by the opposite angle stands it up.
        """
        child = Builder()
        child.rest_rotation_deg = rotation_deg
        self.parts.append((name, pivot, child))
        return child

    def _mesh(self, material: str) -> _Mesh:
        if material not in MATERIALS:
            raise KeyError(material)
        return self.meshes.setdefault(material, _Mesh())

    def box(self, material: str, centre: Vec, size: Vec) -> None:
        mesh = self._mesh(material)
        (cx, cy, cz), (sx, sy, sz) = centre, size
        x0, x1, y0, y1, z0, z1 = cx - sx / 2, cx + sx / 2, cy - sy / 2, cy + sy / 2, cz - sz / 2, cz + sz / 2
        faces = (
            ((0, 0, 1), ((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1))),
            ((0, 0, -1), ((x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0))),
            ((1, 0, 0), ((x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1))),
            ((-1, 0, 0), ((x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0))),
            ((0, 1, 0), ((x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (x0, y1, z0))),
            ((0, -1, 0), ((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1))),
        )
        for normal, corners in faces:
            base = len(mesh.positions)
            mesh.positions.extend(corners)
            mesh.normals.extend([normal] * 4)
            mesh.indices.extend((base, base + 1, base + 2, base, base + 2, base + 3))

    def beveled_box(self, material: str, centre: Vec, size: Vec, bevel: float = 0.002) -> None:
        """A box with subtle 45-degree edge chamfers on top/bottom rims for realistic specular highlights."""
        (cx, cy, cz), (sx, sy, sz) = centre, size
        bv = min(bevel, sx * 0.18, sy * 0.18, sz * 0.18)
        if bv <= 1e-5:
            self.box(material, centre, size)
            return
        mesh = self._mesh(material)
        hx, hy, hz = sx / 2, sy / 2, sz / 2
        ihx, ihy, ihz = hx - bv, hy - bv, hz - bv

        def quad(a: Vec, b: Vec, c: Vec, d: Vec, n: Vec) -> None:
            base = len(mesh.positions)
            mesh.positions.extend((a, b, c, d))
            mesh.normals.extend((n, n, n, n))
            mesh.indices.extend((base, base + 1, base + 2, base, base + 2, base + 3))

        # 6 main flat faces (inset by bevel).
        quad(
            (cx - ihx, cy - ihy, cz + hz),
            (cx + ihx, cy - ihy, cz + hz),
            (cx + ihx, cy + ihy, cz + hz),
            (cx - ihx, cy + ihy, cz + hz),
            (0, 0, 1),
        )
        quad(
            (cx + ihx, cy - ihy, cz - hz),
            (cx - ihx, cy - ihy, cz - hz),
            (cx - ihx, cy + ihy, cz - hz),
            (cx + ihx, cy + ihy, cz - hz),
            (0, 0, -1),
        )
        quad(
            (cx + hx, cy - ihy, cz + ihz),
            (cx + hx, cy - ihy, cz - ihz),
            (cx + hx, cy + ihy, cz - ihz),
            (cx + hx, cy + ihy, cz + ihz),
            (1, 0, 0),
        )
        quad(
            (cx - hx, cy - ihy, cz - ihz),
            (cx - hx, cy - ihy, cz + ihz),
            (cx - hx, cy + ihy, cz + ihz),
            (cx - hx, cy + ihy, cz - ihz),
            (-1, 0, 0),
        )
        quad(
            (cx - ihx, cy + hy, cz + ihz),
            (cx + ihx, cy + hy, cz + ihz),
            (cx + ihx, cy + hy, cz - ihz),
            (cx - ihx, cy + hy, cz - ihz),
            (0, 1, 0),
        )
        quad(
            (cx - ihx, cy - hy, cz - ihz),
            (cx + ihx, cy - hy, cz - ihz),
            (cx + ihx, cy - hy, cz + ihz),
            (cx - ihx, cy - hy, cz + ihz),
            (0, -1, 0),
        )
        # 12 chamfer strips connecting the faces.
        s = math.sqrt(0.5)
        # Top 4 chamfers.
        quad(
            (cx - ihx, cy + ihy, cz + hz),
            (cx + ihx, cy + ihy, cz + hz),
            (cx + ihx, cy + hy, cz + ihz),
            (cx - ihx, cy + hy, cz + ihz),
            (0, s, s),
        )
        quad(
            (cx + ihx, cy + ihy, cz - hz),
            (cx - ihx, cy + ihy, cz - hz),
            (cx - ihx, cy + hy, cz - ihz),
            (cx + ihx, cy + hy, cz - ihz),
            (0, s, -s),
        )
        quad(
            (cx + hx, cy + ihy, cz + ihz),
            (cx + hx, cy + ihy, cz - ihz),
            (cx + ihx, cy + hy, cz - ihz),
            (cx + ihx, cy + hy, cz + ihz),
            (s, s, 0),
        )
        quad(
            (cx - hx, cy + ihy, cz - ihz),
            (cx - hx, cy + ihy, cz + ihz),
            (cx - ihx, cy + hy, cz + ihz),
            (cx - ihx, cy + hy, cz - ihz),
            (-s, s, 0),
        )
        # Bottom 4 chamfers.
        quad(
            (cx - ihx, cy - hy, cz + ihz),
            (cx + ihx, cy - hy, cz + ihz),
            (cx + ihx, cy - ihy, cz + hz),
            (cx - ihx, cy - ihy, cz + hz),
            (0, -s, s),
        )
        quad(
            (cx + ihx, cy - hy, cz - ihz),
            (cx - ihx, cy - hy, cz - ihz),
            (cx - ihx, cy - ihy, cz - hz),
            (cx + ihx, cy - ihy, cz - hz),
            (0, -s, -s),
        )
        quad(
            (cx + ihx, cy - hy, cz + ihz),
            (cx + ihx, cy - hy, cz - ihz),
            (cx + hx, cy - ihy, cz - ihz),
            (cx + hx, cy - ihy, cz + ihz),
            (s, -s, 0),
        )
        quad(
            (cx - ihx, cy - hy, cz - ihz),
            (cx - ihx, cy - hy, cz + ihz),
            (cx - hx, cy - ihy, cz + ihz),
            (cx - hx, cy - ihy, cz - ihz),
            (-s, -s, 0),
        )
        # Vertical 4 chamfers.
        quad(
            (cx + ihx, cy - ihy, cz + hz),
            (cx + hx, cy - ihy, cz + ihz),
            (cx + hx, cy + ihy, cz + ihz),
            (cx + ihx, cy + ihy, cz + hz),
            (s, 0, s),
        )
        quad(
            (cx + hx, cy - ihy, cz - ihz),
            (cx + ihx, cy - ihy, cz - hz),
            (cx + ihx, cy + ihy, cz - hz),
            (cx + hx, cy + ihy, cz - ihz),
            (s, 0, -s),
        )
        quad(
            (cx - ihx, cy - ihy, cz - hz),
            (cx - hx, cy - ihy, cz - ihz),
            (cx - hx, cy + ihy, cz - ihz),
            (cx - ihx, cy + ihy, cz - hz),
            (-s, 0, -s),
        )
        quad(
            (cx - hx, cy - ihy, cz + ihz),
            (cx - ihx, cy - ihy, cz + hz),
            (cx - ihx, cy + ihy, cz + hz),
            (cx - hx, cy + ihy, cz + ihz),
            (-s, 0, s),
        )

    def rounded_box(
        self,
        material: str,
        centre: Vec,
        size: Vec,
        radius: float,
        *,
        axis: str = "z",
        corner_segs: int = 6,
    ) -> None:
        """Extrude a rounded-rectangle cross-section along axis ('x', 'y' or 'z')."""
        mesh = self._mesh(material)
        corner_segs = max(corner_segs, self._segments(4 * corner_segs, radius) // 4)
        sx, sy, sz = size
        if axis == "z":
            pw, ph, length = sx, sy, sz
        elif axis == "y":
            pw, ph, length = sx, sz, sy
        else:
            pw, ph, length = sy, sz, sx
        orient, direction = _axis_frame(centre, axis)
        loop = _rounded_rect_loop(pw, ph, radius, corner_segs)
        half = length / 2
        n = len(loop)
        # Smooth extruded walls.
        base = len(mesh.positions)
        for u, v, nu, nv in loop:
            mesh.positions.extend((orient(u, v, -half), orient(u, v, half)))
            mesh.normals.extend((direction(nu, nv, 0.0),) * 2)
        for i in range(n):
            a, b = base + 2 * i, base + 2 * ((i + 1) % n)
            mesh.indices.extend((a, b, b + 1, a, b + 1, a + 1))
        # Flat end caps.
        for sign in (-1.0, 1.0):
            ci = len(mesh.positions)
            nrm = direction(0.0, 0.0, sign)
            mesh.positions.append(orient(0.0, 0.0, sign * half))
            mesh.normals.append(nrm)
            for u, v, _, _ in loop:
                mesh.positions.append(orient(u, v, sign * half))
                mesh.normals.append(nrm)
            for i in range(n):
                a, b = ci + 1 + i, ci + 1 + ((i + 1) % n)
                mesh.indices.extend((ci, a, b) if sign > 0 else (ci, b, a))

    def rounded_collar(
        self,
        material: str,
        centre: Vec,
        outer_size: Vec,
        wall: float,
        radius: float,
        *,
        axis: str = "z",
        corner_segs: int = 6,
    ) -> None:
        """Hollow rounded-rectangle bumper ring (e.g. Vector crimson rubber protective collars)."""
        mesh = self._mesh(material)
        corner_segs = max(corner_segs, self._segments(4 * corner_segs, radius) // 4)
        sx, sy, sz = outer_size
        if axis == "z":
            ow, oh, length = sx, sy, sz
        elif axis == "y":
            ow, oh, length = sx, sz, sy
        else:
            ow, oh, length = sy, sz, sx
        orient, direction = _axis_frame(centre, axis)
        outer = _rounded_rect_loop(ow, oh, radius, corner_segs)
        inner = _rounded_rect_loop(ow - 2 * wall, oh - 2 * wall, max(0.001, radius - wall), corner_segs)
        half = length / 2
        n = len(outer)
        # Outer wall.
        base = len(mesh.positions)
        for u, v, nu, nv in outer:
            mesh.positions.extend((orient(u, v, -half), orient(u, v, half)))
            mesh.normals.extend((direction(nu, nv, 0.0),) * 2)
        for i in range(n):
            a, b = base + 2 * i, base + 2 * ((i + 1) % n)
            mesh.indices.extend((a, b, b + 1, a, b + 1, a + 1))
        # Inner wall (reversed winding & inverted normals).
        base_in = len(mesh.positions)
        for u, v, nu, nv in inner:
            mesh.positions.extend((orient(u, v, -half), orient(u, v, half)))
            mesh.normals.extend((direction(-nu, -nv, 0.0),) * 2)
        for i in range(n):
            a, b = base_in + 2 * i, base_in + 2 * ((i + 1) % n)
            mesh.indices.extend((a, a + 1, b + 1, a, b + 1, b))
        # Front (+half) and rear (-half) annular caps.
        for sign in (-1.0, 1.0):
            nrm = direction(0.0, 0.0, sign)
            cap_base = len(mesh.positions)
            for (ou, ov, _, _), (iu, iv, _, _) in zip(outer, inner, strict=True):
                mesh.positions.extend((orient(iu, iv, sign * half), orient(ou, ov, sign * half)))
                mesh.normals.extend((nrm, nrm))
            for i in range(n):
                a, b = cap_base + 2 * i, cap_base + 2 * ((i + 1) % n)
                if sign > 0:
                    mesh.indices.extend((a, a + 1, b + 1, a, b + 1, b))
                else:
                    mesh.indices.extend((a, b + 1, a + 1, a, b, b + 1))

    def decal(
        self,
        name: str,
        png_bytes: bytes,
        centre: Vec,
        width: float,
        height: float,
        *,
        face: str = "+z",
        rx: float = 0.0,
        metallic: float = 0.05,
        roughness: float = 0.45,
        emissive: float = 0.0,
    ) -> None:
        """Add a UV-mapped PNG faceplate/LCD quad embedded directly into the GLB binary chunk."""
        tm = self.textured.setdefault(
            name, _TexturedMesh(png_bytes=png_bytes, metallic=metallic, roughness=roughness, emissive=emissive)
        )
        cx, cy, cz = centre
        hw, hh = width / 2, height / 2
        if face == "+z":
            local_corners: tuple[Vec, Vec, Vec, Vec] = ((-hw, -hh, 0.0), (hw, -hh, 0.0), (hw, hh, 0.0), (-hw, hh, 0.0))
            nrm: Vec = (0.0, 0.0, 1.0)
        elif face == "-z":
            local_corners = ((hw, -hh, 0.0), (-hw, -hh, 0.0), (-hw, hh, 0.0), (hw, hh, 0.0))
            nrm = (0.0, 0.0, -1.0)
        elif face == "+y":
            # Image top -> -Z (rear), image bottom -> +Z (front facing viewer).
            local_corners = ((-hw, 0.0, hh), (hw, 0.0, hh), (hw, 0.0, -hh), (-hw, 0.0, -hh))
            nrm = (0.0, 1.0, 0.0)
        elif face == "+x":
            local_corners = ((0.0, -hh, hw), (0.0, -hh, -hw), (0.0, hh, -hw), (0.0, hh, hw))
            nrm = (1.0, 0.0, 0.0)
        elif face == "-x":
            local_corners = ((0.0, -hh, -hw), (0.0, -hh, hw), (0.0, hh, hw), (0.0, hh, -hw))
            nrm = (-1.0, 0.0, 0.0)
        else:
            raise ValueError(f"Unsupported decal face: {face}")
        if rx != 0.0:
            cr, sr = math.cos(rx), math.sin(rx)
            corners = tuple((cx + x, cy + y * cr - z * sr, cz + y * sr + z * cr) for x, y, z in local_corners)
            nrm = (nrm[0], nrm[1] * cr - nrm[2] * sr, nrm[1] * sr + nrm[2] * cr)
        else:
            corners = tuple((cx + x, cy + y, cz + z) for x, y, z in local_corners)
        base = len(tm.positions)
        tm.positions.extend(corners)
        tm.normals.extend((nrm,) * 4)
        tm.uvs.extend(((0.0, 1.0), (1.0, 1.0), (1.0, 0.0), (0.0, 0.0)))
        tm.indices.extend((base, base + 1, base + 2, base, base + 2, base + 3))

    def rotated_cylinder(
        self,
        material: str,
        centre: Vec,
        radius: float,
        length: float,
        *,
        rx: float = 0.0,
        ry: float = 0.0,
        rz: float = 0.0,
        segments: int = 16,
    ) -> None:
        """A Y-axis capped cylinder rotated around its centre by Euler angles (radians, XYZ order)."""
        mesh = self._mesh(material)
        segments = self._segments(segments, radius)
        cx, cy, cz = centre
        cxr, sxr = math.cos(rx), math.sin(rx)
        cyr, syr = math.cos(ry), math.sin(ry)
        czr, szr = math.cos(rz), math.sin(rz)

        def rot(v: Vec) -> Vec:
            x, y, z = v
            y, z = y * cxr - z * sxr, y * sxr + z * cxr
            x, z = x * cyr + z * syr, -x * syr + z * cyr
            x, y = x * czr - y * szr, x * szr + y * czr
            return (x, y, z)

        half = length / 2
        ring = [(math.cos(2 * math.pi * i / segments), math.sin(2 * math.pi * i / segments)) for i in range(segments)]
        base = len(mesh.positions)
        for cos, sin in ring:
            p0 = rot((radius * cos, -half, radius * sin))
            p1 = rot((radius * cos, half, radius * sin))
            rn = rot((cos, 0.0, sin))
            mesh.positions.extend(((cx + p0[0], cy + p0[1], cz + p0[2]), (cx + p1[0], cy + p1[1], cz + p1[2])))
            mesh.normals.extend((rn, rn))
        for i in range(segments):
            a, b = base + 2 * i, base + 2 * ((i + 1) % segments)
            mesh.indices.extend((a, a + 1, b + 1, a, b + 1, b))
        for sign in (-1.0, 1.0):
            ci = len(mesh.positions)
            pc = rot((0.0, sign * half, 0.0))
            rn = rot((0.0, sign, 0.0))
            mesh.positions.append((cx + pc[0], cy + pc[1], cz + pc[2]))
            mesh.normals.append(rn)
            for cos, sin in ring:
                pr = rot((radius * cos, sign * half, radius * sin))
                mesh.positions.append((cx + pr[0], cy + pr[1], cz + pr[2]))
                mesh.normals.append(rn)
            for i in range(segments):
                a, b = ci + 1 + i, ci + 1 + (i + 1) % segments
                mesh.indices.extend((ci, b, a) if sign > 0 else (ci, a, b))

    def rotated_box(
        self,
        material: str,
        centre: Vec,
        size: Vec,
        *,
        rx: float = 0.0,
        ry: float = 0.0,
        rz: float = 0.0,
    ) -> None:
        """A box rotated around its centre by Euler angles (radians, XYZ order)."""
        mesh = self._mesh(material)
        (cx, cy, cz), (sx, sy, sz) = centre, size
        hx, hy, hz = sx / 2, sy / 2, sz / 2
        cxr, sxr = math.cos(rx), math.sin(rx)
        cyr, syr = math.cos(ry), math.sin(ry)
        czr, szr = math.cos(rz), math.sin(rz)

        def rot(v: Vec) -> Vec:
            x, y, z = v
            y, z = y * cxr - z * sxr, y * sxr + z * cxr
            x, z = x * cyr + z * syr, -x * syr + z * cyr
            x, y = x * czr - y * szr, x * szr + y * czr
            return (x, y, z)

        local_faces = (
            ((0.0, 0.0, 1.0), ((-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz))),
            ((0.0, 0.0, -1.0), ((hx, -hy, -hz), (-hx, -hy, -hz), (-hx, hy, -hz), (hx, hy, -hz))),
            ((1.0, 0.0, 0.0), ((hx, -hy, hz), (hx, -hy, -hz), (hx, hy, -hz), (hx, hy, hz))),
            ((-1.0, 0.0, 0.0), ((-hx, -hy, -hz), (-hx, -hy, hz), (-hx, hy, hz), (-hx, hy, -hz))),
            ((0.0, 1.0, 0.0), ((-hx, hy, hz), (hx, hy, hz), (hx, hy, -hz), (-hx, hy, -hz))),
            ((0.0, -1.0, 0.0), ((-hx, -hy, -hz), (hx, -hy, -hz), (hx, -hy, hz), (-hx, -hy, hz))),
        )
        for normal, corners in local_faces:
            rn = rot(normal)
            base = len(mesh.positions)
            for corner in corners:
                rxv, ryv, rzv = rot(corner)
                mesh.positions.append((cx + rxv, cy + ryv, cz + rzv))
            mesh.normals.extend([rn] * 4)
            mesh.indices.extend((base, base + 1, base + 2, base, base + 2, base + 3))

    def cylinder(self, material: str, centre: Vec, radius: float, length: float, axis: str = "y", segments: int = 20):
        """A capped cylinder along ``axis`` ("x", "y" or "z")."""
        mesh = self._mesh(material)
        segments = self._segments(segments, radius)

        def orient(a: float, b: float, c: float) -> Vec:
            # (a, c) is the circle plane, b runs along the axis.
            local = {"y": (a, b, c), "x": (b, a, c), "z": (a, c, b)}[axis]
            return (centre[0] + local[0], centre[1] + local[1], centre[2] + local[2])

        def direction(a: float, b: float, c: float) -> Vec:
            return {"y": (a, b, c), "x": (b, a, c), "z": (a, c, b)}[axis]

        half = length / 2
        ring = [(math.cos(2 * math.pi * i / segments), math.sin(2 * math.pi * i / segments)) for i in range(segments)]
        # Sides, with smooth normals.
        base = len(mesh.positions)
        for cos, sin in ring:
            mesh.positions.extend(
                (orient(radius * cos, -half, radius * sin), orient(radius * cos, half, radius * sin))
            )
            mesh.normals.extend((direction(cos, 0, sin),) * 2)
        for i in range(segments):
            a, b = base + 2 * i, base + 2 * ((i + 1) % segments)
            mesh.indices.extend((a, a + 1, b + 1, a, b + 1, b))
        # Caps.
        for sign in (-1, 1):
            centre_index = len(mesh.positions)
            mesh.positions.append(orient(0, sign * half, 0))
            mesh.normals.append(direction(0, sign, 0))
            for cos, sin in ring:
                mesh.positions.append(orient(radius * cos, sign * half, radius * sin))
                mesh.normals.append(direction(0, sign, 0))
            for i in range(segments):
                a, b = centre_index + 1 + i, centre_index + 1 + (i + 1) % segments
                mesh.indices.extend((centre_index, b, a) if sign > 0 else (centre_index, a, b))

    def frustum(
        self,
        material: str,
        centre: Vec,
        r0: float,
        r1: float,
        length: float,
        *,
        axis: str = "y",
        segments: int = 24,
    ) -> None:
        """Capped tapered cylinder/cone along ``axis`` ('x', 'y', or 'z') with exact smooth slope normals."""
        mesh = self._mesh(material)
        segments = self._segments(segments, max(r0, r1))
        orient, direction = _axis_frame(centre, axis)
        half = length / 2
        inv = 1.0 / math.hypot(length, r0 - r1)
        nr, nb = length * inv, (r0 - r1) * inv
        ring = [(math.cos(2 * math.pi * i / segments), math.sin(2 * math.pi * i / segments)) for i in range(segments)]
        base = len(mesh.positions)
        for cos, sin in ring:
            mesh.positions.extend((orient(r0 * cos, r0 * sin, -half), orient(r1 * cos, r1 * sin, half)))
            mesh.normals.extend((direction(cos * nr, sin * nr, nb),) * 2)
        for i in range(segments):
            a, b = base + 2 * i, base + 2 * ((i + 1) % segments)
            mesh.indices.extend((a, b, b + 1, a, b + 1, a + 1))
        for sign, rad in ((-1.0, r0), (1.0, r1)):
            if rad <= 1e-6:
                continue
            ci = len(mesh.positions)
            nrm = direction(0.0, 0.0, sign)
            mesh.positions.append(orient(0.0, 0.0, sign * half))
            mesh.normals.append(nrm)
            for cos, sin in ring:
                mesh.positions.append(orient(rad * cos, rad * sin, sign * half))
                mesh.normals.append(nrm)
            for i in range(segments):
                a, b = ci + 1 + i, ci + 1 + (i + 1) % segments
                mesh.indices.extend((ci, a, b) if sign > 0 else (ci, b, a))

    def lathe(
        self,
        material: str,
        centre: Vec,
        profile: list[tuple[float, float]],
        *,
        axis: str = "z",
        segments: int = 48,
        crease_deg: float = 40.0,
    ) -> None:
        """Turn a side profile of (radius, distance along ``axis``) points into a smooth round part.

        The profile runs from the back to the front of the part with its outside on the left (radius growing as
        it moves away from the axis), as a turned knob or button would be drawn. Corners sharper than
        ``crease_deg`` stay crisp; gentler ones are smoothed. A point on the axis (radius 0) closes the part.
        """
        mesh = self._mesh(material)
        segments = self._segments(segments, max(r for r, _ in profile))
        orient, direction = _axis_frame(centre, axis)
        ring = [(math.cos(2 * math.pi * i / segments), math.sin(2 * math.pi * i / segments)) for i in range(segments)]

        def segment_normal(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
            dr, dz = b[0] - a[0], b[1] - a[1]
            length = math.hypot(dr, dz) or 1.0
            return dz / length, -dr / length

        normals = [segment_normal(profile[i], profile[i + 1]) for i in range(len(profile) - 1)]
        limit = math.cos(math.radians(crease_deg))

        def vertex_normal(point: int, seg: int) -> tuple[float, float]:
            own = normals[seg]
            other = seg - 1 if point == seg else seg + 1
            if not 0 <= other < len(normals):
                return own
            near = normals[other]
            if own[0] * near[0] + own[1] * near[1] < limit:
                return own
            nr, nz = own[0] + near[0], own[1] + near[1]
            length = math.hypot(nr, nz) or 1.0
            return nr / length, nz / length

        for seg in range(len(profile) - 1):
            (r0, z0), (r1, z1) = profile[seg], profile[seg + 1]
            n0, n1 = vertex_normal(seg, seg), vertex_normal(seg + 1, seg)
            base = len(mesh.positions)
            for cos, sin in ring:
                mesh.positions.extend((orient(r0 * cos, r0 * sin, z0), orient(r1 * cos, r1 * sin, z1)))
                mesh.normals.extend((direction(cos * n0[0], sin * n0[0], n0[1]), direction(cos * n1[0], sin * n1[0], n1[1])))
            for i in range(segments):
                a, b = base + 2 * i, base + 2 * ((i + 1) % segments)
                if r0 > 1e-7:
                    mesh.indices.extend((a, b, b + 1))
                if r1 > 1e-7:
                    mesh.indices.extend((a, b + 1, a + 1))

    def rotated_frustum(
        self,
        material: str,
        centre: Vec,
        r0: float,
        r1: float,
        length: float,
        *,
        rx: float = 0.0,
        ry: float = 0.0,
        rz: float = 0.0,
        segments: int = 24,
    ) -> None:
        """A Y-axis capped frustum/cone rotated around its centre by Euler angles (radians, XYZ order)."""
        mesh = self._mesh(material)
        segments = self._segments(segments, max(r0, r1))
        cx, cy, cz = centre
        cxr, sxr = math.cos(rx), math.sin(rx)
        cyr, syr = math.cos(ry), math.sin(ry)
        czr, szr = math.cos(rz), math.sin(rz)

        def rot(v: Vec) -> Vec:
            x, y, z = v
            y, z = y * cxr - z * sxr, y * sxr + z * cxr
            x, z = x * cyr + z * syr, -x * syr + z * cyr
            x, y = x * czr - y * szr, x * szr + y * czr
            return (x, y, z)

        half = length / 2
        inv = 1.0 / math.hypot(length, r0 - r1)
        nr, nb = length * inv, (r0 - r1) * inv
        ring = [(math.cos(2 * math.pi * i / segments), math.sin(2 * math.pi * i / segments)) for i in range(segments)]
        base = len(mesh.positions)
        for cos, sin in ring:
            p0 = rot((r0 * cos, -half, -r0 * sin))
            p1 = rot((r1 * cos, half, -r1 * sin))
            rn = rot((cos * nr, nb, -sin * nr))
            mesh.positions.extend(((cx + p0[0], cy + p0[1], cz + p0[2]), (cx + p1[0], cy + p1[1], cz + p1[2])))
            mesh.normals.extend((rn, rn))
        for i in range(segments):
            a, b = base + 2 * i, base + 2 * ((i + 1) % segments)
            mesh.indices.extend((a, b, b + 1, a, b + 1, a + 1))
        for sign, rad in ((-1.0, r0), (1.0, r1)):
            if rad <= 1e-6:
                continue
            ci = len(mesh.positions)
            pc = rot((0.0, sign * half, 0.0))
            rn = rot((0.0, sign, 0.0))
            mesh.positions.append((cx + pc[0], cy + pc[1], cz + pc[2]))
            mesh.normals.append(rn)
            for cos, sin in ring:
                pr = rot((rad * cos, sign * half, -rad * sin))
                mesh.positions.append((cx + pr[0], cy + pr[1], cz + pr[2]))
                mesh.normals.append(rn)
            for i in range(segments):
                a, b = ci + 1 + i, ci + 1 + (i + 1) % segments
                mesh.indices.extend((ci, a, b) if sign > 0 else (ci, b, a))

    def sphere(
        self,
        material: str,
        centre: Vec,
        radius: float,
        *,
        lat_segs: int = 10,
        lon_segs: int = 18,
    ) -> None:
        """Smooth UV sphere for ball tips, mushroom safety buttons, and status domes."""
        mesh = self._mesh(material)
        lon_segs = self._segments(lon_segs, radius)
        lat_segs = max(lat_segs, lon_segs // 2) if self.detail != "room" else lat_segs
        cx, cy, cz = centre
        base = len(mesh.positions)
        stride = lon_segs + 1
        for lat in range(lat_segs + 1):
            phi = math.pi * lat / lat_segs
            sp, cp = math.sin(phi), math.cos(phi)
            for lon in range(stride):
                theta = 2.0 * math.pi * lon / lon_segs
                nx, ny, nz = sp * math.cos(theta), cp, -sp * math.sin(theta)
                mesh.positions.append((cx + radius * nx, cy + radius * ny, cz + radius * nz))
                mesh.normals.append((nx, ny, nz))
        for lat in range(lat_segs):
            for lon in range(lon_segs):
                v00 = base + lat * stride + lon
                v01 = v00 + 1
                v10 = v00 + stride
                v11 = v10 + 1
                if lat > 0:
                    mesh.indices.extend((v00, v01, v11))
                if lat < lat_segs - 1:
                    mesh.indices.extend((v00, v11, v10))

    def tube(
        self,
        material: str,
        points: list[Vec],
        radius: float,
        *,
        segments: int = 12,
        capped: bool = True,
    ) -> None:
        """Sweep a smooth circular cross-section along a 3D polyline using twist-free parallel transport."""
        if len(points) < 2:
            return
        mesh = self._mesh(material)
        segments = self._segments(segments, radius)

        def sub(a: Vec, b: Vec) -> Vec:
            return (a[0] - b[0], a[1] - b[1], a[2] - b[2])

        def norm(v: Vec) -> Vec:
            mag = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
            return (v[0] / mag, v[1] / mag, v[2] / mag) if mag > 1e-9 else (0.0, 1.0, 0.0)

        def cross(a: Vec, b: Vec) -> Vec:
            return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])

        def dot(a: Vec, b: Vec) -> float:
            return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]

        n_pts = len(points)
        tangents: list[Vec] = []
        for i in range(n_pts):
            if i == 0:
                tangents.append(norm(sub(points[1], points[0])))
            elif i == n_pts - 1:
                tangents.append(norm(sub(points[-1], points[-2])))
            else:
                tangents.append(norm(sub(points[i + 1], points[i - 1])))

        t0 = tangents[0]
        ref: Vec = (0.0, 1.0, 0.0) if abs(t0[1]) < 0.9 else (1.0, 0.0, 0.0)
        u = norm(cross(ref, t0))
        v = cross(t0, u)
        frames: list[tuple[Vec, Vec]] = [(u, v)]
        for i in range(1, n_pts):
            ti = tangents[i]
            proj_d = dot(u, ti)
            u_cand = (u[0] - proj_d * ti[0], u[1] - proj_d * ti[1], u[2] - proj_d * ti[2])
            if math.sqrt(dot(u_cand, u_cand)) < 1e-6:
                ref_i: Vec = (0.0, 1.0, 0.0) if abs(ti[1]) < 0.9 else (1.0, 0.0, 0.0)
                u = norm(cross(ref_i, ti))
            else:
                u = norm(u_cand)
            v = cross(ti, u)
            frames.append((u, v))

        trig = [
            (math.cos(2.0 * math.pi * k / segments), math.sin(2.0 * math.pi * k / segments)) for k in range(segments)
        ]
        base = len(mesh.positions)
        for p, (fu, fv) in zip(points, frames, strict=True):
            for ca, sa in trig:
                nx = ca * fu[0] + sa * fv[0]
                ny = ca * fu[1] + sa * fv[1]
                nz = ca * fu[2] + sa * fv[2]
                mesh.positions.append((p[0] + radius * nx, p[1] + radius * ny, p[2] + radius * nz))
                mesh.normals.append((nx, ny, nz))
        for i in range(n_pts - 1):
            r0, r1 = base + i * segments, base + (i + 1) * segments
            for k in range(segments):
                kn = (k + 1) % segments
                mesh.indices.extend((r0 + k, r0 + kn, r1 + kn, r0 + k, r1 + kn, r1 + k))
        if capped:
            for end_idx, sign in ((0, -1.0), (n_pts - 1, 1.0)):
                p = points[end_idx]
                fu, fv = frames[end_idx]
                t = tangents[end_idx]
                nrm: Vec = (sign * t[0], sign * t[1], sign * t[2])
                ci = len(mesh.positions)
                mesh.positions.append(p)
                mesh.normals.append(nrm)
                for ca, sa in trig:
                    rx = ca * fu[0] + sa * fv[0]
                    ry = ca * fu[1] + sa * fv[1]
                    rz = ca * fu[2] + sa * fv[2]
                    mesh.positions.append((p[0] + radius * rx, p[1] + radius * ry, p[2] + radius * rz))
                    mesh.normals.append(nrm)
                for k in range(segments):
                    a, b = ci + 1 + k, ci + 1 + (k + 1) % segments
                    mesh.indices.extend((ci, a, b) if sign > 0 else (ci, b, a))

    def knurled_cylinder(
        self,
        material: str,
        centre: Vec,
        radius: float,
        length: float,
        *,
        axis: str = "z",
        flutes: int = 18,
        depth: float = 0.0009,
    ) -> None:
        """Machined fluted/knurled cylinder with crisp faceted ridges that catch directional specular highlights."""
        mesh = self._mesh(material)
        orient, direction = _axis_frame(centre, axis)
        half = length / 2
        n = flutes * 2
        pts = []
        for i in range(n):
            ang = 2.0 * math.pi * i / n
            r = radius if i % 2 == 0 else max(1e-5, radius - depth)
            pts.append((r * math.cos(ang), r * math.sin(ang)))
        # Crisp flat-faceted flute strips around the circumference.
        for i in range(n):
            u0, v0 = pts[i]
            u1, v1 = pts[(i + 1) % n]
            du, dv = u1 - u0, v1 - v0
            inv = 1.0 / math.hypot(du, dv)
            nrm = direction(dv * inv, -du * inv, 0.0)
            base = len(mesh.positions)
            mesh.positions.extend(
                (orient(u0, v0, -half), orient(u1, v1, -half), orient(u1, v1, half), orient(u0, v0, half))
            )
            mesh.normals.extend((nrm, nrm, nrm, nrm))
            mesh.indices.extend((base, base + 1, base + 2, base, base + 2, base + 3))
        for sign in (-1.0, 1.0):
            ci = len(mesh.positions)
            nrm = direction(0.0, 0.0, sign)
            mesh.positions.append(orient(0.0, 0.0, sign * half))
            mesh.normals.append(nrm)
            for u, v in pts:
                mesh.positions.append(orient(u, v, sign * half))
                mesh.normals.append(nrm)
            for i in range(n):
                a, b = ci + 1 + i, ci + 1 + (i + 1) % n
                mesh.indices.extend((ci, a, b) if sign > 0 else (ci, b, a))

    def glb(self, name: str) -> bytes:
        gltf: dict[str, Any] = {
            "asset": {"version": "2.0", "generator": "LabMango reference models"},
            "scene": 0,
            "scenes": [{"name": name, "nodes": [0]}],
            "nodes": [{"name": name, "mesh": 0}],
            "meshes": [{"name": name, "primitives": []}],
            "materials": [],
            "accessors": [],
            "bufferViews": [],
            "buffers": [],
        }
        blob = bytearray()
        material_indices: dict[str, int] = {}
        # The close-up level gives plain materials a tiling finish (see ``surface_maps``); the room level
        # writes exactly what it always did.
        surfaced = self.detail == "detail"
        surface_textures: dict[str, tuple[int, int]] = {}

        def view(data: bytes, target: int | None = None) -> int:
            offset = len(blob)
            blob.extend(data)
            blob.extend(b"\0" * (-len(data) % 4))
            bv: dict[str, Any] = {"buffer": 0, "byteOffset": offset, "byteLength": len(data)}
            if target is not None:
                bv["target"] = target
            gltf["bufferViews"].append(bv)
            return len(gltf["bufferViews"]) - 1

        def ensure_samplers() -> None:
            if "samplers" not in gltf:
                gltf["samplers"] = [{"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071}]
                gltf["images"] = []
                gltf["textures"] = []
            if surfaced and len(gltf["samplers"]) == 1:
                # Surface maps tile: repeat, with mipmaps.
                gltf["samplers"].append({"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497})

        def surface_texture(kind: str) -> tuple[int, int]:
            existing = surface_textures.get(kind)
            if existing is not None:
                return existing
            ensure_samplers()
            indices = []
            for suffix, png in zip(("normal", "orm"), surface_maps.surface_maps(kind), strict=True):
                gltf["images"].append({"bufferView": view(png), "mimeType": "image/png", "name": f"{kind}_{suffix}"})
                gltf["textures"].append({"sampler": 1, "source": len(gltf["images"]) - 1})
                indices.append(len(gltf["textures"]) - 1)
            surface_textures[kind] = (indices[0], indices[1])
            return surface_textures[kind]

        def bounds(pick: Callable[..., float], positions: list[Vec]) -> list[float]:
            if not surfaced and not name.startswith("vector-vn") and name not in EXACT_ROOM_BOUNDS:
                # Preserve legacy rounding until each family is deliberately re-pinned.
                return [round(pick(p[k] for p in positions), 6) for k in range(3)]
            # The exact float32 values stored, as the glTF validator requires.
            return [_float32(pick(p[k] for p in positions)) for k in range(3)]

        def surface_of(material: str) -> str | None:
            return surface_maps.SURFACE_OF_MATERIAL.get(material) if surfaced else None

        def ensure_material(material: str) -> int:
            existing = material_indices.get(material)
            if existing is not None:
                return existing
            colour, metallic, roughness, emissive = MATERIALS[material]
            pbr: dict[str, Any] = {
                "baseColorFactor": list(colour),
                "metallicFactor": metallic,
                "roughnessFactor": roughness,
            }
            maps: dict[str, Any] = {}
            kind = surface_of(material)
            if kind is not None:
                normal_tex, orm_tex = surface_texture(kind)
                pbr["metallicRoughnessTexture"] = {"index": orm_tex}
                maps = {"normalTexture": {"index": normal_tex}, "occlusionTexture": {"index": orm_tex}}
            idx = len(gltf["materials"])
            gltf["materials"].append(
                {
                    "name": material,
                    "pbrMetallicRoughness": pbr,
                    **maps,
                    **({"emissiveFactor": list(emissive)} if any(emissive) else {}),
                    **({"alphaMode": "BLEND"} if colour[3] < 1 else {}),
                }
            )
            material_indices[material] = idx
            return idx

        def emit_builder(builder: Builder, mesh_idx: int) -> None:
            for material in sorted(builder.meshes):
                mesh = builder.meshes[material]
                mat_idx = ensure_material(material)
                accessors = gltf["accessors"]
                positions = view(b"".join(struct.pack("<3f", *p) for p in mesh.positions), 34962)
                normals = view(b"".join(struct.pack("<3f", *n) for n in mesh.normals), 34962)
                indices = view(struct.pack(f"<{len(mesh.indices)}I", *mesh.indices), 34963)
                accessors.append(
                    {
                        "bufferView": positions,
                        "componentType": 5126,
                        "count": len(mesh.positions),
                        "type": "VEC3",
                        "min": bounds(min, mesh.positions),
                        "max": bounds(max, mesh.positions),
                    }
                )
                accessors.append(
                    {"bufferView": normals, "componentType": 5126, "count": len(mesh.normals), "type": "VEC3"}
                )
                accessors.append(
                    {"bufferView": indices, "componentType": 5125, "count": len(mesh.indices), "type": "SCALAR"}
                )
                attributes = {"POSITION": len(accessors) - 3, "NORMAL": len(accessors) - 2}
                kind = surface_of(material)
                if kind is not None:
                    tile = surface_maps.SURFACES[kind].tile_m
                    uvs = [
                        surface_maps.planar_uv(p, n, tile) for p, n in zip(mesh.positions, mesh.normals, strict=True)
                    ]
                    uv_view = view(b"".join(struct.pack("<2f", *uv) for uv in uvs), 34962)
                    accessors.append({"bufferView": uv_view, "componentType": 5126, "count": len(uvs), "type": "VEC2"})
                    attributes["TEXCOORD_0"] = len(accessors) - 1
                    tangents = [surface_maps.planar_tangent(n) for n in mesh.normals]
                    tangent_view = view(b"".join(struct.pack("<4f", *t) for t in tangents), 34962)
                    accessors.append(
                        {"bufferView": tangent_view, "componentType": 5126, "count": len(tangents), "type": "VEC4"}
                    )
                    attributes["TANGENT"] = len(accessors) - 1
                gltf["meshes"][mesh_idx]["primitives"].append(
                    {
                        "attributes": attributes,
                        "indices": len(accessors) - (3 if kind is not None else 1),
                        "material": mat_idx,
                    }
                )

            if builder.textured:
                ensure_samplers()
                for tex_name in sorted(builder.textured):
                    tm = builder.textured[tex_name]
                    img_bv = view(tm.png_bytes)
                    img_idx = len(gltf["images"])
                    gltf["images"].append({"bufferView": img_bv, "mimeType": "image/png", "name": tex_name})
                    tex_idx = len(gltf["textures"])
                    gltf["textures"].append({"sampler": 0, "source": img_idx})
                    mat_def: dict[str, Any] = {
                        "name": f"tex_{tex_name}",
                        "pbrMetallicRoughness": {
                            "baseColorFactor": [1.0, 1.0, 1.0, 1.0],
                            "baseColorTexture": {"index": tex_idx},
                            "metallicFactor": tm.metallic,
                            "roughnessFactor": tm.roughness,
                        },
                    }
                    if tm.emissive > 0.0:
                        mat_def["emissiveTexture"] = {"index": tex_idx}
                        mat_def["emissiveFactor"] = [tm.emissive, tm.emissive, tm.emissive]
                    gltf["materials"].append(mat_def)
                    accessors = gltf["accessors"]
                    pos_bv = view(b"".join(struct.pack("<3f", *p) for p in tm.positions), 34962)
                    nrm_bv = view(b"".join(struct.pack("<3f", *n) for n in tm.normals), 34962)
                    uv_bv = view(b"".join(struct.pack("<2f", *uv) for uv in tm.uvs), 34962)
                    idx_bv = view(struct.pack(f"<{len(tm.indices)}I", *tm.indices), 34963)
                    accessors.append(
                        {
                            "bufferView": pos_bv,
                            "componentType": 5126,
                            "count": len(tm.positions),
                            "type": "VEC3",
                            "min": bounds(min, tm.positions),
                            "max": bounds(max, tm.positions),
                        }
                    )
                    accessors.append(
                        {"bufferView": nrm_bv, "componentType": 5126, "count": len(tm.normals), "type": "VEC3"}
                    )
                    accessors.append(
                        {"bufferView": uv_bv, "componentType": 5126, "count": len(tm.uvs), "type": "VEC2"}
                    )
                    accessors.append(
                        {"bufferView": idx_bv, "componentType": 5125, "count": len(tm.indices), "type": "SCALAR"}
                    )
                    gltf["meshes"][mesh_idx]["primitives"].append(
                        {
                            "attributes": {
                                "POSITION": len(accessors) - 4,
                                "NORMAL": len(accessors) - 3,
                                "TEXCOORD_0": len(accessors) - 2,
                            },
                            "indices": len(accessors) - 1,
                            "material": len(gltf["materials"]) - 1,
                        }
                    )

        emit_builder(self, 0)
        def emit_parts(owner: Builder, owner_idx: int) -> None:
            child_indices: list[int] = []
            for part_name, pivot, child in owner.parts:
                mesh_idx = len(gltf["meshes"])
                gltf["meshes"].append({"name": part_name, "primitives": []})
                emit_builder(child, mesh_idx)
                node_entry: dict[str, Any] = {"name": part_name, "mesh": mesh_idx}
                if any(abs(v) > 1e-9 for v in pivot):
                    node_entry["translation"] = [round(v, 6) for v in pivot]
                if child.rest_rotation_deg is not None:
                    node_entry["rotation"] = _quaternion_xyz(child.rest_rotation_deg)
                node_idx = len(gltf["nodes"])
                gltf["nodes"].append(node_entry)
                child_indices.append(node_idx)
                if child.parts:
                    emit_parts(child, node_idx)
            gltf["nodes"][owner_idx]["children"] = child_indices

        if self.parts:
            emit_parts(self, 0)

        extras = dict(self.extras)
        if self.storage_spec is not None:
            known_nodes = {node["name"] for node in gltf["nodes"] if "name" in node}
            extras["labmango_storage"] = validate_storage_spec(self.storage_spec, known_nodes=known_nodes)
        if extras:
            gltf["asset"]["extras"] = extras

        gltf["buffers"].append({"byteLength": len(blob)})
        payload = json.dumps(gltf, separators=(",", ":"), sort_keys=True).encode()
        payload += b" " * (-len(payload) % 4)
        total = 12 + 8 + len(payload) + 8 + len(blob)
        return (
            struct.pack("<4sII", b"glTF", 2, total)
            + struct.pack("<II", len(payload), 0x4E4F534A)
            + payload
            + struct.pack("<II", len(blob), 0x004E4942)
            + bytes(blob)
        )


def _hollow_carcass(
    b: Builder,
    material: str,
    w: float,
    h_body: float,
    d: float,
    y_bottom: float,
    *,
    wall: float = 0.022,
    back: float = 0.020,
    bottom: float = 0.020,
    top: float = 0.022,
) -> None:
    """Build a 5-sided open-front cabinet shell (+Z open) with non-overlapping walls."""
    cy = y_bottom + h_body / 2
    inner_w = w - 2 * wall
    inner_d = d - back
    z_inner = back / 2
    b.box(material, (-w / 2 + wall / 2, cy, 0.0), (wall, h_body, d))
    b.box(material, (w / 2 - wall / 2, cy, 0.0), (wall, h_body, d))
    b.box(material, (0.0, cy, -d / 2 + back / 2), (inner_w, h_body, back))
    b.box(material, (0.0, y_bottom + bottom / 2, z_inner), (inner_w, bottom, inner_d))
    b.box(material, (0.0, y_bottom + h_body - top / 2, z_inner), (inner_w, top, inner_d))


def _drawer_tray(
    part: Builder,
    *,
    tray_w: float,
    tray_d: float,
    tray_z: float,
    side_h: float,
    bottom_t: float = 0.010,
    wall_t: float = 0.010,
    tray_mat: str = "steel",
    liner_mat: str | None = "esd_mat",
) -> float:
    """Build a 4-walled open-top pull-out drawer tray in local coordinates (y = 0 at tray bottom).

    Returns the usable interior floor surface height in local metres.
    """
    part.box(tray_mat, (0.0, bottom_t / 2, tray_z), (tray_w, bottom_t, tray_d))
    surface_y = bottom_t
    if liner_mat is not None:
        liner_t = 0.002
        part.box(
            liner_mat,
            (0.0, bottom_t + liner_t / 2, tray_z),
            (tray_w - 2 * wall_t - 0.004, liner_t, tray_d - 2 * wall_t - 0.004),
        )
        surface_y = bottom_t + liner_t
    side_cy = bottom_t + side_h / 2
    for sx in (-1, 1):
        part.box(tray_mat, (sx * (tray_w / 2 - wall_t / 2), side_cy, tray_z), (wall_t, side_h, tray_d))
        # Telescopic ball-bearing drawer slide bar along each exterior flank.
        part.box(
            "aluminum_brushed",
            (sx * (tray_w / 2 + 0.005), bottom_t + min(0.028, side_h * 0.45), tray_z - 0.01),
            (0.008, 0.022, tray_d - 0.04),
        )
    part.box(tray_mat, (0.0, side_cy, tray_z - tray_d / 2 + wall_t / 2), (tray_w - 2 * wall_t, side_h, wall_t))
    return round(surface_y, 6)


# --- Models ------------------------------------------------------------------------------------------------


U_PITCH = 0.04445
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


# --- Lab furniture components ------------------------------------------------------------------------------


def esd_corner_bench() -> Builder:
    """1800 × 1650 × 1400 mm L-shaped ESD electronics workstation, worktop at 900 mm."""
    b = Builder()
    w, d, top = 1.80, 1.40, 0.90
    main_d = 0.78
    wing_w = 0.72
    # Main bench along back (-z) + right return wing (+x, +z).
    back_z = -d / 2 + main_d / 2
    wing_x = w / 2 - wing_w / 2
    wing_z = d / 2 - (d - main_d) / 2
    # Steel legs with rubber leveling feet.
    leg_coords = (
        (-w / 2 + 0.05, -d / 2 + 0.05),
        (-w / 2 + 0.05, -d / 2 + main_d - 0.05),
        (w / 2 - 0.05, -d / 2 + 0.05),
        (w / 2 - wing_w + 0.05, d / 2 - 0.05),
        (w / 2 - 0.05, d / 2 - 0.05),
    )
    for lx, lz in leg_coords:
        b.cylinder("rubber", (lx, 0.01, lz), 0.028, 0.02)
        b.box("light_grey", (lx, (top - 0.04) / 2, lz), (0.05, top - 0.04, 0.05))
    # Worktop surfaces (L-shape) and grounded ESD mats.
    b.box("worktop", (0, top - 0.02, back_z), (w, 0.04, main_d))
    b.box("worktop", (wing_x, top - 0.02, wing_z), (wing_w, 0.04, d - main_d))
    b.box("esd_mat", (0, top + 0.002, back_z + 0.02), (w - 0.08, 0.004, main_d - 0.12))
    b.box("esd_mat", (wing_x, top + 0.002, wing_z), (wing_w - 0.08, 0.004, d - main_d - 0.06))
    b.box("led_green", (-w / 2 + 0.12, top + 0.006, -d / 2 + main_d - 0.05), (0.032, 0.006, 0.02))
    # Under-desk 3-drawer pedestal on the right wing.
    _pedestal(b, wing_x, 0.646, 0.05, 0.44, 0.81, 0.50)
    # Rear upright frame, perforated tool pegboard, upper shelf, power strip, and LED task bar.
    for ux in (-w / 2 + 0.05, 0.0, w / 2 - 0.05):
        b.box("light_grey", (ux, top + 0.375, -d / 2 + 0.04), (0.045, 0.75, 0.045))
    b.box("steel", (0, top + 0.34, -d / 2 + 0.05), (w - 0.14, 0.34, 0.018))  # tool pegboard
    b.box("steel", (0, top + 0.56, -d / 2 + 0.18), (w - 0.08, 0.024, 0.30))  # upper shelf
    b.box("led_white", (0, top + 0.72, -d / 2 + 0.26), (w - 0.26, 0.018, 0.038))
    b.box("light_grey", (0, top + 0.74, -d / 2 + 0.15), (w, 0.035, 0.28))  # overhead hood bar
    b.box("panel", (0, top + 0.10, -d / 2 + 0.06), (w - 0.18, 0.065, 0.045))
    for i in range(8):
        b.box("socket", (-0.70 + i * 0.20, top + 0.10, -d / 2 + 0.085), (0.052, 0.04, 0.004))
    if b.detail == "detail":
        _bench_outlets(b, top + 0.10, -d / 2 + 0.087)
        _equipment_plate(b, "ESD WORKSTATION", (-0.66, top - 0.02, back_z + main_d / 2))
        for row in range(6):
            for column in range(31):
                b.cylinder(
                    "cavity", ((column - 15) * 0.051, 1.114 + row * 0.05, -0.6408), 0.004, 0.0004, "z", segments=8
                )
    return b


def mobile_lab_cart() -> Builder:
    """900 × 980 × 600 mm rolling 3-tier ESD instrument trolley, top tray at 860 mm."""
    x: float
    z: float
    b = Builder()
    w, h, d = 0.90, 0.98, 0.60
    tray_y = (0.16, 0.51, 0.86)
    # 4 swivel casters standing on y = 0.
    for x in (-1, 1):
        for z in (-1, 1):
            cx, cz = x * (w / 2 - 0.06), z * (d / 2 - 0.06)
            b.cylinder("rubber", (cx, 0.04, cz), 0.04, 0.028, axis="x")
            b.box("steel", (cx, 0.09, cz), (0.032, 0.05, 0.032))
            b.cylinder("chrome", (cx, 0.50, cz), 0.018, 0.78)
    # Three lipped steel trays + ESD mat on top work surface.
    for y in tray_y:
        b.box("light_grey", (0, y, 0), (w - 0.04, 0.024, d - 0.04))
        b.box("steel", (0, y + 0.02, -d / 2 + 0.025), (w - 0.04, 0.03, 0.012))
        b.box("steel", (0, y + 0.02, d / 2 - 0.025), (w - 0.04, 0.03, 0.012))
    b.box("esd_mat", (0, 0.875, 0), (w - 0.08, 0.006, d - 0.08))
    # Push handle on +X end (rising to h = 0.98).
    for hz in (-d / 2 + 0.06, d / 2 - 0.06):
        b.cylinder("chrome", (w / 2 - 0.06, 0.92, hz), 0.016, 0.12)
    b.cylinder("chrome", (w / 2 - 0.06, h - 0.016, 0), 0.016, d - 0.10, axis="z")
    # Side-mounted 6-outlet power strip.
    b.box("panel", (-w / 2 + 0.015, 0.72, 0), (0.035, 0.06, d - 0.14))
    for i in range(5):
        b.box("socket", (-w / 2 - 0.004, 0.72, -0.18 + i * 0.09), (0.004, 0.032, 0.042))
    if b.detail == "detail":
        _equipment_plate(b, "ESD TROLLEY", (0, 0.88, d / 2 - 0.019))
        for x in (-0.39, 0.39):
            for z in (-0.24, 0.24):
                for side in (-1, 1):
                    b.cylinder("chrome", (x + side * 0.016, 0.04, z), 0.017, 0.004, "x")
                    b.beveled_box("steel", (x + side * 0.020, 0.065, z), (0.004, 0.074, 0.023), 0.001)
                    _flush_screw(b, (x + side * 0.022, 0.04, z), axis="x", sign=side, radius=0.006)
                b.beveled_box("rubber", (x, 0.087, z + 0.017), (0.028, 0.008, 0.045), 0.002)
        for y in tray_y:
            for x in (-0.39, 0.39):
                for z in (-0.24, 0.24):
                    b.rounded_collar(
                        "aluminum_brushed",
                        (x, y - 0.019, z),
                        (0.042, 0.014, 0.042),
                        0.004,
                        0.020,
                        axis="y",
                        corner_segs=4,
                    )
                    _flush_screw(b, (x, y - 0.019, z + 0.021), radius=0.003)
    return b


def fume_hood() -> Builder:
    """1520 × 2150 × 896 mm laboratory hood with a vertically sliding sash (typical class)."""
    b = Builder()
    w, h, d = 1.50, 2.15, 0.85
    deck_y = 0.90
    # Base chemical/filter storage cabinet.
    b.box("rubber", (0, 0.04, 0), (w - 0.04, 0.08, d - 0.06))
    _hollow_carcass(b, "light_grey", w, 0.7975, d, 0.08)
    doors = ["door_left", "door_right"]
    for side, name in zip((-1, 1), doors, strict=True):
        leaf = b.part(name, (side * 0.738, 0.48, 0.437))
        leaf.beveled_box("white_enclosure", (-side * 0.368, 0, 0), (0.736, 0.78, 0.02), 0.003)
        leaf.box("chrome", (-side * 0.683, 0.08, 0.016), (0.016, 0.18, 0.016))
        if b.detail == "detail":
            for sy in (-1, 1):
                _cabinet_hinge(leaf, sy * 0.30, -side, 0.02)
            _cam_lock(leaf, -side * 0.705, -0.06, 0.01)
    # Chemical-resistant dark phenolic work deck.
    b.box("frame", (0, deck_y, 0), (w + 0.02, 0.045, d + 0.02))
    # Upper hood enclosure (left, right, back, top plenum).
    wall_h = 1.05
    for side in (-1, 1):
        b.box("white_enclosure", (side * (w / 2 - 0.04), deck_y + wall_h / 2 + 0.02, 0), (0.08, wall_h, d))
    b.box("light_grey", (0, deck_y + wall_h / 2 + 0.02, -d / 2 + 0.04), (w - 0.14, wall_h, 0.08))
    b.box("white_enclosure", (0, h - 0.18, 0), (w, 0.20, d))
    # Vertical sash rides in front of the baffles, stopping below the plenum.
    sash = b.part("sash", (0, 0.958, 0.396))
    sash.box("cabinet_glazing", (0, 0.31, 0), (1.30, 0.62, 0.012))
    sash.beveled_box("chrome", (0, 0.005, 0.008), (1.306, 0.026, 0.032), 0.003)
    sash.box("frame", (0, 0.62, 0), (1.306, 0.016, 0.016))
    for side in (-1, 1):
        b.box("frame", (side * 0.663, 1.39, 0.396), (0.014, 0.94, 0.032))
        sash.box("steel", (side * 0.653, 0.31, 0), (0.006, 0.60, 0.018))
    b.beveled_box("steel", (0, 0.933, 0.412), (1.33, 0.021, 0.046), 0.008)
    if b.detail == "detail":
        for y in (1.11, 1.43, 1.75):
            b.beveled_box("powder_white", (0, y, -0.273), (1.33, 0.284, 0.014), 0.003)
            for sx in (-1, 1):
                b.box("steel", (sx * 0.58, y, -0.3125), (0.025, 0.26, 0.065))
                _chassis_screws(b, [(sx * 0.58, y + dy, -0.266) for dy in (-0.105, 0.105)])
        for x in (-0.71, 0.71):
            for i, mat in enumerate(("accent", "yellow_terminal", "red_terminal")):
                y = 1.08 + i * 0.14
                b.cylinder("chrome", (x, y, 0.431), 0.028, 0.012, "z")
                b.cylinder(mat, (x, y, 0.448), 0.022, 0.022, "z")
                b.box("socket", (x, y + 0.01, 0.460), (0.003, 0.014, 0.002))
            b.box("panel", (x, 1.706, 0.426), (0.064, 0.16, 0.002))
            for i in range(12):
                b.rounded_box("cavity", (x, 1.64 + i * 0.012, 0.428), (0.052, 0.005, 0.002), 0.002, corner_segs=2)
        for x in (-0.58, 0.58):
            b.tube(
                "chrome",
                [(x, 0.9225, -0.20), (x, 1.19, -0.20), (x, 1.23, -0.16), (x, 1.23, -0.05), (x, 1.20, -0.05)],
                0.008,
            )
        for i in range(30):
            b.box("cavity", (-0.58 + i * 0.04, 0.937, 0.435), (0.025, 0.003, 0.001))
    b.storage_spec = {
        "schema_version": 2,
        "compartments": [
            _storage_space("base", "Base cabinet", "locker", (0, 0.10, 0.01), (1440, 750, 810), *doors),
            _storage_space("work_area", "Extraction deck", "shelf", (0, 0.9225, 0.05), (1080, 380, 610)),
        ],
        "actuators": [
            _storage_hinge("door_left", -105, "base"),
            _storage_hinge("door_right", 105, "base"),
            {"node": "sash", "kind": "slide", "axis": "y", "travel_m": 0.28, "exclusive": False},
        ],
    }
    # Internal overhead task lighting & digital face-velocity airflow monitor.
    b.box("led_white", (0, deck_y + wall_h - 0.02, 0.05), (w - 0.32, 0.018, 0.08))
    b.beveled_box("bezel_dark", (w / 2 - 0.26, h - 0.18, d / 2 + 0.008), (0.30, 0.105, 0.014), bevel=0.003)
    b.decal(
        "fume_monitor",
        textures.tex_fume_hood_monitor(),
        (w / 2 - 0.26, h - 0.18, d / 2 + 0.016),
        0.27,
        0.092,
        face="+z",
        metallic=0.05,
        roughness=0.28,
        emissive=0.45,
    )
    # Top circular exhaust duct collar.
    b.cylinder("steel", (0, h - 0.04, -0.05), 0.14, 0.08)
    return b


def safety_cabinet() -> Builder:
    """1100 × 1650 × 500 mm OSHA/EN flammable & Li-ion battery safety cabinet with hinged doors and 4 shelves."""
    b = Builder()
    w, h, d = 1.10, 1.65, 0.50
    feet_h = 0.030
    wall, back, bottom, top = 0.032, 0.028, 0.060, 0.032
    # Leveling feet + hollow fire-rated double-wall yellow carcass with bottom spill sump.
    for x in (-1, 1):
        for z in (-1, 1):
            b.cylinder("rubber", (x * (w / 2 - 0.05), feet_h / 2, z * (d / 2 - 0.05)), 0.025, feet_h)
    _hollow_carcass(b, "fluke_yellow", w, h - feet_h, d, feet_h, wall=wall, back=back, bottom=bottom, top=top)
    inner_w = w - 2 * wall  # 1.036 m
    shelf_d = 0.432
    shelf_z = 0.008
    # 3 galvanized steel spill-catcher shelves above the bottom sump deck (y = 0.090).
    for sy in (0.470, 0.850, 1.230):
        b.box("steel", (0.0, sy, shelf_z), (inner_w - 0.008, 0.018, shelf_d))
    # Side flame-arrester vent bungs.
    for side in (-1, 1):
        b.cylinder("steel", (side * (w / 2 + 0.01), 0.35, 0.0), 0.032, 0.02, axis="x")
        b.cylinder("steel", (side * (w / 2 + 0.01), h - 0.30, 0.0), 0.032, 0.02, axis="x")

    b.box("fluke_yellow", (0, 0.116, 0.242), (inner_w, 0.052, 0.016))
    if b.detail == "detail":
        for sx in (-1, 1):
            for y in (0.35, h - 0.30):
                for i in range(-4, 5):
                    b.box("cavity", (sx * 0.5701, y + i * 0.005, 0), (0.0002, 0.003, 0.048 - abs(i) * 0.003))
            b.cylinder("copper", (sx * 0.555, 0.174, 0.17), 0.013, 0.01, "x")
            b.cylinder("steel", (sx * 0.563, 0.174, 0.17), 0.009, 0.006, "x", segments=6)
        for y in (0.470, 0.850, 1.230):
            for i in range(26):
                b.cylinder("cavity", (-0.475 + 0.038 * i, y + 0.0092, 0.208), 0.004, 0.0004, segments=8)

    # 2 hinged doors pivoted at outer vertical edges.
    door_w = w / 2 - 0.022  # 0.528 m
    door_h = h - 0.12
    door_t = 0.024
    door_cy = h / 2 + 0.02
    hinge_z = d / 2 + door_t / 2
    placard_png = textures.tex_safety_placard()
    for side, name in ((-1, "door_left"), (1, "door_right")):
        hinge_x = side * (w / 2 - 0.018)
        sign = -side
        dp = b.part(name, pivot=(hinge_x, door_cy, hinge_z))
        dp.beveled_box("fluke_yellow", (sign * door_w / 2, 0.0, 0.0), (door_w, door_h, door_t), bevel=0.004)
        dp.decal(
            f"safety_placard_{name}",
            placard_png,
            (sign * door_w / 2, h * 0.68 - door_cy, door_t / 2 + 0.0015),
            0.34,
            0.146,
            face="+z",
            metallic=0.04,
            roughness=0.42,
        )
        if side == 1:
            dp.beveled_box(
                "chrome",
                (sign * (door_w - 0.055), h * 0.50 - door_cy, door_t / 2 + 0.010),
                (0.026, 0.15, 0.022),
                bevel=0.003,
            )

        if b.detail == "detail":
            for y in (-0.66, 0.0, 0.66):
                _cabinet_hinge(dp, y, sign, door_t)
                # Return spring winds about the vertical pin.
                for turn in range(8):
                    dp.cylinder("chrome", (0, y + 0.043 + turn * 0.003, 0), 0.008, 0.002, segments=12)
            if side == 1:
                _cam_lock(dp, -0.473, -0.15, 0.012)
                dp.cylinder("steel", (-0.473, 0, -0.021), 0.006, door_h - 0.008)
                for y in (-0.70, 0, 0.70):
                    dp.box("panel", (-0.473, y, -0.016), (0.042, 0.026, 0.008))

    doors = ["door_left", "door_right"]
    levels = (
        ("shelf_1", "Shelf 1 (Sump deck)", 0.090, 365),
        ("shelf_2", "Shelf 2", 0.479, 360),
        ("shelf_3", "Shelf 3", 0.859, 360),
        ("shelf_4", "Shelf 4 (Top)", 1.239, 370),
    )
    b.storage_spec = {
        "schema_version": STORAGE_SPEC_SCHEMA_VERSION,
        "compartments": [
            {
                "id": cid,
                "label": label,
                "kind": "shelf",
                "width_mm": 1010,
                "depth_mm": 420,
                "height_mm": clear_h,
                "attach_to_node": None,
                "surface_origin_m": [0.0, top_y, shelf_z],
                "door_nodes": doors,
            }
            for cid, label, top_y, clear_h in levels
        ],
        "actuators": [
            {
                "node": "door_left",
                "kind": "hinge",
                "axis": "y",
                "open_angle_deg": -105.0,
                "covers_compartments": ["shelf_1", "shelf_2", "shelf_3", "shelf_4"],
            },
            {
                "node": "door_right",
                "kind": "hinge",
                "axis": "y",
                "open_angle_deg": 105.0,
                "covers_compartments": ["shelf_1", "shelf_2", "shelf_3", "shelf_4"],
            },
        ],
    }
    return b


def lab_chair() -> Builder:
    """620 × 1050 × 620 mm ESD ergonomic lab stool/chair on 5-star caster base."""
    b = Builder()
    # 5-star base spokes and casters standing on y = 0.
    for i in range(5):
        angle = 2 * math.pi * i / 5
        rx, rz = math.cos(angle) * 0.27, math.sin(angle) * 0.27
        for side in (-1, 1):
            b.cylinder("rubber", (rx + side * 0.012, 0.024, rz), 0.024, 0.013, axis="x", segments=16)
            b.cylinder("steel", (rx + side * 0.020, 0.024, rz), 0.012, 0.003, "x")
            if b.detail == "detail":
                _flush_screw(b, (rx + side * 0.02114, 0.024, rz), axis="x", sign=side, radius=0.003)
        b.box("frame", (rx, 0.041, rz), (0.011, 0.045, 0.019))
        b.rotated_box("frame", (rx / 2, 0.068, rz / 2), (0.28, 0.026, 0.032), ry=-angle)
    # Pneumatic chrome cylinder and circular footring (approximated with 10 segments).
    b.cylinder("chrome", (0, 0.34, 0), 0.026, 0.52)
    b.cylinder("frame", (0, 0.16, 0), 0.042, 0.18)
    for i in range(10):
        angle = 2 * math.pi * i / 10
        fx, fz = math.cos(angle) * 0.20, math.sin(angle) * 0.20
        b.rotated_box("chrome", (fx, 0.25, fz), (0.13, 0.016, 0.016), ry=-angle + math.pi / 2)
    for i in range(5):
        angle = 2 * math.pi * i / 5
        b.rotated_box(
            "chrome", (math.cos(angle) * 0.10, 0.25, math.sin(angle) * 0.10), (0.20, 0.012, 0.012), ry=-angle
        )
    # Contoured ESD seat cushion + armrests.
    b.box("frame", (0, 0.59, 0), (0.36, 0.03, 0.34))
    b.box("panel", (0, 0.635, 0.01), (0.46, 0.065, 0.44))
    for side in (-1, 1):
        b.box("frame", (side * 0.24, 0.72, 0.0), (0.024, 0.18, 0.03))
        b.box("rubber", (side * 0.25, 0.81, 0.02), (0.055, 0.024, 0.24))
    # Backrest spine and slightly angled ESD lumbar pad.
    b.box("frame", (0, 0.74, -0.21), (0.06, 0.28, 0.028))
    b.rotated_box("panel", (0, 0.90, -0.21), (0.42, 0.30, 0.05), rx=-0.10)
    if b.detail == "detail":
        _equipment_plate(b, "ESD SEATING", (0, 0.59, 0.17), 0.094)
        b.cylinder("chrome", (0.142, 0.558, 0.08), 0.005, 0.138, "x")
        b.box("steel", (0.083, 0.566, 0.08), (0.024, 0.018, 0.022))
        b.rounded_box("rubber", (0.205, 0.558, 0.08), (0.045, 0.018, 0.056), 0.008, axis="y")
    return b


def component_drawer_cabinet() -> Builder:
    """950 × 1450 × 580 mm 7-drawer heavy-duty ESD SMD/component storage cabinet with pull-out trays."""
    b = Builder()
    w, h, d = 0.95, 1.45, 0.58
    plinth_h = 0.07
    wall, back, bottom, top = 0.024, 0.022, 0.020, 0.024
    b.box("rubber", (0.0, plinth_h / 2, 0.0), (w - 0.04, plinth_h, d - 0.04))
    _hollow_carcass(b, "frame", w, h - plinth_h, d, plinth_h, wall=wall, back=back, bottom=bottom, top=top)
    b.box("esd_mat", (0.0, h + 0.003, 0.0), (w - 0.04, 0.006, d - 0.04))
    # Top front header rail carrying the central cylinder lock.
    b.box("frame", (0.0, h - 0.038, d / 2 - 0.014), (w - 2 * wall, 0.036, 0.028))
    b.cylinder("chrome", (w / 2 - 0.055, h - 0.038, d / 2 + 0.004), 0.012, 0.008, axis="z")

    if b.detail == "detail":
        b.box("chrome", (0.420, 0.746, -0.265), (0.018, 1.30, 0.006))
        b.box("cavity", (0.420, h - 0.038, 0.2982), (0.002, 0.015, 0.0004))
    # 7 full-width modular pull-out drawers (taller on bottom, shallower SMD drawers on top).
    heights = (0.24, 0.22, 0.20, 0.17, 0.15, 0.14, 0.13)
    gap = 0.006
    cursor = plinth_h + bottom + 0.004  # 0.094 m
    tray_w = 0.876
    tray_d = 0.516
    tray_z = -0.004
    compartments = []
    actuators = []
    for idx, dh in enumerate(heights):
        num = idx + 1
        node_name = f"drawer_{num}"
        dp = b.part(node_name, pivot=(0.0, round(cursor, 6), 0.0))
        surface_y = _drawer_tray(
            dp,
            tray_w=tray_w,
            tray_d=tray_d,
            tray_z=tray_z,
            side_h=min(dh - 0.028, 0.140),
            bottom_t=0.010,
            wall_t=0.010,
            tray_mat="steel",
            liner_mat="esd_mat",
        )
        _drawer_fittings(dp, num, tray_w, tray_d, tray_z, surface_y, 0.310)
        dp.box("steel", (0, 0.027, 0.272), (tray_w, 0.054, 0.036))
        face_mat = "dark_blue" if idx % 2 == 0 else "panel"
        dp.beveled_box(face_mat, (0.0, dh / 2, d / 2 + 0.010), (w - 0.056, dh - 0.006, 0.020), 0.003)
        dp.box("chrome", (0.0, dh * 0.74, d / 2 + 0.024), (w - 0.12, 0.022, 0.012))
        dp.box("socket", (0.0, dh * 0.74, d / 2 + 0.031), (w - 0.24, 0.011, 0.002))  # label strip
        suffix = " (Bottom)" if idx == 0 else " (Top)" if idx == len(heights) - 1 else ""
        compartments.append(
            {
                "id": node_name,
                "label": f"Drawer {num}{suffix}",
                "kind": "drawer",
                "width_mm": 846,
                "depth_mm": 486,
                "height_mm": round((dh - 0.020) * 1000),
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
                "travel_m": 0.38,
                "compartment_id": node_name,
            }
        )
        cursor += dh + gap

    b.storage_spec = {
        "schema_version": STORAGE_SPEC_SCHEMA_VERSION,
        "compartments": compartments,
        "actuators": actuators,
    }
    return b


def cable_tray_overhead() -> Builder:
    """1800 × 2200 × 650 mm overhead power/data service gantry bridge."""
    b = Builder()
    w, h, d = 1.80, 2.20, 0.65
    # Twin H-frame floor bases and vertical columns.
    for side in (-1, 1):
        cx = side * (w / 2 - 0.04)
        b.box("frame", (cx, 0.02, 0), (0.08, 0.04, d))
        for z in (-d / 2 + 0.08, d / 2 - 0.08):
            b.box("light_grey", (cx, h / 2, z), (0.055, h - 0.04, 0.055))
        b.box("light_grey", (cx, 0.88, 0), (0.045, 0.045, d - 0.10))  # bench-height tie bar
    # Overhead ladder cable tray with color-coded power (red) and network (blue) busways.
    b.box("steel", (0, h - 0.06, -0.14), (w, 0.06, 0.03))
    b.box("steel", (0, h - 0.06, 0.14), (w, 0.06, 0.03))
    for i in range(9):
        b.box("steel", (-0.72 + i * 0.18, h - 0.08, 0), (0.025, 0.02, 0.28))
    b.box("red_safety", (0, h - 0.03, -0.06), (w - 0.10, 0.04, 0.06))  # power busway
    b.box("accent", (0, h - 0.03, 0.06), (w - 0.10, 0.04, 0.06))  # network fiber/Cu tray
    # Twin suspended overhead LED work lights.
    for lx in (-0.42, 0.42):
        b.box("frame", (lx, h - 0.18, 0.0), (0.62, 0.03, 0.10))
        b.box("led_white", (lx, h - 0.20, 0.0), (0.58, 0.01, 0.08))
        for sx in (-1, 1):
            b.cylinder("steel", (lx + sx * 0.26, h - 0.1275, 0), 0.004, 0.075)
    _storage_card(b, "POWER", -0.45, 2.14, 0.155, 0.18)
    _storage_card(b, "DATA", 0.45, 2.14, 0.155, 0.18)
    if b.detail == "detail":
        for i in range(42):
            x = -0.82 + i * 0.04
            for sz in (-1, 1):
                b.rounded_box("cavity", (x, h - 0.063, sz * 0.1552), (0.025, 0.011, 0.0004), 0.005, corner_segs=3)
        for i in range(9):
            for sz in (-1, 1):
                b.box("rubber", (-0.72 + i * 0.18, h - 0.032, sz * 0.06), (0.013, 0.042, 0.064))
        for x in (-0.86, 0.86):
            for z in (-0.245, 0.245):
                for y in (0.13, 0.88, 2.12):
                    _chassis_screws(
                        b, [(x + dx, y + dy, z + 0.0275) for dx in (-0.014, 0.014) for dy in (-0.014, 0.014)]
                    )
    b.tube("rubber", [(-0.74, 1.76, 0), (-0.74, 2.07, 0), (-0.74, 2.12, -0.06), (-0.74, 2.15, -0.06)], 0.012)
    # Suspended vertical power/Ethernet drop box on left side.
    b.box("panel", (-w / 2 + 0.16, 1.48, 0.0), (0.10, 0.56, 0.10))
    for i in range(4):
        b.box("socket", (-w / 2 + 0.16, 1.30 + i * 0.10, 0.053), (0.05, 0.045, 0.004))
    return b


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

        The tier is in the plate's standing frame: up to 600 mm wide, 250 mm deep and 400 mm tall (up to the control
        crossbar), its back on the plate. It folds flat with the plate as the carriage slides in.
        """
        return {
            "id": cid,
            "label": label,
            "kind": "tray",
            "width_mm": 600,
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


def _usb_receptacle(b: Builder, x: float, y: float, z: float, width: float, height: float, *, face: int = 1) -> None:
    """Metal surround, dark insert, and tongue on the exposed face of a USB port."""
    b.rounded_box("chrome", (x, y, z), (width, height, 0.004), 0.0012, corner_segs=3)
    b.rounded_box(
        "cavity", (x, y, z + face * 0.0021), (width - 0.0015, height - 0.0013, 0.0003), 0.0006, corner_segs=3
    )
    b.box("usb_blue", (x, y - height * 0.12, z + face * 0.0023), (width * 0.75, height * 0.24, 0.0005))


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


def _rail_cage_nuts(
    b: Builder, x: float, z_face: float, bottom: float, units: int, face: int, step: int, *, pitch: float = U_PITCH
) -> None:
    """Cage nuts and M6 pan-head screws, flush with a rail face, on the middle hole of every ``step`` units."""
    for unit in range(0, units, step):
        y = bottom + (unit + 0.5) * pitch
        b.box("steel", (x, y, z_face + face * 0.0001), (0.0112, 0.0112, 0.0003))
        b.cylinder("chrome", (x, y, z_face + face * 0.0003), 0.0045, 0.0003, "z", segments=14)
        b.box("cavity", (x, y, z_face + face * 0.00046), (0.005, 0.0011, 0.0001))
        b.box("cavity", (x, y, z_face + face * 0.00046), (0.0011, 0.005, 0.0001))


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


def _vector_rj45(b: Builder, x: float, y: float, z: float, *, face: int = 1, compact: bool = False) -> None:
    """High-detail shielded Ethernet RJ45 cage matching VN5620 with gold contacts and link/activity LEDs."""
    s = 0.86 if compact else 1.0
    b.rounded_box("chrome", (x, y, z + face * 0.0038), (0.017 * s, 0.015 * s, 0.0076), 0.0015 * s, axis="z")
    b.box("cavity", (x, y, z + face * 0.0072), (0.013 * s, 0.011 * s, 0.0020))
    b.box("gold", (x, y + 0.0028 * s, z + face * 0.0068), (0.009 * s, 0.0020 * s, 0.0015))
    b.box("led_green", (x - 0.0052 * s, y + 0.0050 * s, z + face * 0.0044), (0.0026 * s, 0.0020 * s, 0.0018))
    b.box("led_amber", (x + 0.0052 * s, y + 0.0050 * s, z + face * 0.0044), (0.0026 * s, 0.0020 * s, 0.0018))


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


# Stations and embedded racks -------------------------------------------------------------------------------


def _rack_posts(b: Builder, units: int, bottom: float, depth: float, *, post_x: float = 0.2445) -> None:
    """Four 19-inch posts whose rails span exactly ``units`` × 44.45 mm from ``bottom``, with cage-nut holes."""
    span = units * U_PITCH
    cy = bottom + span / 2
    for sx in (-1, 1):
        for face in (-1, 1):
            z = face * (depth / 2 - 0.03)
            b.box("rail", (sx * post_x, cy, z), (0.03, span, 0.018))
            b.decal(
                "rack_scale",
                textures.rack_scale(units),
                (sx * post_x, cy, z + face * 0.0095),
                0.022,
                span,
                face="+z" if face > 0 else "-z",
            )


def tabletop_rack_6u() -> Builder:
    """530 × 400 × 400 mm benchtop 6U open frame with carry handles, for interfaces and power next to a DUT.

    Typical of 6U benchtop 19-inch frames (EIA-310 rails, 400 mm deep, carry handles on the top frame).
    """
    b = Builder()
    units, depth = 6, 0.40
    bottom = 0.05
    span = units * U_PITCH
    top = bottom + span
    b.extras["labmango_rack"] = rack_zone(units, bottom)
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * 0.235, 0.005, sz * (depth / 2 - 0.03)), 0.014, 0.01, segments=18)
        b.beveled_box("frame", (sx * 0.25, 0.03, 0), (0.04, 0.04, depth), 0.003)
        b.beveled_box("frame", (sx * 0.25, top + 0.02, 0), (0.04, 0.04, depth), 0.003)
        for sz in (-1, 1):
            b.beveled_box("frame", (sx * 0.255, bottom + span / 2, sz * (depth / 2 - 0.02)), (0.02, span, 0.04), 0.002)
        # Carry handle on each side rail.
        b.tube(
            "stainless_brushed",
            [
                (sx * 0.25, top + 0.04, -0.1),
                (sx * 0.25, top + 0.075, -0.07),
                (sx * 0.25, top + 0.075, 0.07),
                (sx * 0.25, top + 0.04, 0.1),
            ],
            0.009,
            segments=14,
        )
    for sz in (-1, 1):
        b.beveled_box("frame", (0, 0.03, sz * (depth / 2 - 0.02)), (0.47, 0.03, 0.03), 0.002)
        b.beveled_box("frame", (0, top + 0.02, sz * (depth / 2 - 0.02)), (0.47, 0.03, 0.03), 0.002)
    _rack_posts(b, units, bottom, depth, post_x=0.2365)
    b.beveled_box("panel", (0, top + 0.036, 0), (0.46, 0.008, depth - 0.06), 0.002)
    b.decal(
        "rack_identity",
        textures.lab_panel("Bench rack", "6U · 19 in", (), "#57c8f2", aspect=0.44 / 0.026),
        (0, top + 0.02, depth / 2 - 0.0045),
        0.44,
        0.026,
    )
    for i in range(12):
        b.box("cavity", (-0.2 + i * 0.0364, top + 0.0402, 0), (0.012, 0.0004, depth - 0.12))
    if b.detail == "detail":
        for sx in (-1, 1):
            for face in (-1, 1):
                # The holes are on the left of the printed scale when seen from each face.
                x = sx * 0.2365 - face * 0.0055
                _rail_cage_nuts(b, x, face * (depth / 2 - 0.0204), bottom, units, face, step=1)
            # Rubber grip sleeve on each handle and the frame's corner screws.
            b.cylinder("rubber", (sx * 0.25, top + 0.0745, 0), 0.0093, 0.11, "z", segments=16)
            for rib in range(9):
                b.cylinder("rubber", (sx * 0.25, top + 0.0745, (rib - 4) * 0.012), 0.0095, 0.003, "z", segments=18)
            for sz in (-1, 1):
                # Elastomer feet with a recessed screw fixing and a metal load-distribution washer.
                foot = sx * 0.235, 0.010, sz * (depth / 2 - 0.03)
                b.cylinder("satin_alloy", foot, 0.008, 0.002, segments=18)
                b.cylinder("cavity", (foot[0], 0.0112, foot[2]), 0.0025, 0.0004, segments=6)
                for y in (0.0452, top + 0.0402):
                    b.cylinder("chrome", (sx * 0.25, y, sz * (depth / 2 - 0.02)), 0.0045, 0.0004, segments=10)
    return b


def mobile_hil_rack_cart() -> Builder:
    """600 × 935 × 800 mm 16U mobile HIL rack on locking casters with an ESD worktop, PDU and cable rings."""
    b = Builder()
    w, d, units = 0.60, 0.80, 16
    bottom = 0.16
    span = units * U_PITCH
    top = bottom + span
    b.extras["labmango_rack"] = rack_zone(units, bottom)
    for sx in (-1, 1):
        for sz in (-1, 1):
            cx, cz = sx * (w / 2 - 0.06), sz * (d / 2 - 0.06)
            b.cylinder("rubber", (cx, 0.04, cz), 0.04, 0.03, axis="x", segments=20)
            b.cylinder("chrome", (cx, 0.04, cz), 0.012, 0.034, axis="x", segments=12)
            for fx in (-0.019, 0.019):
                b.box("steel", (cx + fx, 0.07, cz), (0.006, 0.05, 0.05))
            b.box("steel", (cx, 0.098, cz), (0.07, 0.008, 0.07))
            if sz > 0:
                b.box("red_safety", (cx, 0.075, cz + 0.035), (0.03, 0.006, 0.02))
    b.beveled_box("frame", (0, 0.128, 0), (w, 0.056, d), 0.004)
    for sx in (-1, 1):
        for sz in (-1, 1):
            b.beveled_box(
                "frame", (sx * (w / 2 - 0.02), bottom + span / 2, sz * (d / 2 - 0.02)), (0.04, span, 0.04), 0.003
            )
        b.decal(
            "cart_side",
            textures.service_panel("side"),
            (sx * (w / 2 - 0.0036), bottom + span / 2, 0),
            d - 0.1,
            span - 0.02,
            face="+x" if sx > 0 else "-x",
            metallic=0.26,
        )
        b.box("panel", (sx * (w / 2 - 0.008), bottom + span / 2, 0), (0.008, span, d - 0.08))
        b.tube(
            "stainless_brushed",
            [
                (sx * (w / 2), top - 0.02, -0.12),
                (sx * (w / 2 + 0.02), top - 0.02, -0.1),
                (sx * (w / 2 + 0.02), top - 0.02, 0.1),
                (sx * (w / 2), top - 0.02, 0.12),
            ],
            0.011,
            segments=14,
        )
    _rack_posts(b, units, bottom, d)
    # A 52 mm slot above the full 16U zone leaves 42 mm clear over the keyboard mat.
    # Full-extension slides run outside the tray, flush with the inner faces of the top frame.
    b.beveled_box("frame", (0, top + 0.055, 0), (w, 0.006, d), 0.002)
    for sx in (-1, 1):
        b.beveled_box("frame", (sx * 0.287, top + 0.026, 0), (0.026, 0.052, d), 0.003)
    b.beveled_box("frame", (0, top + 0.026, -d / 2 + 0.02), (0.548, 0.052, 0.04), 0.003)
    tray = b.part("tray_keyboard")
    tray.box("steel", (0, top + 0.007, 0.034), (0.528, 0.004, 0.70))
    tray.box("rubber", (0, top + 0.0095, 0.03), (0.524, 0.001, 0.64))
    tray.beveled_box("bezel_dark", (0, top + 0.026, d / 2 - 0.008), (0.528, 0.046, 0.016), 0.002)
    tray.rounded_box("aluminum_brushed", (0, top + 0.026, d / 2), (0.2, 0.008, 0.001), 0.003, axis="x")
    for sx in (-1, 1):
        b.box("steel", (sx * 0.2715, top + 0.012, -0.02), (0.005, 0.014, d - 0.12))
        tray.box("steel", (sx * 0.2655, top + 0.012, 0.034), (0.003, 0.01, 0.70))
    # The ESD mat and its edge trims end at the same height: the cart's top is its work surface.
    b.beveled_box("esd_mat_green", (0, top + 0.061, 0.0), (w - 0.04, 0.006, d - 0.04), 0.001)
    for sz in (-1, 1):
        b.beveled_box("aluminum_brushed", (0, top + 0.0605, sz * (d / 2 - 0.01)), (w - 0.02, 0.007, 0.012), 0.001)
    # Rear vertical outlet strip and cable rings.
    b.beveled_box("bezel_dark", (0.2, bottom + span / 2, -d / 2 + 0.06), (0.05, span - 0.06, 0.045), 0.003)
    for i in range(10):
        y = bottom + 0.06 + i * (span - 0.12) / 9
        b.rounded_box("socket", (0.2, y, -d / 2 + 0.084), (0.036, 0.036, 0.004), 0.004, axis="z")
        b.box("led_green", (0.2, y + 0.024, -d / 2 + 0.084), (0.006, 0.003, 0.003))
    for i in range(4):
        y = bottom + 0.1 + i * (span - 0.2) / 3
        for sx in (-1, 1):
            b.rounded_collar(
                "bezel_dark", (sx * 0.27, y, d / 2 - 0.03), (0.05, 0.012, 0.05), 0.006, 0.02, axis="y", corner_segs=6
            )
    if b.detail == "detail":
        # Caster swivel plates and brakes, the strip's breaker and earthing stud, and the worktop's press studs.
        for sx in (-1, 1):
            for face in (-1, 1):
                x = sx * 0.2445 - face * 0.0055
                _rail_cage_nuts(b, x, face * (d / 2 - 0.0204), bottom, units, face, step=4)
            for sz in (-1, 1):
                cx, cz = sx * (w / 2 - 0.06), sz * (d / 2 - 0.06)
                for bx in (-0.026, 0.026):
                    for bz in (-0.026, 0.026):
                        b.cylinder("chrome", (cx + bx, 0.1025, cz + bz), 0.004, 0.001, segments=10)
        b.rounded_box("red_safety", (0.2, top - 0.02, -d / 2 + 0.083), (0.026, 0.014, 0.002), 0.002, axis="z")
        b.cylinder("gold", (0.2, bottom + 0.02, -d / 2 + 0.0835), 0.005, 0.002, "z", segments=12)
        for sx in (-1, 1):
            b.cylinder("chrome", (sx * 0.24, top + 0.064, d / 2 - 0.06), 0.005, 0.0004, segments=14)
            for i in range(12):
                tray.cylinder("chrome", (sx * 0.268, top + 0.012, -0.3 + i * 0.05), 0.002, 0.002, "x", segments=8)
    b.storage_spec = {
        "schema_version": 2,
        "compartments": [
            {
                "id": "worktop",
                "label": "ESD worktop",
                "kind": "shelf",
                "width_mm": 560,
                "depth_mm": 760,
                "height_mm": 400,
                "attach_to_node": None,
                "surface_origin_m": [0.0, round(top + 0.064, 4), 0.0],
                "door_nodes": [],
            },
            {
                "id": "tray_keyboard",
                "label": "Keyboard tray",
                "kind": "tray",
                "width_mm": 524,
                "depth_mm": 640,
                "height_mm": 40,
                "attach_to_node": "tray_keyboard",
                "surface_origin_m": [0.0, round(top + 0.01, 4), 0.03],
                "door_nodes": [],
            },
        ],
        "actuators": [
            {"node": "tray_keyboard", "kind": "slide", "axis": "z", "travel_m": 0.4, "compartment_id": "tray_keyboard"},
        ],
    }
    return b


def ecu_harness_test_board() -> Builder:
    """1200 × 1700 × 500 mm freestanding ECU harness board: perforated panel, ECUs, breakout and wired DIN strip."""
    b = Builder()
    w, h, d = 1.2, 1.7, 0.5
    for sx in (-1, 1):
        b.beveled_box("steel", (sx * 0.56, 0.02, 0), (0.06, 0.04, d), 0.004)
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * 0.56, 0.003, sz * (d / 2 - 0.03)), 0.02, 0.006, segments=16)
        b.beveled_box("steel", (sx * 0.56, (h + 0.04) / 2, 0), (0.05, h - 0.04, 0.05), 0.004)
    panel_y0, panel_y1 = 0.45, 1.65
    panel_h = panel_y1 - panel_y0
    pc = panel_y0 + panel_h / 2
    b.box("light_grey", (0, pc, 0), (w - 0.13, panel_h, 0.012))
    perf = textures.tex_rack_perforated_door()
    for face, z in (("+z", 0.0065), ("-z", -0.0065)):
        b.decal("harness_perf", perf, (0, pc, z), w - 0.15, panel_h - 0.02, face=face, metallic=0.25)
    b.beveled_box("steel", (0, h - 0.025, 0), (w - 0.06, 0.05, 0.05), 0.004)
    b.beveled_box("worktop", (0, 0.42, 0.12), (w - 0.13, 0.025, 0.24), 0.003)
    # Three ECUs with finned lids and header connectors.
    ecu_y = 1.35
    for i, x in enumerate((-0.36, 0.0, 0.36)):
        ew, eh = 0.2, 0.15
        b.beveled_box("cast_aluminum", (x, ecu_y, 0.03), (ew, eh, 0.04), 0.004)
        for f in range(8):
            b.box("cast_aluminum", (x - ew / 2 + 0.02 + f * 0.023, ecu_y, 0.054), (0.006, eh - 0.02, 0.008))
        for cx in (-0.045, 0.045):
            b.beveled_box(
                "bezel_dark" if cx < 0 else "fakra_blue",
                (x + cx, ecu_y - eh / 2 - 0.012, 0.03),
                (0.07, 0.024, 0.03),
                0.002,
            )
        b.decal(
            f"ecu_label_{i}",
            textures.lab_panel(f"ECU {i + 1}", "12 V · DUT", (), "#ffb347", light=True, aspect=4.0),
            (x, ecu_y + eh / 2 - 0.02, 0.0505),
            0.16,
            0.04,
        )
    # DIN rail with terminal blocks, fuses and a breakout box.
    din_y = 0.85
    b.box("steel", (0, din_y, 0.012), (w - 0.2, 0.035, 0.008))
    term_mats = ("light_grey", "red_terminal", "usb_blue", "light_grey", "yellow_terminal", "green_terminal")
    for i in range(36):
        x = -0.48 + i * 0.0165
        b.box(term_mats[i % len(term_mats)], (x, din_y, 0.035), (0.0155, 0.06, 0.04))
        b.cylinder("chrome", (x, din_y + 0.02, 0.0555), 0.004, 0.002, axis="z", segments=8)
    b.beveled_box("light_grey", (0.0, 1.05, 0.015), (w - 0.2, 0.06, 0.03), 0.002)
    for i in range(30):
        b.box("cavity", (-0.48 + i * 0.033, 1.07, 0.0305), (0.012, 0.025, 0.001))
    b.beveled_box("bezel_dark", (0.38, 0.62, 0.035), (0.26, 0.12, 0.06), 0.004)
    for row in range(2):
        for col in range(8):
            _shrouded_banana_jack(
                b,
                0.29 + col * 0.026,
                0.6 + row * 0.04,
                0.065,
                ("red_terminal", "bezel_dark", "yellow_terminal", "accent")[(row + col) % 4],
            )
    # Harness bundles from the ECU connectors down to the terminal strip.
    colors = ("bezel_dark", "red_terminal", "usb_blue", "yellow_terminal", "segger_green")
    for i, x in enumerate((-0.36, 0.0, 0.36)):
        for j, cx in enumerate((-0.045, 0.045)):
            start = (x + cx, ecu_y - 0.087 - 0.012, 0.03)
            end = (-0.42 + (i * 2 + j) * 0.17, din_y + 0.03, 0.035)
            mid = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2 + 0.02, 0.09)
            b.tube(
                colors[(i * 2 + j) % len(colors)],
                [start, (start[0], start[1] - 0.05, 0.06), mid, (end[0], end[1] + 0.06, 0.06), end],
                0.006,
                segments=10,
            )
    b.beveled_box("light_grey", (-0.36, 0.5, 0.12), (0.26, 0.11, 0.18), 0.004)
    b.decal(
        "harness_psu",
        textures.lab_panel("12 V supply", "40 A", (), "#6ef2c0", aspect=3.0),
        (-0.36, 0.5, 0.2105),
        0.24,
        0.08,
    )
    return b


def battery_test_cabinet() -> Builder:
    """916 × 2075 × 744 mm vented battery test cabinet including the front hardware and beacon: glazed doors, cell fixture shelves and status beacon."""
    b = Builder()
    w, h_body, d = 0.9, 1.85, 0.7
    plinth = 0.06
    b.beveled_box("bezel_dark", (0, plinth / 2, 0), (w - 0.02, plinth, d - 0.02), 0.004)
    _hollow_carcass(b, "light_grey", w, h_body, d, plinth)
    top = plinth + h_body
    shelf_ys = (plinth + 0.35, plinth + 0.8, plinth + 1.25)
    inner_w = w - 0.044
    for y in shelf_ys:
        b.box("steel", (0, y, 0.01), (inner_w, 0.02, d - 0.06))
        # Empty cell fixtures: 3 mm pads with sprung contacts. The cells are what users place on the shelf.
        for col in range(8):
            for row in range(3):
                x = -0.33 + col * 0.094
                z = -0.18 + row * 0.12
                b.box("bezel_dark", (x, y + 0.0115, z), (0.05, 0.003, 0.05))
                if b.detail == "detail":
                    b.cylinder("chrome", (x, y + 0.0135, z), 0.008, 0.001, segments=8)
        # Bus bar along the back wall, behind the shelf's usable depth (which ends at z = -0.310).
        b.box("copper", (0, y + 0.1, -0.322), (inner_w - 0.1, 0.006, 0.012))
    b.box("light_grey", (0, top - 0.065, d / 2 - 0.005), (w - 0.044, 0.13, 0.01))
    b.decal(
        "cab_header",
        textures.lab_panel("Battery test", "Cells · vented · 2 h fire rated", (), "#ff6f61", aspect=(w - 0.06) / 0.1),
        (0, top - 0.06, d / 2 + 0.0006),
        w - 0.06,
        0.1,
    )
    _fan_grille(b, 0.0, top + 0.002, 0.0, 0.08, face=1)
    b.rounded_box("bezel_dark", (0, top + 0.004, 0.0), (0.2, 0.004, 0.2), 0.01, axis="y")
    beacon_x = w / 2 - 0.08
    b.cylinder("bezel_dark", (beacon_x, top + 0.02, 0.2), 0.02, 0.04, segments=20)
    for i, mat in enumerate(("led_green", "led_amber", "led_red")):
        b.cylinder(mat, (beacon_x, top + 0.058 + i * 0.036, 0.2), 0.024, 0.034, segments=20)
    b.cylinder("bezel_dark", (beacon_x, top + 0.16, 0.2), 0.022, 0.01, segments=20)
    b.decal("cab_placard", textures.tex_safety_placard(), (w / 2 + 0.0006, top - 0.3, 0.0), 0.24, 0.24, face="+x")
    door_w = (w - 0.004) / 2
    door_h = h_body - 0.13
    door_cy = plinth + door_h / 2 + 0.005
    doors = {}
    for name, sign in (("door_left", -1), ("door_right", 1)):
        doors[name] = 110 * sign
        part = b.part(name, (sign * w / 2, door_cy, d / 2 + 0.012))
        cx = -sign * door_w / 2
        # Open the sightline all the way through to the test fixtures.
        for edge in (-1, 1):
            part.box("light_grey", (cx + edge * (door_w / 2 - 0.03), 0, 0), (0.06, door_h, 0.022))
        part.box("light_grey", (cx, -0.53, 0), (door_w - 0.12, 0.66, 0.022))
        part.box("light_grey", (cx, 0.78, 0), (door_w - 0.12, 0.16, 0.022))
        part.box("cabinet_glazing", (cx, 0.25, 0), (door_w - 0.12, 0.90, 0.004))
        if b.detail == "detail":
            part.rounded_collar("rubber", (cx, 0.25, 0), (door_w - 0.12, 0.90, 0.012), 0.009, 0.012)
            _cam_lock(part, -sign * (door_w - 0.033), -0.14, 0.011)
        for i in range(10):
            part.box("cavity", (cx, -0.55 + i * 0.03, 0.0115), (door_w - 0.14, 0.01, 0.002))
        hx = -sign * (door_w - 0.04)
        part.beveled_box("bezel_dark", (hx, 0.0, 0.02), (0.03, 0.2, 0.02), 0.003)
        part.box("aluminum_brushed", (hx, -0.02, 0.031), (0.01, 0.12, 0.002))
        for hy in (-0.8, 0.0, 0.8):
            part.cylinder("chrome", (0, hy, 0), 0.008, 0.06, segments=12)
    b.storage_spec = {
        "schema_version": STORAGE_SPEC_SCHEMA_VERSION,
        "compartments": [
            {
                "id": f"shelf_{index + 1}",
                "label": f"Cell shelf {index + 1}",
                "kind": "shelf",
                "width_mm": round(inner_w * 1000),
                "height_mm": 430,
                "depth_mm": round((d - 0.06) * 1000),
                "attach_to_node": None,
                "surface_origin_m": [0.0, round(y + 0.01, 4), 0.01],
                "door_nodes": list(doors),
            }
            for index, y in enumerate(shelf_ys)
        ],
        "actuators": [
            {
                "node": node,
                "kind": "hinge",
                "axis": "y",
                "open_angle_deg": angle,
                "covers_compartments": [f"shelf_{i + 1}" for i in range(len(shelf_ys))],
            }
            for node, angle in doors.items()
        ],
    }
    return b


_HIL_DESK_SURFACE = 0.743
_HIL_DESK_HEIGHT = 1.32


def hil_operator_workstation() -> Builder:
    """1800 × 1320 × 800 mm HIL operator desk with a 12U bay under the worktop, drawer pedestal and two monitors."""
    b = Builder()
    w, d = 1.8, 0.8
    top_t = 0.03
    worktop_y = _HIL_DESK_SURFACE - 0.003 - top_t / 2
    for sx in (-1, 1):
        x = sx * (w / 2 - 0.04)
        b.beveled_box("steel", (x, 0.02, 0), (0.07, 0.04, d - 0.04), 0.004)
        b.beveled_box(
            "steel", (x, (worktop_y - top_t / 2 + 0.04) / 2, -0.1), (0.07, worktop_y - top_t / 2 - 0.04, 0.07), 0.004
        )
        b.beveled_box("steel", (x, worktop_y - top_t / 2 - 0.03, 0), (0.06, 0.06, d - 0.08), 0.004)
    b.beveled_box("steel", (0, worktop_y - top_t / 2 - 0.05, -d / 2 + 0.06), (w - 0.1, 0.06, 0.04), 0.004)
    b.beveled_box("worktop", (0, worktop_y, 0), (w, top_t, d), 0.004)
    b.box("esd_mat", (0, _HIL_DESK_SURFACE - 0.0015, 0.05), (w - 0.1, 0.003, d - 0.2))
    # 12U bay on the right, under the worktop.
    bay_x = 0.55
    bay_bottom = 0.08
    b.beveled_box("bezel_dark", (bay_x, 0.04, 0), (0.56, 0.08, d - 0.1), 0.004)
    for sx in (-1, 1):
        b.box(
            "bezel_dark",
            (bay_x + sx * 0.27, (worktop_y - top_t / 2 + 0.08) / 2, 0),
            (0.02, worktop_y - top_t / 2 - 0.08, d - 0.1),
        )
    for sx in (-1, 1):
        b.box("rail", (bay_x + sx * 0.2365, bay_bottom + 6 * U_PITCH, d / 2 - 0.08), (0.03, 12 * U_PITCH, 0.012))
    for i, (key, units) in enumerate((("hil-io-chassis", 3), ("programmable-power-shelf", 2))):
        uy = bay_bottom + 0.02 + sum((3, 2)[:i]) * U_PITCH * 1.2 + units * U_PITCH / 2
        b.box("panel", (bay_x, uy, d / 2 - 0.07), (0.483, units * U_PITCH - 0.001, 0.004))
        b.decal(
            f"bay_face_{i}",
            textures.equipment_face(key, units, "vent"),
            (bay_x, uy, d / 2 - 0.0675),
            0.43,
            units * U_PITCH - 0.006,
        )
    # Drawer pedestal on the left.
    ped_x = -0.6
    _pedestal(b, ped_x, 0.35, 0.02, 0.42, 0.56, 0.60)
    # Monitor post, arm and two displays.
    post_z = -d / 2 + 0.08
    b.cylinder("aluminum_brushed", (0, _HIL_DESK_SURFACE + 0.25, post_z), 0.02, 0.5, segments=24)
    b.rounded_box("bezel_dark", (0, _HIL_DESK_SURFACE + 0.004, post_z), (0.12, 0.008, 0.08), 0.01, axis="y")
    b.beveled_box("bezel_dark", (0, _HIL_DESK_SURFACE + 0.4, post_z + 0.04), (0.6, 0.03, 0.03), 0.004)
    screen = textures.lab_screen("HIL run · ECU 3", ("CAN 2  412 msg/s  0 err", "U_BAT 13.8 V  I 4.2 A"), "#7ef2c4")
    mon_w, mon_h = 0.62, 0.37
    mon_cy = _HIL_DESK_HEIGHT - mon_h / 2 - 0.004
    for i, sx in enumerate((-1, 1)):
        mx = sx * 0.33
        b.rounded_box("bezel_dark", (mx, mon_cy, post_z + 0.08), (mon_w, mon_h + 0.008, 0.03), 0.008, axis="z")
        b.decal(
            f"hil_monitor_{i}",
            screen,
            (mx, mon_cy + 0.006, post_z + 0.0955),
            mon_w - 0.03,
            (mon_w - 0.03) * 9 / 16,
            emissive=0.5,
            roughness=0.2,
        )
        b.beveled_box("bezel_dark", (mx, mon_cy, post_z + 0.055), (0.12, 0.12, 0.03), 0.004)
    b.rounded_box("bezel_dark", (-0.05, _HIL_DESK_SURFACE + 0.012, 0.2), (0.44, 0.024, 0.14), 0.006, axis="y")
    for row in range(5):
        for col in range(14):
            b.box(
                "satin_alloy",
                (-0.23 + col * 0.0265, _HIL_DESK_SURFACE + 0.025, 0.15 + row * 0.024),
                (0.022, 0.004, 0.02),
            )
    b.rounded_box("bezel_dark", (0.28, _HIL_DESK_SURFACE + 0.012, 0.22), (0.06, 0.024, 0.1), 0.02, axis="y")
    if b.detail == "detail":
        for sx in (-1, 1):
            _display_back(b, mon_cy, post_z + 0.065, post_z + 0.04, x=sx * 0.33)
    return b


def pegboard_tool_wall() -> Builder:
    """1200 × 1900 × 500 mm freestanding pegboard with hooked hand tools, wire spools and parts bins."""
    b = Builder()
    w, h, d = 1.2, 1.9, 0.5
    for sx in (-1, 1):
        b.beveled_box("steel", (sx * 0.57, 0.02, 0), (0.06, 0.04, d), 0.004)
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * 0.57, 0.003, sz * (d / 2 - 0.03)), 0.02, 0.006, segments=16)
        b.beveled_box("steel", (sx * 0.57, h / 2, 0), (0.05, h - 0.04, 0.05), 0.004)
    b.beveled_box("steel", (0, h - 0.02, 0), (w - 0.04, 0.04, 0.05), 0.004)
    b.decal(
        "tool_wall_sign",
        textures.lab_panel("Tool wall", "return tools after use", (), "#ffd23f", aspect=(w - 0.1) / 0.036),
        (0, h - 0.02, 0.0256),
        w - 0.1,
        0.036,
    )
    y0, y1 = 0.7, 1.85
    pc = (y0 + y1) / 2
    b.box("light_grey", (0, pc, 0), (w - 0.1, y1 - y0, 0.01))
    perf = textures.tex_rack_perforated_door()
    for face, z in (("+z", 0.0055), ("-z", -0.0055)):
        b.decal("pegboard", perf, (0, pc, z), w - 0.12, y1 - y0 - 0.02, face=face, metallic=0.25)
    b.beveled_box("worktop", (0, 0.68, 0.11), (w - 0.1, 0.025, 0.22), 0.003)
    for i, mat in enumerate(("bin_blue", "bin_orange", "bin_blue", "bin_orange", "bin_blue", "bin_orange")):
        x = -0.45 + i * 0.18
        b.beveled_box(mat, (x, 0.6975, 0.09), (0.15, 0.010, 0.16), 0.002)
        for sign in (-1, 1):
            b.box(mat, (x + sign * 0.071, 0.746, 0.09), (0.008, 0.087, 0.16))
        b.box(mat, (x, 0.746, 0.014), (0.134, 0.087, 0.008))
        b.box(mat, (x, 0.731, 0.166), (0.134, 0.057, 0.008))
        _storage_card(b, f"B{i + 1:02d}", x, 0.73, 0.17, 0.08)
    b.storage_spec = {
        "schema_version": 1,
        "compartments": [
            _storage_space(
                f"bin_{i + 1}", f"Parts bin {i + 1}", "tray", (-0.45 + i * 0.18, 0.7025, 0.09), (132, 85, 142)
            )
            for i in range(6)
        ],
        "actuators": [],
    }
    for i in range(7):
        x = -0.48 + i * 0.12
        b.cylinder("chrome", (x, 1.72, 0.04), 0.003, 0.08, axis="z", segments=8)
        b.cylinder(("red_terminal", "yellow_terminal", "accent")[i % 3], (x, 1.62, 0.07), 0.011, 0.1, segments=16)
        b.cylinder("chrome", (x, 1.52, 0.07), 0.0028, 0.1, segments=8)
    for i in range(4):
        x = -0.4 + i * 0.27
        b.cylinder("chrome", (x, 1.38, 0.04), 0.003, 0.08, axis="z", segments=8)
        for side in (-1, 1):
            b.rotated_box("steel", (x + side * 0.012, 1.34, 0.07), (0.01, 0.08, 0.006), rz=side * 0.12)
            b.rotated_box(
                "red_terminal" if i % 2 else "usb_blue",
                (x + side * 0.024, 1.25, 0.07),
                (0.016, 0.11, 0.012),
                rz=side * 0.2,
            )
        b.cylinder("chrome", (x, 1.36, 0.07), 0.006, 0.012, axis="z", segments=12)
    for i, mat in enumerate(("red_terminal", "bezel_dark", "segger_green", "yellow_terminal", "usb_blue")):
        x = -0.44 + i * 0.22
        b.cylinder("chrome", (x, 1.02, 0.04), 0.004, 0.12, axis="z", segments=8)
        for sign in (-1, 1):
            b.cylinder("white_enclosure", (x, 1.02, 0.08 + sign * 0.023), 0.05, 0.006, axis="z", segments=20)
        b.cylinder(mat, (x, 1.02, 0.08), 0.042, 0.04, axis="z", segments=20)
        b.cylinder("white_enclosure", (x, 1.02, 0.08), 0.014, 0.054, axis="z", segments=16)
        if b.detail == "detail":
            for j in range(12):
                angle = j * math.pi / 6
                b.cylinder(
                    "cavity",
                    (x + 0.034 * math.cos(angle), 1.02 + 0.034 * math.sin(angle), 0.1063),
                    0.006,
                    0.0006,
                    "z",
                    segments=10,
                )
    return b


def cable_harness_rack() -> Builder:
    """1000 × 1600 × 550 mm mobile cable rack: hanging coiled test leads and harnesses, reels on the base shelf."""
    b = Builder()
    w, h, d = 1.0, 1.6, 0.55
    for sx in (-1, 1):
        for sz in (-1, 1):
            cx, cz = sx * (w / 2 - 0.06), sz * (d / 2 - 0.06)
            b.cylinder("rubber", (cx, 0.035, cz), 0.035, 0.026, axis="x", segments=18)
            b.box("steel", (cx, 0.075, cz), (0.06, 0.012, 0.06))
    b.beveled_box("steel", (0, 0.1, 0), (w, 0.03, d), 0.004)
    b.beveled_box("worktop", (0, 0.12, 0), (w - 0.04, 0.012, d - 0.04), 0.002)
    for sx in (-1, 1):
        x = sx * (w / 2 - 0.025)
        for sz in (-1, 1):
            b.rotated_box("steel", (x, (h + 0.115) / 2, sz * 0.12), (0.04, h - 0.1, 0.04), rx=-sz * 0.12)
        b.beveled_box("steel", (x, h - 0.02, 0), (0.05, 0.04, 0.1), 0.004)
    b.beveled_box("steel", (0, h - 0.02, 0), (w - 0.04, 0.04, 0.04), 0.004)
    b.decal(
        "cable_rack_sign",
        textures.lab_panel(
            "Test leads & harnesses", "hang coiled · label both ends", (), "#46d39a", aspect=(w - 0.1) / 0.032
        ),
        (0, h - 0.02, 0.0206),
        w - 0.1,
        0.032,
    )
    colors = ("bezel_dark", "red_terminal", "usb_blue", "yellow_terminal", "segger_green", "light_grey")
    for level, y in enumerate((1.5, 1.15, 0.8)):
        b.cylinder("chrome", (0, y, 0), 0.014, w - 0.04, axis="x", segments=20)
        for i in range(7):
            x = -0.39 + i * 0.13
            r = 0.05 + 0.01 * ((i + level) % 3)
            loop = [
                (
                    x + 0.008 * math.sin(k * 0.9),
                    y - r + r * math.cos(k * math.tau / 16),
                    r * math.sin(k * math.tau / 16),
                )
                for k in range(17)
            ]
            for turn in range(2):
                b.tube(
                    colors[(i + level) % len(colors)],
                    [(px + turn * 0.008, py, pz) for px, py, pz in loop],
                    0.0035,
                    segments=8,
                    capped=False,
                )
            b.box("white_enclosure", (x, y - 2 * r - 0.012, 0.0), (0.03, 0.02, 0.002))
    for i in range(3):
        x = -0.3 + i * 0.3
        b.cylinder("light_grey", (x, 0.25, 0), 0.12, 0.012, axis="x", segments=32)
        b.cylinder(colors[i + 1], (x, 0.25, 0), 0.1, 0.1, axis="x", segments=32)
        b.cylinder("light_grey", (x, 0.25, 0), 0.035, 0.114, axis="x", segments=20)
        b.cylinder("light_grey", (x + 0.056, 0.25, 0), 0.12, 0.012, axis="x", segments=32)
    return b


def device_charging_locker() -> Builder:
    """900 × 1800 × 500 mm sixteen-bay DUT charging locker with glazed doors, bay LEDs and a status header."""
    b = Builder()
    w, h_body, d = 0.9, 1.72, 0.5
    plinth = 0.08
    b.beveled_box("bezel_dark", (0, plinth / 2, 0), (w - 0.02, plinth, d - 0.02), 0.004)
    _hollow_carcass(b, "white_enclosure", w, h_body, d, plinth)
    top = plinth + h_body
    header_h = 0.16
    b.beveled_box("bezel_dark", (0, top - header_h / 2, d / 2 + 0.006), (w - 0.02, header_h - 0.01, 0.012), 0.003)
    b.decal(
        "locker_header",
        textures.lab_panel(
            "DUT charging locker", "16 bays · USB-C PD", (), "#4aa3ff", aspect=(w - 0.06) / (header_h - 0.04)
        ),
        (0, top - header_h / 2, d / 2 + 0.0125),
        w - 0.06,
        header_h - 0.04,
    )
    cells = []
    hinges = []
    pitch_x, pitch_y = 0.214, 0.384
    for i in range(1, 4):
        b.box("steel", ((i - 2) * pitch_x, 0.868, 0.008), (0.008, 1.536, 0.476))
    for row in range(4):
        bottom = 0.100 + row * pitch_y
        if row:
            b.box("steel", (0, bottom - 0.005, 0.008), (0.856, 0.010, 0.476))
        for col in range(4):
            number = (3 - row) * 4 + col + 1
            x = (col - 1.5) * pitch_x
            node = f"door_{number:02d}"
            cid = f"bay_{number:02d}"
            cells.append(
                _storage_space(cid, f"Charging bay {number}", "locker", (x, bottom, 0.022), (202, 370, 438), node)
            )
            hinges.append(_storage_hinge(node, -100, cid))
            b.box("bezel_dark", (x, bottom + 0.063, -0.216), (0.132, 0.048, 0.028))
            b.decal("charging_port", textures.storage_card("USB-C PD"), (x, bottom + 0.073, -0.2016), 0.10, 0.022)
            b.box("cavity", (x, bottom + 0.053, -0.201), (0.010, 0.004, 0.002))
            leaf = b.part(node, (x - 0.105, bottom + 0.19, 0.256))
            for sign in (-1, 1):
                leaf.box("light_grey", (0.105 + sign * 0.094, 0, 0), (0.022, 0.379, 0.012))
                leaf.box("light_grey", (0.105, sign * 0.160, 0), (0.166, 0.059, 0.012))
            leaf.box("cabinet_glazing", (0.105, 0, 0), (0.166, 0.261, 0.003))
            leaf.beveled_box("bezel_dark", (0.165, -0.160, 0.008), (0.036, 0.05, 0.004), 0.001)
            leaf.box("led_green" if number % 3 else "led_amber", (0.055, -0.16, 0.007), (0.028, 0.006, 0.002))
            if b.detail == "detail":
                leaf.rounded_collar("rubber", (0.105, 0, 0), (0.165, 0.260, 0.009), 0.004, 0.006, corner_segs=2)
                _storage_card(leaf, f"{number:02d}", 0.105, 0.16, 0.006)
                for y in (-0.128, 0.128):
                    _cabinet_hinge(leaf, y, 1, 0.012)
                for k in range(6):
                    leaf.box(
                        "satin_alloy", (0.159 + k % 2 * 0.012, -0.149 - k // 2 * 0.011, 0.0095), (0.008, 0.007, 0.0014)
                    )
    b.storage_spec = {"schema_version": 1, "compartments": cells, "actuators": hinges}
    return b


def din_rail_test_panel() -> Builder:
    """1000 × 1800 × 450 mm freestanding control test panel: PLC, I/O, breakers, terminals, wire ducts and HMI."""
    b = Builder()
    w, h, d = 1.0, 1.8, 0.45
    for sx in (-1, 1):
        b.beveled_box("steel", (sx * 0.47, 0.02, 0), (0.06, 0.04, d), 0.004)
        for sz in (-1, 1):
            b.cylinder("rubber", (sx * 0.47, 0.003, sz * (d / 2 - 0.03)), 0.02, 0.006, segments=16)
        b.beveled_box("bezel_dark", (sx * 0.47, h / 2, 0), (0.05, h - 0.04, 0.05), 0.004)
    b.beveled_box("bezel_dark", (0, h - 0.02, 0), (w - 0.04, 0.04, 0.05), 0.004)
    py0, py1 = 0.75, 1.75
    plate_c = (py0 + py1) / 2
    b.box("stainless_brushed", (0, plate_c, 0), (w - 0.1, py1 - py0, 0.006))
    b.box("light_grey", (0, plate_c, -0.004), (w - 0.1, py1 - py0, 0.002))
    for y in (py0 + 0.04, plate_c, py1 - 0.04):
        b.beveled_box("light_grey", (0, y, 0.026), (w - 0.14, 0.05, 0.046), 0.002)
        for i in range(24):
            b.box("cavity", (-0.41 + i * 0.0357, y, 0.0495), (0.012, 0.03, 0.001))
    for x in (-0.41, 0.41):
        b.beveled_box("light_grey", (x, plate_c, 0.026), (0.05, py1 - py0 - 0.06, 0.046), 0.002)
    rail_ys = ((py0 + plate_c) / 2, (plate_c + py1) / 2)
    for y in rail_ys:
        b.box("steel", (0, y, 0.008), (w - 0.24, 0.035, 0.008))
    upper = rail_ys[1]
    b.beveled_box("light_grey", (-0.3, upper, 0.05), (0.1, 0.12, 0.08), 0.003)
    b.decal(
        "panel_psu",
        textures.lab_panel("24 V DC", "10 A", (), "#6ef2c0", light=True, aspect=0.8),
        (-0.3, upper + 0.02, 0.0905),
        0.08,
        0.06,
    )
    b.beveled_box("bezel_dark", (-0.18, upper, 0.05), (0.09, 0.12, 0.08), 0.003)
    for i in range(6):
        b.sphere(
            ("led_green", "led_green", "led_amber", "led_green", "led_red", "led_green")[i],
            (-0.205, upper + 0.04 - i * 0.012, 0.0905),
            0.002,
            lat_segs=6,
            lon_segs=10,
        )
    _vector_rj45(b, -0.16, upper + 0.03, 0.0905, face=1, compact=True)
    for i in range(6):
        x = -0.115 + i * 0.024
        b.beveled_box("light_grey", (x, upper, 0.045), (0.022, 0.11, 0.07), 0.002)
        for k in range(8):
            b.box(
                "led_green" if (i + k) % 3 else "led_amber",
                (x, upper + 0.04 - k * 0.008, 0.0805),
                (0.003, 0.003, 0.001),
            )
    for i in range(6):
        x = 0.08 + i * 0.03
        b.beveled_box("white_enclosure", (x, upper, 0.04), (0.018, 0.09, 0.06), 0.002)
        b.box("bezel_dark", (x, upper + (0.008 if i % 2 else -0.008), 0.0715), (0.008, 0.018, 0.004))
    lower = rail_ys[0]
    term_mats = ("light_grey", "light_grey", "usb_blue", "red_terminal", "yellow_terminal", "green_terminal")
    for i in range(44):
        x = -0.36 + i * 0.0165
        b.box(term_mats[(i // 4) % len(term_mats)], (x, lower, 0.035), (0.0155, 0.07, 0.045))
        b.cylinder("chrome", (x, lower + 0.025, 0.058), 0.004, 0.002, axis="z", segments=8)
        b.cylinder("chrome", (x, lower - 0.025, 0.058), 0.004, 0.002, axis="z", segments=8)
    colors = ("usb_blue", "red_terminal", "bezel_dark", "segger_green")
    for i in range(12):
        x0 = -0.36 + i * 0.06
        b.tube(
            colors[i % 4],
            [(x0, lower + 0.035, 0.04), (x0, lower + 0.08, 0.035), (x0 * 0.5, plate_c - 0.02, 0.03)],
            0.002,
            segments=6,
        )
    b.beveled_box("bezel_dark", (0, 0.62, 0.1), (w - 0.1, 0.025, 0.25), 0.003)
    b.rounded_box("bezel_dark", (0.3, 1.2, 0.04), (0.26, 0.17, 0.03), 0.008, axis="z")
    b.decal(
        "panel_hmi",
        textures.lab_screen("Line test", ("STATION 2  READY", "CYCLE 1 284"), "#7ef2c4"),
        (0.3, 1.2, 0.0555),
        0.23,
        0.129,
        emissive=0.5,
        roughness=0.2,
    )
    b.beveled_box("fluke_yellow", (0.3, 0.9, 0.03), (0.08, 0.08, 0.03), 0.004)
    b.cylinder("red_safety", (0.3, 0.9, 0.055), 0.025, 0.02, axis="z", segments=20)
    return b


# Batch 4 — desk peripherals and power.


def _desk_hinge(node: str, axis: str, angle: float) -> dict[str, Any]:
    return {"node": node, "kind": "hinge", "axis": axis, "open_angle_deg": angle, "covers_compartments": []}


def _desk_feet(b: Builder, x: float, z: float, radius: float = 0.004) -> None:
    """Four two-millimetre rubber pads, with recessed retaining screws."""
    for sx in (-x, x):
        for sz in (-z, z):
            b.cylinder("rubber", (sx, 0.0011, sz), radius, 0.0018, segments=12)
            b.cylinder("bezel_dark", (sx, 0.0001, sz), radius * 0.84, 0.0002, segments=12)
            if b.detail == "detail":
                b.cylinder("steel", (sx, 0.00013, sz), 0.0015, 0.00014, segments=12)
                for angle in (0, math.pi / 2):
                    b.rotated_box("cavity", (sx, 0.000035, sz), (0.002, 0.00006, 0.0004), ry=angle)


def _keyboard_layout(compact: bool) -> Iterator[tuple[str, float, float, float, float]]:
    """ANSI layout in switch pitches. The origin is the top left of the alphanumeric block."""
    # Each row starts on the half/quarter pitch appropriate to its modifier key widths.
    rows = (
        "Esc _ F1 F2 F3 F4 _:0.5 F5 F6 F7 F8 _:0.5 F9 F10 F11 F12",
        "` 1 2 3 4 5 6 7 8 9 0 - = Bksp:2",
        "Tab:1.5 Q W E R T Y U I O P [ ] \\:1.5",
        "Caps:1.75 A S D F G H J K L ; ' Enter:2.25",
        "Shift:2.25 Z X C V B N M , . / Shift:2.75",
        "Ctrl:1.25 ◆:1.25 Alt:1.25 ─:6.25 Alt:1.25 ◆:1.25 Menu:1.25 Ctrl:1.25",
    )
    nav = ("Prt Scr Pause", "Ins Home PgUp", "Del End PgDn", "", "_ ↑", "← ↓ →")
    pad = ("", "Num / × −", "7 8 9 +:1:2", "4 5 6", "1 2 3 Ent:1:2", "0:2 .")
    for row, main in enumerate(rows):
        for start, block in ((0.0, main), (15.25, nav[row]), (18.5, "" if compact else pad[row])):
            for key in block.split():
                label, *span = key.split(":")
                w = float(span[0]) if span else 1.0
                d = float(span[1]) if len(span) == 2 else 1.0
                if label != "_":
                    yield label, start + w / 2, row + d / 2 + (0.35 if row else 0), w, d
                start += w


def _keyboard_keycaps(
    b: Builder, compact: bool, deck_y: float, height: float, row_step: float, *, x: float = 0, z: float = 0
) -> None:
    """Raised ANSI caps centred on the deck, with one shared texture atlas."""
    units = 18.25 if compact else 22.5
    layout = list(_keyboard_layout(compact))
    atlas = textures.keycap_legends(tuple(key[0] for key in layout))
    pitch = 0.01905
    for i, (label, col, row, width, depth) in enumerate(layout):
        cx, cz = x + (col - units / 2) * pitch, z + (row - 3.175) * pitch
        # The two double-height keypad keys sit at their upper row's elevation.
        cap_height = height - int(row - depth / 2) * row_step
        size = (width * pitch - 0.002, cap_height, depth * pitch - 0.002)
        centre = (cx, deck_y + cap_height / 2, cz)
        material = "red_terminal" if label in {"Esc", "Enter"} else "plastic_matte_grey"
        if b.detail == "room":
            b.box(material, centre, size)
        else:
            b.beveled_box(material, centre, size, 0.0017)
        b.decal("legends", atlas, (cx, deck_y + 0.00032 + cap_height, cz), 0.0125, 0.0125, face="+y")
        cap = b.textured["legends"]
        cap.uvs[-4:] = [((i % 16 + u) / 16, (i // 16 + v) / 7) for u, v in cap.uvs[-4:]]


def _srgb_hex(material: str) -> str:
    """The sRGB hex of a material's linear base colour, for texture cells that must match it."""

    def channel(value: float) -> int:
        encoded = 12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055
        return round(min(1.0, max(0.0, encoded)) * 255)

    red, green, blue = (channel(value) for value in MATERIALS[material][0][:3])
    return f"#{red:02x}{green:02x}{blue:02x}"


def _cap_quad(mesh: _Mesh, a: Vec, b: Vec, c: Vec, d: Vec) -> None:
    """One flat-shaded quad, counter-clockwise seen from outside."""
    u = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    v = (d[0] - a[0], d[1] - a[1], d[2] - a[2])
    nx, ny, nz = u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]
    length = math.hypot(nx, ny, nz) or 1.0
    base = len(mesh.positions)
    mesh.positions.extend((a, b, c, d))
    mesh.normals.extend([(nx / length, ny / length, nz / length)] * 4)
    mesh.indices.extend((base, base + 1, base + 2, base, base + 2, base + 3))


def _tapered_keycap(
    b: Builder, material: str, cx: float, cz: float, y0: float, y1: float, w: float, d: float
) -> float:
    """A keycap whose walls draw in 2.1 mm towards the top, with a rounded top edge at the close-up level.

    Returns the width of the flat top face, which carries the legend.
    """
    mesh = b._mesh(material)

    def ring(y: float, inset: float) -> list[Vec]:
        x0, x1, z0, z1 = cx - w / 2 + inset, cx + w / 2 - inset, cz - d / 2 + inset, cz + d / 2 - inset
        return [(x0, y, z1), (x1, y, z1), (x1, y, z0), (x0, y, z0)]

    rings = [ring(y0, 0.0)]
    if b.detail == "detail":
        rings += [ring(y1 - 0.0009, 0.0021), ring(y1, 0.0028)]
    else:
        rings.append(ring(y1, 0.0024))
    for lower, upper in zip(rings, rings[1:]):
        for i in range(4):
            j = (i + 1) % 4
            _cap_quad(mesh, lower[i], lower[j], upper[j], upper[i])
    _cap_quad(mesh, *rings[-1])
    return min(w, d) - 2 * (0.0028 if b.detail == "detail" else 0.0024)


# Height of each row's cap tops above the switch plate: a gentle OEM-like sculpt, tallest at the back.
_SCULPT_TOPS_M = (0.0185, 0.0185, 0.0170, 0.0160, 0.0165, 0.0175)
_ACCENT_KEYS = frozenset({"Esc", "Enter"})


def _sculpted_keycaps(b: Builder, compact: bool, plate_y: float) -> None:
    """Desk keyboard caps on visible switch housings, two-tone, sculpted by row, legends matched to each cap."""
    units = 18.25 if compact else 22.5
    layout = list(_keyboard_layout(compact))
    pitch = 0.01905

    def material(label: str) -> str:
        if label in _ACCENT_KEYS:
            return "red_terminal"
        alpha = len(label) == 1 and label not in "◆─←↑→↓" or label.isdigit() or label == "─"
        return "plastic_matte_grey" if alpha else "moulded_slate"

    materials = [material(key[0]) for key in layout]
    # One atlas per cap finish, holding only that finish's keys, in layout order.
    groups = {m: [i for i, other in enumerate(materials) if other == m] for m in dict.fromkeys(materials)}
    atlases = {
        m: textures.keycap_legends(tuple(layout[i][0] for i in keys), (_srgb_hex(m),) * len(keys))
        for m, keys in groups.items()
    }
    cell = {i: keys.index(i) for keys in groups.values() for i in keys}
    cap_bottom = plate_y + 0.006
    for i, (label, col, row, width, depth) in enumerate(layout):
        cx, cz = (col - units / 2) * pitch, (row - 3.175) * pitch
        # The two double-height keypad keys take their upper row's sculpt.
        top = plate_y + _SCULPT_TOPS_M[int(row - depth / 2)]
        if b.detail == "detail":
            b.box("plastic_matte_black", (cx, plate_y + 0.003, cz), (0.014, 0.006, 0.014))
        face = _tapered_keycap(b, materials[i], cx, cz, cap_bottom, top, width * pitch - 0.002, depth * pitch - 0.002)
        size = min(face, 0.0125) - 0.0002
        # One legend material per cap finish, so the legend face shines exactly like the cap around it.
        _, metallic, roughness, _ = MATERIALS[materials[i]]
        name = f"legends_{materials[i]}"
        atlas = atlases[materials[i]]
        b.decal(name, atlas, (cx, top + 0.0002, cz), size, size, face="+y", metallic=metallic, roughness=roughness)
        cap, k = b.textured[name], cell[i]
        cap.uvs[-4:] = [((k % 16 + u) / 16, (k // 16 + v) / 7) for u, v in cap.uvs[-4:]]


def desk_keyboard(*, compact: bool) -> Builder:
    """Typical ANSI 19.05 mm pitch, 440 × 35 × 135 mm full or 355 × 35 × 130 mm tenkeyless.

    A moulded tray, a 5 mm top bezel round the key well, a dark switch plate with the switch housings showing
    between tapered two-tone caps sculpted by row, three lock LEDs, a cable strain relief and flip-out feet.
    """
    b = Builder()
    w, d = (0.355, 0.130) if compact else (0.440, 0.135)
    plate_y = 0.0165
    b.rounded_box("plastic_matte_black", (0, 0.009, 0), (w, 0.014, d), 0.005, axis="y", corner_segs=3)
    b.rounded_box("powder_graphite", (0, plate_y, 0), (w - 0.003, 0.001, d - 0.003), 0.004, axis="y", corner_segs=3)
    # Top bezel: its inner edge clears the key field (6.35 rows deep) by 0.8 mm on the narrower side.
    key_w, key_d = (18.25 if compact else 22.5) * 0.01905, 6.35 * 0.01905
    wall = min(w - key_w, d - key_d) / 2 - 0.0008
    b.rounded_collar(
        "plastic_matte_black", (0, plate_y + 0.0025, 0), (w, 0.005, d), wall, 0.005, axis="y", corner_segs=3
    )
    _desk_feet(b, w / 2 - 0.010, d / 2 - 0.009)
    _sculpted_keycaps(b, compact, plate_y)
    # Lock LEDs sit on the bezel above the navigation cluster.
    for i in range(3):
        x = w / 2 - 0.045 + i * (0.010 if compact else 0.012)
        b.cylinder(
            "led_white" if i == 0 else "glass", (x, plate_y + 0.0052, -d / 2 + wall / 2), 0.0012, 0.0006, segments=8
        )
    b.cylinder("rubber", (0, 0.010, -d / 2 + 0.001), 0.0045, 0.002, axis="z", segments=12)
    b.cylinder("cavity", (0, 0.010, -d / 2 - 0.0002), 0.0025, 0.0004, axis="z", segments=12)
    hinges = []
    for side, sign in (("left", -1), ("right", 1)):
        name = f"foot_{side}"
        foot = b.part(name, (sign * (w / 2 - 0.041), 0.001, -d / 2 + 0.009))
        foot.cylinder("steel", (0, 0, 0), 0.001, 0.021, "x", 10)
        foot.beveled_box("plastic_matte_grey", (0, 0, 0.010), (0.018, 0.002, 0.020), 0.0005)
        foot.rounded_box("rubber", (0, 0, 0.020), (0.018, 0.002, 0.003), 0.001, axis="x", corner_segs=2)
        hinges.append({**_desk_hinge(name, "x", 75), "group": "feet"})
    b.storage_spec = {"schema_version": 2, "actuators": hinges}
    return b


def optical_mouse() -> Builder:
    """Typical 66 × 38 × 120 mm wired office mouse with a sculpted shell and recessed wheel."""
    b = Builder()
    # Longitudinal stations in mm, from the rounded heel to the cable exit.
    # Each station gives the half-width at the parting line and the crown height.
    profile = (
        (-60, 0, 8),
        (-59, 10, 14),
        (-56, 20, 21),
        (-50, 26, 29),
        (-40, 30, 35),
        (-28, 32, 37.5),
        (-18, 33, 38),
        (-8, 32, 37),
        (3, 30, 33),
        (9, 29, 31),
        (17, 28.5, 28),
        (24, 28.5, 26),
        (31, 28.5, 24),
        (37, 27.5, 22),
        (42, 24, 19),
        (46, 17, 15),
        (48, 10, 12),
        (49, 0, 8),
    )

    def slope(index: int, column: int) -> float:
        if index in (0, len(profile) - 1):
            side = 1 if index == 0 else index
            left, right = profile[side - 1], profile[side]
            return (right[column] - left[column]) / (right[0] - left[0])
        left, mid, right = profile[index - 1 : index + 2]
        a = (mid[column] - left[column]) / (mid[0] - left[0])
        b = (right[column] - mid[column]) / (right[0] - mid[0])
        return 2 * a * b / (a + b) if a * b > 0 else 0

    def ramp(value: float) -> float:
        t = min(1.0, max(0.0, value))
        return t * t * (3 - 2 * t)

    def section(z: float) -> tuple[float, float]:
        """Half-width and crown height (mm) at ``z`` mm, on the same Hermite curve as the shell rows."""
        i = max(0, min(len(profile) - 2, next(k for k in range(len(profile) - 1) if z <= profile[k + 1][0])))
        left, right = profile[i], profile[i + 1]
        span = right[0] - left[0]
        t = (z - left[0]) / span
        w, h = (
            (2 * t**3 - 3 * t**2 + 1) * left[k]
            + (t**3 - 2 * t**2 + t) * span * slope(i, k)
            + (-2 * t**3 + 3 * t**2) * right[k]
            + (t**3 - t**2) * span * slope(i + 1, k)
            for k in (1, 2)
        )
        return w, h

    def surface(z: float, a: float) -> Vec:
        """A point of the upper shell in metres, ``a`` radians round from the crown (+x is the thumb side)."""
        w, crown = section(z)
        x = w * math.sin(a)
        split = 0.95 * ramp((z - 8) / 6) * ramp((49 - z) / 6) * (1 - ramp(abs(x) / 0.9))
        well = 7.4 * ramp((z - 13) / 5) * ramp((37 - z) / 5) * (1 - ramp((abs(x) - 3.4) / 1.5))
        y = 8 + (crown - 8) * math.cos(a) - max(split, well)
        return x * 0.001, y * 0.001, z * 0.001

    def patch(material: str, z0: float, z1: float, a0: float, a1: float, lift: float, nz: int, na: int) -> None:
        """A raised or inlaid piece that follows the shell (button, grip, seam), ``lift`` metres proud of it."""
        mesh = b._mesh(material)

        def outward(z: float, a: float) -> Vec:
            p0, p1 = surface(z - 0.05, a), surface(z + 0.05, a)
            q0, q1 = surface(z, a - 0.002), surface(z, a + 0.002)
            u = tuple(p1[i] - p0[i] for i in range(3))
            v = tuple(q1[i] - q0[i] for i in range(3))
            n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            length = math.hypot(*n) or 1.0
            n = (n[0] / length, n[1] / length, n[2] / length)
            # Outward means away from the mouse's long axis (x = 0, y = 8 mm).
            p = surface(z, a)
            return n if n[0] * p[0] + n[1] * (p[1] - 0.008) >= 0 else (-n[0], -n[1], -n[2])

        grid: list[list[tuple[Vec, Vec]]] = []
        for i in range(nz + 1):
            z = z0 + (z1 - z0) * i / nz
            row = []
            for j in range(na + 1):
                a = a0 + (a1 - a0) * j / na
                row.append((surface(z, a), outward(z, a)))
            grid.append(row)

        def lifted(i: int, j: int) -> Vec:
            (x, y, z), (nx, ny, nz_) = grid[i][j]
            return x + nx * lift, y + ny * lift, z + nz_ * lift

        def facing(quad: list[Vec], direction: Vec) -> list[Vec]:
            """The quad wound counter-clockwise as seen from ``direction``."""
            a, b_, _, d = quad
            u = (b_[0] - a[0], b_[1] - a[1], b_[2] - a[2])
            v = (d[0] - a[0], d[1] - a[1], d[2] - a[2])
            g = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            return quad if sum(g[k] * direction[k] for k in range(3)) >= 0 else quad[::-1]

        for i in range(nz):
            for j in range(na):
                cells = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
                n = grid[i][j][1]
                order = facing([lifted(*c) for c in cells], n)
                if order[0] != lifted(*cells[0]):
                    cells = cells[::-1]
                base = len(mesh.positions)
                for c in cells:
                    mesh.positions.append(lifted(*c))
                    mesh.normals.append(grid[c[0]][c[1]][1])
                mesh.indices.extend((base, base + 1, base + 2, base, base + 2, base + 3))
        # Side walls from the shell up to the raised face, all round the outline, facing away from its middle.
        mid = grid[nz // 2][na // 2][0]
        outline = [(i, 0) for i in range(nz)] + [(nz, j) for j in range(na)]
        outline += [(i, na) for i in range(nz, 0, -1)] + [(0, j) for j in range(na, 0, -1)]
        for k, (i, j) in enumerate(outline):
            i2, j2 = outline[(k + 1) % len(outline)]
            quad = [grid[i][j][0], grid[i2][j2][0], lifted(i2, j2), lifted(i, j)]
            away = (
                sum(q[0] for q in quad) / 4 - mid[0],
                sum(q[1] for q in quad) / 4 - mid[1],
                sum(q[2] for q in quad) / 4 - mid[2],
            )
            _cap_quad(mesh, *facing(quad, away))

    steps = 4 if b.detail == "detail" else 1
    rows: list[tuple[float, float, float]] = []
    for i, (left, right) in enumerate(zip(profile, profile[1:])):
        span = right[0] - left[0]
        for j in range(steps):
            t = j / steps
            w, h = (
                (2 * t**3 - 3 * t**2 + 1) * left[k]
                + (t**3 - 2 * t**2 + t) * span * slope(i, k)
                + (-2 * t**3 + 3 * t**2) * right[k]
                + (t**3 - t**2) * span * slope(i + 1, k)
                for k in (1, 2)
            )
            rows.append((left[0] + span * t, w, h))
    rows.append(profile[-1])

    # Extra samples near the centre keep the click seam and wheel recess sharp at both levels.
    sweep = 18 if b.detail == "detail" else 8
    angles = sorted({0.0, 0.02, 0.04, 0.09, 0.14, 0.19, *(math.pi / 2 * j / sweep for j in range(1, sweep + 1))})
    arc = [-a for a in angles[:0:-1]] + angles

    def top(row: int, col: int) -> Vec:
        z, w, crown = rows[row]
        a = arc[col]
        x = w * math.sin(a)
        # A narrow click seam opens into the wheel well. Both features are recessed into the shell.
        split = 0.95 * ramp((z - 8) / 6) * ramp((49 - z) / 6) * (1 - ramp(abs(x) / 0.9))
        well = 7.4 * ramp((z - 13) / 5) * ramp((37 - z) / 5) * (1 - ramp((abs(x) - 3.4) / 1.5))
        y = 8 if col in (0, len(arc) - 1) else 8 + (crown - 8) * math.cos(a) - max(split, well)
        return x * 0.001, y * 0.001, z * 0.001

    shell = b._mesh("moulded_slate")
    row_indices: list[list[int]] = []
    for row in range(len(rows)):
        if row in (0, len(rows) - 1):
            row_indices.append([len(shell.positions)] * len(arc))
            shell.positions.append(top(row, len(arc) // 2))
            shell.normals.append((0, 0, -1 if row == 0 else 1))
            continue
        indices = []
        for col in range(len(arc)):
            across_left, across_right = top(row, max(0, col - 1)), top(row, min(len(arc) - 1, col + 1))
            along_rear, along_front = top(row - 1, col), top(row + 1, col)
            # Longitudinal tangent crossed with the across-shell tangent points outward.
            vx, vy, vz = (along_front[i] - along_rear[i] for i in range(3))
            ux, uy, _ = (across_right[i] - across_left[i] for i in range(3))
            nx, ny, nz = -vz * uy, vz * ux, vx * uy - vy * ux
            length = math.hypot(nx, ny, nz)
            indices.append(len(shell.positions))
            shell.positions.append(top(row, col))
            shell.normals.append((nx / length, ny / length, nz / length))
        row_indices.append(indices)
    for rear, front in zip(row_indices, row_indices[1:]):
        for i in range(len(arc) - 1):
            if front[i] != front[i + 1]:
                shell.indices.extend((rear[i], front[i], front[i + 1]))
            if rear[i] != rear[i + 1]:
                shell.indices.extend((rear[i], front[i + 1], rear[i + 1]))

    # The lower moulding follows the same outline and meets the shell at its parting line.
    outline = [(w * 0.001, z * 0.001) for z, w, _ in rows]
    outline += [(-w * 0.001, z * 0.001) for z, w, _ in rows[-2:0:-1]]
    base = b._mesh("moulded_charcoal")
    count = len(outline)
    for scale, y in ((0.94, 0.0014), (0.98, 0.003), (0.99, 0.007), (1.0, 0.008)):
        for i, (x, z) in enumerate(outline):
            prev_x, prev_z = outline[i - 1]
            next_x, next_z = outline[(i + 1) % count]
            nx, nz = next_z - prev_z, prev_x - next_x
            norm = math.hypot(nx, nz)
            base.positions.append((x * scale, y, z * scale))
            base.normals.append((nx / norm, 0, nz / norm))
    for band in range(3):
        for i in range(count):
            lo = band * count + i
            following = band * count + (i + 1) % count
            base.indices.extend((lo, lo + count, following + count, lo, following + count, following))
    floor = len(base.positions)
    for x, z in outline:
        base.positions.append((0.94 * x, 0.0014, 0.94 * z))
        base.normals.append((0, -1, 0))
    for i in range(1, count - 1):
        base.indices.extend((floor, floor + i, floor + i + 1))

    # Two thumb buttons and a rubber grip on the thumb side, a DPI button behind the wheel, and the parting seam
    # where the two main buttons end and the palm rest begins.
    fine = b.detail == "detail"
    patch("plastic_matte_black", -6.0, 7.0, 1.02, 1.30, 0.0011, 4 if fine else 2, 3 if fine else 1)
    patch("plastic_matte_black", 9.0, 21.0, 1.02, 1.30, 0.0011, 4 if fine else 2, 3 if fine else 1)
    patch("rubber", -38.0, 20.0, 1.36, 1.52, 0.0004, 12 if fine else 3, 2 if fine else 1)
    patch("rubber", -38.0, 20.0, -1.52, -1.36, 0.0004, 12 if fine else 3, 2 if fine else 1)
    patch("plastic_matte_black", 7.0, 10.5, -0.10, 0.10, 0.0006, 2 if fine else 1, 2 if fine else 1)
    if fine:
        patch("cavity", 3.2, 4.0, -1.0, 1.0, 0.00005, 1, 24)
    b.cylinder("moulded_charcoal", (0, 0.020, 0.025), 0.008, 0.006, "x", 24)
    b.knurled_cylinder("rubber", (0, 0.020, 0.025), 0.0084, 0.005, axis="x", flutes=28, depth=0.00036)
    b.cylinder("rubber", (0, 0.008, 0.050), 0.0028, 0.005, "z", 16)
    b.tube("rubber", [(0, 0.008, 0.052), (0, 0.0078, 0.055), (0, 0.007, 0.060)], 0.0015, segments=10)
    for z in (-0.044, 0.034):
        b.rounded_box("socket", (0, 0.0007, z), (0.026, 0.0014, 0.005), 0.0025, axis="y")
    b.rounded_box("cavity", (0, 0.0012, 0.004), (0.014, 0.0004, 0.012), 0.003, axis="y")
    b.cylinder("glass", (0, 0.0008, 0.004), 0.0025, 0.0003, segments=16)
    b.decal(
        "rating",
        textures.power_rating("OPTICAL MOUSE", "USB · 5 V", "1600 DPI"),
        (0, 0.0011, -0.020),
        0.029,
        0.012,
        face="+y",
        rx=math.pi,
    )
    return b


def _desk_case(w: float, h: float, d: float, *, finish: str = "powder_graphite") -> Builder:
    """Two-piece rounded moulding, 1 mm recessed seam, non-slip feet and underside fasteners."""
    b = Builder()
    r = min(0.006, w / 10, d / 10)
    _desk_feet(b, w / 2 - 0.007, d / 2 - 0.007)
    b.rounded_box("plastic_matte_black", (0, h * 0.18 + 0.001, 0), (w, h * 0.36 - 0.002, d), r, axis="y")
    b.rounded_box("rubber", (0, h * 0.36 + 0.0005, 0), (w - 0.001, 0.001, d - 0.001), r, axis="y")
    b.rounded_box(finish, (0, h * 0.68 + 0.0005, 0), (w, h * 0.64 - 0.001, d), r, axis="y")
    return b


def _desk_port(b: Builder, kind: str, x: float, y: float, z: float) -> None:
    """Thin metal rim, inset insulator, plated connector fingers and link indicators."""
    w, h = {
        "C": (0.010, 0.0045),
        "A": (0.014, 0.007),
        "DP": (0.017, 0.006),
        "HDMI": (0.015, 0.006),
        "LAN": (0.016, 0.014),
        "C14": (0.031, 0.024),
        "C13": (0.031, 0.024),
    }[kind]
    side = 1 if z > 0 else -1
    radius = 0.002 if kind == "C" else 0.0008
    rim = "plastic_matte_grey" if kind in {"C14", "C13"} else "stainless_brushed"
    b.rounded_box(rim, (x, y, z + side * 0.0002), (w, h, 0.0004), radius, corner_segs=2)
    b.box("cavity", (x, y, z + side * 0.0005), (w - 0.0016, h - 0.0014, 0.0002))
    if kind in {"C14", "C13"}:
        for dx, dy in ((-0.007, -0.004), (0.007, -0.004), (0, 0.005)):
            b.beveled_box(
                "steel" if kind == "C14" else "plastic_matte_black",
                (x + dx, y + dy, z + side * 0.00075),
                (0.0024, 0.005, 0.0003),
                0.0001,
            )
    elif kind == "LAN":
        for dx, mat in ((-0.005, "led_green"), (0.005, "led_amber")):
            b.box(mat, (x + dx, y + 0.006, z + side * 0.00075), (0.002, 0.001, 0.0003))
    else:
        b.box(
            "usb_blue" if kind == "A" else "plastic_matte_grey", (x, y, z + side * 0.0007), (w - 0.003, h / 4, 0.0002)
        )
    if b.detail == "detail":
        if kind in {"C13", "C14"}:
            for dx in (-0.011, 0.011):
                b.cylinder("steel", (x + dx, y, z + side * 0.0008), 0.0011, 0.0004, "z", 12)
        else:
            for i in range(8):
                b.box(
                    "gold",
                    (x + (i - 3.5) * (w - 0.005) / 7, y + h * 0.29, z + side * 0.00075),
                    (0.00035, h * 0.18, 0.0003),
                )


def _cord_exit(b: Builder, x: float, y: float, z: float, length: float, *, barrel: bool = False) -> None:
    """Short strain relief and cable stub. The length includes the DC plug when fitted."""
    side = 1 if z > 0 else -1
    b.cylinder("rubber", (x, y, z + side * length / 2), 0.002, length, "z", 12)
    for i in range(4):
        b.cylinder(
            "plastic_matte_black", (x, y, z + side * (0.0006 + 0.0015 * i)), 0.004 - 0.0003 * i, 0.0012, "z", 10
        )
    if barrel:
        b.cylinder("rubber", (x, y, z + side * (length - 0.0075)), 0.004, 0.007, "z", 12)
        b.cylinder("chrome", (x, y, z + side * (length - 0.002)), 0.00275, 0.004, "z", 12)


def usb_c_power_adapter() -> Builder:
    """Typical 66 × 30 × 66 mm travel supply with two folding NEMA blades."""
    b = Builder()
    b.rounded_box("powder_white", (0, 0.013, 0), (0.066, 0.026, 0.066), 0.007, axis="y", corner_segs=5)
    b.rounded_box("plastic_matte_grey", (0, 0.023, 0), (0.0663, 0.0008, 0.0663), 0.007, axis="y", corner_segs=4)
    _desk_port(b, "C", 0, 0.014, 0.033)
    b.decal(
        "rating",
        textures.power_rating("USB-C  /  100 W", "OUTPUT  20 V  ⎓  5 A", "INPUT  100 – 240 V AC"),
        (0, 0.0264, 0.008),
        0.039,
        0.017,
        face="+y",
    )
    # Stow the cable around the label with the plug blades folded flat in the centre.
    steps = 52 if b.detail == "detail" else 36
    b.tube(
        "rubber",
        [
            (0.028 * math.cos(math.tau * i / steps), 0.028, 0.028 * math.sin(math.tau * i / steps))
            for i in range(steps + 1)
        ],
        0.002,
        segments=8,
        capped=False,
    )
    plug = b.part("prongs", (0, 0.028, -0.020))
    plug.cylinder("plastic_matte_grey", (0, 0, 0), 0.002, 0.022, "x", 12)
    for x in (-0.00635, 0.00635):
        plug.beveled_box("stainless_brushed", (x, 0, 0.009), (0.00635, 0.0015, 0.016), 0.0004)
        plug.cylinder("cavity", (x, 0.00082, 0.014), 0.0013, 0.00014, segments=10)
    b.storage_spec = {"schema_version": 2, "actuators": [_desk_hinge("prongs", "x", -90)]}
    return b


def desktop_power_brick() -> Builder:
    """Typical 150 × 35 × 70 mm 180 W supply including the DC lead stub and IEC inlet."""
    b = _desk_case(0.150, 0.035, 0.068, finish="plastic_matte_black")
    _desk_port(b, "C14", -0.047, 0.018, -0.034)
    # Lay the captive DC lead in a recessed cable channel along the case.
    b.beveled_box("bezel_dark", (0, 0.0352, -0.024), (0.132, 0.0004, 0.016), 0.0001)
    b.tube(
        "rubber",
        [(-0.055, 0.0344, -0.025), (-0.040, 0.0344, -0.029), (0.026, 0.0344, -0.029), (0.039, 0.0344, -0.024)],
        0.00135,
        segments=8,
    )
    b.cylinder("plastic_matte_grey", (0.046, 0.0341, -0.024), 0.0025, 0.014, "x", 12)
    b.cylinder("chrome", (0.056, 0.0341, -0.024), 0.00175, 0.006, "x", 12)
    b.decal(
        "rating",
        textures.power_rating("POWER SUPPLY  /  180 W", "OUTPUT  20 V  ⎓  9 A", "INPUT  100 – 240 V AC"),
        (0, 0.0354, 0),
        0.089,
        0.038,
        face="+y",
    )
    for sign in (-1, 1):
        for i in range(6):
            b.rounded_box(
                "cavity",
                (sign * (0.050 + i * 0.0035), 0.0352, 0),
                (0.002, 0.0004, 0.041),
                0.0008,
                axis="y",
                corner_segs=2,
            )
    return b


def wall_plug_dc_adapter() -> Builder:
    """Typical 48 × 40 × 75 mm 12 V wall plug with exposed blades and a DC barrel lead."""
    b = _desk_case(0.048, 0.040, 0.041, finish="plastic_matte_black")
    for x in (-0.00635, 0.00635):
        b.beveled_box("chrome", (x, 0.020, -0.029), (0.0015, 0.00635, 0.017), 0.0004)
        b.cylinder("cavity", (x, 0.020, -0.034), 0.0013, 0.0017, "x", 10)
    _cord_exit(b, 0, 0.020, 0.0205, 0.017, barrel=True)
    b.cylinder("led_green", (0, 0.031, 0.0206), 0.0014, 0.0006, "z", 12)
    b.decal(
        "rating",
        textures.power_rating("DC ADAPTER", "OUTPUT  12 V  ⎓  2 A", "INPUT  100 – 240 V AC"),
        (0, 0.0404, 0),
        0.037,
        0.016,
        face="+y",
    )
    return b


def usb_c_dock() -> Builder:
    """Typical 200 × 28 × 80 mm nine-port desktop dock, with 21 mm jack pitch."""
    b = _desk_case(0.200, 0.028, 0.079, finish="aluminum_brushed")
    for i, port in enumerate(("DP", "DP", "HDMI", "A", "A", "A", "A", "LAN", "C")):
        _desk_port(b, port, (i - 4) * 0.021, 0.012, 0.0395)
    b.decal(
        "ports",
        textures.peripheral_strip(("DP 1", "DP 2", "HDMI", "USB 1", "USB 2", "USB 3", "USB 4", "LAN", "PD")),
        (0, 0.023, 0.0399),
        0.189,
        0.007,
    )
    b.cylinder("led_white", (-0.089, 0.0282, -0.028), 0.0015, 0.0004, segments=12)
    if b.detail == "detail":
        for side in (-1, 1):
            for row in range(3):
                for i in range(10):
                    b.rounded_box(
                        "cavity",
                        (side * 0.1001, 0.012 + row * 0.005, -0.027 + i * 0.006),
                        (0.0002, 0.0026, 0.0038),
                        0.0012,
                        axis="x",
                        corner_segs=2,
                    )
    return b


def multiport_gan_charger() -> Builder:
    """Typical 72 × 32 × 72 mm desktop charger with rear AC cord."""
    b = _desk_case(0.072, 0.032, 0.070, finish="powder_white")
    for i, kind in enumerate(("C", "C", "C", "A")):
        _desk_port(b, kind, (i - 1.5) * 0.016, 0.014, 0.035)
    b.decal("ports", textures.peripheral_strip(("C1", "C2", "C3", "A")), (0, 0.025, 0.0354), 0.062, 0.006)
    b.cylinder("rubber", (0, 0.015, -0.0352), 0.005, 0.0014, "z", 18)
    # A short segment of the captive cord bends along the rear face.
    b.tube(
        "rubber",
        [(0, 0.015, -0.034), (0, 0.015, -0.035), (0.004, 0.015, -0.035), (0.019, 0.015, -0.035)],
        0.0014,
        segments=10,
    )
    return b


def monitor_webcam() -> Builder:
    """Typical 95 × 30 × 25 mm 1080p webcam head above a hinged 14 mm monitor clip."""
    b = Builder()
    b.rounded_box("plastic_matte_black", (0, 0.029, -0.002), (0.095, 0.030, 0.021), 0.014, corner_segs=5)
    b.rounded_box("moulded_charcoal", (0, 0.029, 0.009), (0.091, 0.026, 0.001), 0.012, corner_segs=4)
    for material, r, z in (
        ("moulded_slate", 0.012, 0.0099),
        ("moulded_charcoal", 0.0105, 0.0107),
        ("coated_lens", 0.008, 0.0115),
    ):
        b.cylinder(material, (0, 0.029, z), r, 0.0008, "z", 24)
    b.cylinder("moulded_charcoal", (0, 0.029, 0.0120), 0.0044, 0.0003, "z", 24)
    b.cylinder("coated_lens", (0, 0.029, 0.0123), 0.0034, 0.0003, "z", 24)
    b.cylinder("led_green", (0.017, 0.029, 0.0098), 0.0012, 0.0006, "z", 12)
    for side in (-1, 1):
        for i in range(5):
            for j in range(3 if b.detail == "detail" else 1):
                b.cylinder("cavity", (side * (0.035 + 0.0015 * i), 0.029 + j * 0.002, 0.00965), 0.0005, 0.0003, "z", 8)
    b.decal("format", textures.peripheral_strip(("HD", "1080p")), (0.030, 0.023, 0.0099), 0.021, 0.004)
    shutter = b.part("shutter", (-0.022, 0.029, 0.0132))
    shutter.rounded_box("moulded_charcoal", (0, 0, 0), (0.019, 0.020, 0.0008), 0.005, corner_segs=4)
    for x in (-0.004, 0, 0.004):
        shutter.beveled_box("moulded_slate", (x, 0, 0.00055), (0.0011, 0.007, 0.0003), 0.0001)
    for y in (-0.010, 0.010):
        b.beveled_box("plastic_matte_black", (-0.011, 0.029 + y, 0.011), (0.043, 0.002, 0.003), 0.0004)
    b.rounded_box("plastic_matte_black", (0, 0.0125, 0), (0.035, 0.003, 0.025), 0.002, axis="y")
    b.beveled_box("rubber", (0, 0.0055, 0.010), (0.033, 0.011, 0.004), 0.001)
    clip = b.part("clip", (0, 0.009, -0.010))
    clip.cylinder("steel", (0, 0, 0), 0.002, 0.030, "x", 16)
    clip.beveled_box("plastic_matte_grey", (0, -0.0045, 0), (0.028, 0.009, 0.004), 0.001)
    clip.beveled_box("rubber", (0, -0.006, 0.003), (0.025, 0.005, 0.002), 0.0005)
    b.storage_spec = {
        "schema_version": 2,
        "actuators": [
            _desk_hinge("clip", "x", 78),
            {"node": "shutter", "kind": "slide", "axis": "x", "travel_m": 0.022},
        ],
    }
    return b


def _scanner_shell(
    b: Builder,
    material: str,
    sections: tuple[tuple[float, float, float, float, float], ...],
    *,
    axis: str,
) -> None:
    """Loft rounded sections given axial position, transverse centre, width, height and radius."""
    orient, direction = _axis_frame((0, 0, 0), axis)
    segments = 7 if b.detail == "detail" else 3
    mesh = b._mesh(material)
    start = len(mesh.positions)
    rings = [
        [(orient(u, v + centre, axial), nu, nv) for u, v, nu, nv in _rounded_rect_loop(w, h, radius, segments)]
        for axial, centre, w, h, radius in sections
    ]
    count = len(rings[0])
    for row, ring in enumerate(rings):
        for i, (point, nu, nv) in enumerate(ring):
            prior = rings[max(0, row - 1)][i][0]
            following = rings[min(len(rings) - 1, row + 1)][i][0]
            du, dv, advance = (
                following[0] - prior[0],
                following[1] - prior[1] if axis == "z" else prior[2] - following[2],
                following[2] - prior[2] if axis == "z" else following[1] - prior[1],
            )
            slope = -(nu * du + nv * dv) / advance
            length = math.hypot(1, slope)
            mesh.positions.append(point)
            mesh.normals.append(direction(nu / length, nv / length, slope / length))
            if row < len(rings) - 1:
                low = start + row * count
                a, next_a = low + i, low + (i + 1) % count
                mesh.indices.extend((a, next_a, next_a + count, a, next_a + count, a + count))
    for row, sign in ((0, -1), (-1, 1)):
        cap = len(mesh.positions)
        axial, centre, *_ = sections[row]
        mesh.positions.append(orient(0, centre, axial))
        mesh.positions.extend(point for point, _, _ in rings[row])
        mesh.normals.extend([direction(0, 0, sign)] * (count + 1))
        for i in range(count):
            first, second = cap + i + 1, cap + (i + 1) % count + 1
            mesh.indices.extend((cap, first, second) if sign > 0 else (cap, second, first))


def barcode_scanner_stand() -> Builder:
    """Zebra DS2278-inspired cordless 2D imager in an approximate desktop charging cradle."""
    b = Builder()
    # Low presentation cradle. The saddle wraps the heel without obscuring the grip.
    _scanner_shell(
        b,
        "moulded_charcoal",
        (
            (0, 0, 0.078, 0.110, 0.012),
            (0.003, 0, 0.082, 0.114, 0.014),
            (0.012, 0, 0.081, 0.113, 0.014),
            (0.017, 0.002, 0.071, 0.102, 0.012),
        ),
        axis="y",
    )
    _scanner_shell(
        b,
        "moulded_slate",
        (
            (0.016, 0.012, 0.061, 0.071, 0.013),
            (0.024, 0.016, 0.054, 0.060, 0.012),
            (0.032, 0.020, 0.046, 0.048, 0.011),
        ),
        axis="y",
    )
    b.rounded_box("cavity", (0, 0.032, -0.019), (0.041, 0.002, 0.043), 0.010, axis="y")
    for x in (-0.022, 0.022):
        b.rounded_box("moulded_charcoal", (x, 0.033, -0.024), (0.005, 0.018, 0.034), 0.007, axis="x")
    for x in (-0.007, 0.007):
        b.rounded_box("gold", (x, 0.0333, -0.014), (0.0035, 0.0007, 0.007), 0.0014, axis="y")
    b.beveled_box("led_green", (0, 0.014, 0.054), (0.010, 0.002, 0.003), 0.0008)
    b.rounded_box("cavity", (0, 0.008, -0.0567), (0.012, 0.004, 0.0008), 0.0014)

    scanner = b.part("docked_imager", (0, 0.029, -0.018), rotation_deg=(7, 0, 0))
    # Pistol grip narrows above the battery heel and sweeps forward into the head.
    _scanner_shell(
        scanner,
        "moulded_charcoal",
        (
            (0.001, 0.003, 0.036, 0.034, 0.011),
            (0.006, 0.003, 0.039, 0.036, 0.012),
            (0.020, 0.001, 0.034, 0.032, 0.011),
            (0.052, -0.004, 0.030, 0.033, 0.010),
            (0.074, -0.008, 0.035, 0.036, 0.012),
            (0.099, -0.009, 0.043, 0.044, 0.014),
            (0.111, -0.006, 0.044, 0.047, 0.014),
        ),
        axis="y",
    )
    scanner.rounded_box("moulded_slate", (0, 0.079, 0.024), (0.019, 0.024, 0.010), 0.005)
    scanner.rounded_box("moulded_charcoal", (0, 0.078, 0.029), (0.014, 0.015, 0.004), 0.004)

    # The wide imager face and short, sloped shoulders distinguish it from a tubular laser scanner.
    _scanner_shell(
        scanner,
        "moulded_charcoal",
        (
            (-0.039, 0.115, 0.042, 0.026, 0.009),
            (-0.030, 0.124, 0.050, 0.036, 0.010),
            (-0.011, 0.130, 0.057, 0.043, 0.011),
            (0.013, 0.130, 0.064, 0.043, 0.011),
            (0.039, 0.125, 0.066, 0.037, 0.009),
            (0.044, 0.123, 0.063, 0.034, 0.008),
        ),
        axis="z",
    )
    scanner.rounded_box("moulded_slate", (0, 0.123, 0.0446), (0.059, 0.030, 0.002), 0.006)
    scanner.rounded_box("cavity", (0, 0.123, 0.046), (0.050, 0.022, 0.0016), 0.004)
    scanner.rounded_box("coated_lens", (0, 0.123, 0.047), (0.046, 0.018, 0.0008), 0.003)
    scanner.cylinder("cavity", (0, 0.123, 0.0475), 0.005, 0.0006, "z", 18)
    scanner.cylinder("coated_lens", (0, 0.123, 0.0480), 0.0036, 0.0006, "z", 18)
    for x in (-0.014, 0.014):
        scanner.rounded_box("glass", (x, 0.123, 0.0475), (0.0055, 0.005, 0.0006), 0.0014)
    scanner.rounded_box("led_green", (0, 0.149, 0.003), (0.018, 0.0015, 0.003), 0.001, axis="y")
    b.decal(
        "charger_rating",
        textures.power_rating("2D IMAGER", "CORDLESS · USB BASE", "CHARGE / STATUS"),
        (0, 0.004, 0.0571),
        0.030,
        0.0058,
    )
    if b.detail == "detail":
        for x in (-0.027, 0.027):
            b.cylinder("stainless_brushed", (x, 0.001, 0.015), 0.002, 0.0006, segments=12)
        for side in (-1, 1):
            for i in range(5):
                scanner.beveled_box(
                    "moulded_slate",
                    (side * 0.0154, 0.035 + i * 0.004, 0.003 + i * 0.001),
                    (0.0012, 0.0014, 0.012),
                    0.00035,
                )
    return b


def desktop_rfid_reader() -> Builder:
    """Typical 100 × 20 × 70 mm USB contactless badge reader."""
    b = _desk_case(0.100, 0.020, 0.068, finish="plastic_matte_black")
    b.decal("antenna", textures.badge_reader_target(), (0, 0.0204, 0.004), 0.073, 0.048, face="+y")
    b.cylinder("led_green", (0.042, 0.0202, 0.021), 0.002, 0.0004, segments=12)
    b.cylinder("rubber", (0, 0.011, -0.0345), 0.0035, 0.001, "z", 14)
    b.tube(
        "rubber",
        [(0, 0.011, -0.034), (0, 0.011, -0.0345), (0.006, 0.011, -0.0345), (0.021, 0.011, -0.0345)],
        0.001,
        segments=8,
    )
    # A small beeper faces sideways so the badge does not muffle it.
    for i in range(4):
        b.rounded_box(
            "cavity", (0.0501, 0.010 + 0.002 * i, -0.015), (0.0002, 0.0012, 0.016), 0.0005, axis="x", corner_segs=2
        )
    if b.detail == "detail":
        b.cylinder("chrome", (0, 0.0021, 0), 0.007, 0.0003, segments=16)
        for z in (-0.003, 0, 0.003):
            for x in (-0.003, 0, 0.003):
                b.cylinder("cavity", (x, 0.00185, z), 0.0008, 0.00025, segments=10)
        for x in (-0.038, 0.038):
            for z in (0.008, 0.014):
                b.cylinder("chrome", (x, 0.00205, z), 0.0015, 0.0002, segments=12)
                b.box("cavity", (x, 0.0019, z), (0.0024, 0.0001, 0.00045))
    return b


def desktop_kvm_switch() -> Builder:
    """Typical four-input 220 × 45 × 110 mm desktop KVM switch."""
    b = _desk_case(0.220, 0.045, 0.106)
    for i in range(4):
        x = (i - 1.5) * 0.050
        b.cylinder("chrome", (x, 0.021, 0.0535), 0.008, 0.001, "z", 16)
        b.cylinder("plastic_matte_grey", (x, 0.021, 0.055), 0.007, 0.002, "z", 16)
        b.cylinder("led_blue" if i == 0 else "glass", (x, 0.021, 0.0562), 0.002, 0.0004, "z", 10)
        _desk_port(b, "HDMI", x - 0.010, 0.023, -0.053)
        _desk_port(b, "A", x + 0.010, 0.023, -0.053)
    b.decal("select", textures.peripheral_strip(("PC 1", "PC 2", "PC 3", "PC 4")), (0, 0.037, 0.0534), 0.200, 0.011)
    b.decal(
        "hosts",
        textures.peripheral_strip(("HOST 4", "HOST 3", "HOST 2", "HOST 1")),
        (0, 0.035, -0.0534),
        0.200,
        0.010,
        face="-z",
    )
    if b.detail == "detail":
        b.cylinder("stainless_brushed", (0, 0.011, -0.0533), 0.0043, 0.0006, "z", 12)
        b.cylinder("cavity", (0, 0.011, -0.0537), 0.0031, 0.0002, "z", 12)
        b.cylinder("gold", (0, 0.011, -0.0539), 0.0007, 0.0002, "z", 8)
        for x in (-0.099, 0.099):
            for y in (0.008, 0.037):
                b.cylinder("steel", (x, y, -0.0533), 0.0023, 0.0006, "z", 8)
                b.box("cavity", (x, y, -0.0537), (0.0034, 0.0006, 0.0002))
    return b


def portable_monitor() -> Builder:
    """Typical 360 × 230 × 10 mm 15.6-inch display with a rear folding folio stand."""
    b = Builder()
    b.rounded_box("aluminum_brushed", (0, 0.115, 0.001), (0.360, 0.230, 0.007), 0.006, corner_segs=5)
    b.rounded_box("plastic_matte_black", (0, 0.115, 0.00465), (0.359, 0.229, 0.0003), 0.005, corner_segs=5)
    b.decal("display", textures.desktop_display(), (0, 0.119, 0.0051), 0.345, 0.194, emissive=0.45, roughness=0.18)
    b.cylinder("led_white", (0.160, 0.009, 0.00495), 0.0015, 0.0003, "z", 12)
    for side in (-1, 1):
        for i in range(16):
            b.cylinder("cavity", (side * (0.145 - i * 0.003), 0.009, 0.00495), 0.0008, 0.0003, "z", 8)
    cover = b.part("folio_flap", (0, 0.152, -0.00375))
    cover.rounded_box("plastic_matte_grey", (0, -0.076, 0), (0.352, 0.152, 0.0025), 0.005)
    for i in range(3):
        cover.cylinder("rubber", ((i - 1) * 0.113, 0, 0), 0.00125, 0.112, "x", 12)
    cover.beveled_box("rubber", (0, -0.149, -0.0014), (0.339, 0.005, 0.0003), 0.0001)
    if b.detail == "detail":
        for i in range(24):
            cover.box("rubber", ((i - 11.5) * 0.014, -0.009, -0.0014), (0.010, 0.0007, 0.0003))
    b.storage_spec = {"schema_version": 2, "actuators": [_desk_hinge("folio_flap", "x", 36)]}
    return b


def dual_monitor_arm() -> Builder:
    """Typical 900 × 480 × 300 mm clamped gas-spring arms, VESA MIS-D 75 and 100 mm plates."""
    b = Builder()
    # Central C-clamp, pressure pad, spindle and T handle.
    b.beveled_box("powder_graphite", (0, 0.061, -0.140), (0.088, 0.122, 0.020), 0.004)
    for y in (0.011, 0.111):
        b.beveled_box("powder_graphite", (0, y, -0.078), (0.088, 0.014, 0.104), 0.004)
    b.cylinder("chrome", (0, 0.023, -0.068), 0.007, 0.046, segments=16)
    b.cylinder("rubber", (0, 0.048, -0.068), 0.028, 0.006, segments=24)
    b.cylinder("steel", (0, 0.002, -0.068), 0.002, 0.080, "x", 12)
    b.cylinder("stainless_brushed", (0, 0.296, -0.082), 0.020, 0.356, segments=24)
    b.cylinder("plastic_matte_black", (0, 0.477, -0.082), 0.021, 0.006, segments=16)
    b.cylinder("powder_graphite", (0, 0.338, -0.082), 0.029, 0.100, segments=24)
    b.decal(
        "load",
        textures.power_rating("DUAL ARM", "2 – 9 kg  /  DISPLAY", "VESA   75  /  100 mm"),
        (0, 0.063, -0.1296),
        0.079,
        0.034,
    )
    mounts = []
    hinges = []
    for side, s in (("left", -1), ("right", 1)):
        shoulder = b.part(f"arm_{side}", (s * 0.030, 0.338, -0.082))
        shoulder.cylinder("plastic_matte_grey", (0, 0, 0), 0.018, 0.080, segments=16)
        # Parallel links and piston run to the elbow.
        for y in (-0.016, 0.016):
            shoulder.beveled_box("powder_graphite", (s * 0.085, y, 0), (0.170, 0.017, 0.042), 0.004)
        shoulder.cylinder("chrome", (s * 0.113, 0, 0), 0.007, 0.104, "x", 12)
        shoulder.cylinder("plastic_matte_grey", (s * 0.051, 0, 0), 0.010, 0.096, "x", 16)
        elbow = shoulder.part(f"elbow_{side}", (s * 0.170, 0, 0))
        elbow.cylinder("plastic_matte_grey", (0, 0, 0), 0.023, 0.072, segments=20)
        elbow.rotated_box(
            "powder_graphite", (s * 0.096, 0, 0.099), (0.276, 0.039, 0.034), ry=-s * math.atan2(0.198, 0.192)
        )
        elbow.tube(
            "rubber",
            [(0, -0.022, 0), (s * 0.04, -0.034, 0.042), (s * 0.160, -0.034, 0.165), (s * 0.192, -0.020, 0.198)],
            0.004,
            segments=8,
        )
        elbow.cylinder("steel", (s * 0.192, 0, 0.198), 0.018, 0.044, segments=16)
        head = elbow.part(f"head_{side}", (s * 0.192, 0, 0.224))
        head.cylinder("plastic_matte_black", (0, 0, -0.011), 0.026, 0.022, "z", 16)
        head.beveled_box("powder_graphite", (0, 0, 0.004), (0.116, 0.116, 0.008), 0.004)
        for pitch in (0.075, 0.100):
            for x in (-pitch / 2, pitch / 2):
                for y in (-pitch / 2, pitch / 2):
                    head.cylinder("chrome", (x, y, 0.0085), 0.004, 0.001, "z", 8)
                    head.cylinder("cavity", (x, y, 0.0092), 0.0025, 0.0004, "z", 8)
        mounts.append(
            {
                "id": f"display_{side}",
                "label": f"{side.title()} display",
                "kind": "tray",
                "width_mm": 600,
                "height_mm": 400,
                "depth_mm": 100,
                "surface_origin_m": [0, -0.2, 0.060],
                "door_nodes": [],
                "mount_model": "vesa-monitor",
                "holds": "Display",
                "attach_to_node": f"head_{side}",
            }
        )
        hinges.extend(
            [
                _desk_hinge(f"arm_{side}", "y", -s * 28),
                _desk_hinge(f"elbow_{side}", "y", s * 55),
                _desk_hinge(f"head_{side}", "x", -15),
            ]
        )
    b.storage_spec = {"schema_version": 2, "compartments": mounts, "actuators": hinges}
    return b


def desktop_ups_tower() -> Builder:
    """Typical 100 × 230 × 370 mm 1500 VA line-interactive desktop UPS."""
    b = Builder()
    _desk_feet(b, 0.038, 0.154, 0.007)
    b.beveled_box("powder_graphite", (0, 0.116, -0.010), (0.098, 0.228, 0.348), 0.004)
    b.rounded_box("plastic_matte_black", (0, 0.116, 0.1735), (0.100, 0.228, 0.019), 0.009, corner_segs=4)
    b.decal(
        "lcd",
        textures.lab_screen("UPS  /  1500 VA", ("230 V    50 Hz", "LOAD    42 %", "BATT   100 %"), "#85e8bc"),
        (0, 0.184, 0.1834),
        0.086,
        0.048,
        emissive=0.45,
    )
    for i in range(4):
        b.cylinder("plastic_matte_grey", ((i - 1.5) * 0.017, 0.144, 0.184), 0.006, 0.002, "z", 10)
    for i in range(19):
        b.box("cavity", (0, 0.024 + i * 0.005, 0.1832), (0.078, 0.0025, 0.0004))
    for x in (-0.020, 0.020):
        for i in range(3):
            _desk_port(b, "C13", x, 0.061 + i * 0.033, -0.184)
    _desk_port(b, "C14", 0, 0.024, -0.184)
    if b.detail == "detail":
        for i in range(22):
            for sign in (-1, 1):
                b.rounded_box(
                    "cavity",
                    (sign * 0.0492, 0.17, -0.163 + 0.007 * i),
                    (0.0004, 0.072, 0.003),
                    0.001,
                    axis="x",
                    corner_segs=2,
                )
        for i in range(14):
            b.box("cavity", (0, 0.157 + 0.004 * i, -0.1842), (0.073, 0.002, 0.0004))
    return b


def cable_extension_reel() -> Builder:
    """Typical 290 × 330 × 200 mm 25 m extension reel on a tubular steel frame."""
    b = Builder()
    for z in (-0.070, 0.070):
        b.cylinder("powder_graphite", (0, 0.166, z), 0.145, 0.010, "z", 32)
    b.cylinder("rubber", (0, 0.166, 0), 0.121, 0.130, "z", 32)
    # The visible outer layer of cable is a continuous helix running between flanges.
    turns, steps = (10, 24) if b.detail == "detail" else (4, 16)
    b.tube(
        "plastic_matte_black",
        [
            (
                0.126 * math.cos(math.tau * i / steps),
                0.166 + 0.126 * math.sin(math.tau * i / steps),
                -0.060 + 0.120 * i / (turns * steps),
            )
            for i in range(turns * steps + 1)
        ],
        0.005,
        segments=6,
    )
    for side in (-1, 1):
        b.beveled_box("rubber", (side * 0.11, 0.0013, 0.025), (0.022, 0.0026, 0.075), 0.001)
        b.tube(
            "steel",
            [
                (side * 0.11, 0.008, 0.073),
                (side * 0.11, 0.008, -0.092),
                (side * 0.089, 0.166, -0.092),
                (side * 0.057, 0.318, -0.092),
                (0, 0.318, -0.092),
            ],
            0.008,
            segments=8,
        )
    b.cylinder("rubber", (0, 0.320, -0.090), 0.010, 0.108, "x", 12)
    b.cylinder("steel", (0, 0.166, -0.083), 0.018, 0.016, "z", 12)
    b.cylinder("plastic_matte_grey", (0, 0.166, 0.077), 0.098, 0.004, "z", 20)
    for x in (-0.038, 0.038):
        for y in (0.13, 0.202):
            b.cylinder("safety_orange", (x, y, 0.082), 0.029, 0.006, "z", 12)
            b.cylinder("cavity", (x, y, 0.086), 0.021, 0.002, "z", 12)
            for dx in (-0.0095, 0.0095):
                b.cylinder("plastic_matte_black", (x + dx, y, 0.0875), 0.003, 0.001, "z", 8)
    b.decal("rating", textures.peripheral_strip(("25 m", "230 V", "16 A")), (0, 0.166, 0.0794), 0.108, 0.012)
    crank = b.part("crank", (0, 0.166, 0.076))
    # Rear spindle supports the rim crank, leaving the socket panel stationary.
    crank.cylinder("safety_orange", (0.119, 0, 0.012), 0.014, 0.024, "z", 16)
    crank.cylinder("steel", (0.119, 0, 0.0242), 0.005, 0.0004, "z", 12)
    b.storage_spec = {"schema_version": 2, "actuators": [_desk_hinge("crank", "z", 180)]}
    return b


def din_rail_power_supply() -> Builder:
    """Typical 63 × 125 × 114 mm 24 V / 10 A panel supply, 35 mm top-hat rail clip."""
    b = Builder()
    b.beveled_box("powder_light_grey", (0, 0.0625, -0.002), (0.063, 0.125, 0.094), 0.002)
    for y, count in ((0.014, 3), (0.111, 5)):
        b.beveled_box("green_terminal", (0, y, 0.050), (0.057, 0.022, 0.010), 0.001)
        for i in range(count):
            x = (i - (count - 1) / 2) * 0.010
            b.cylinder("chrome", (x, y + 0.004, 0.0555), 0.003, 0.001, "z", 10)
            b.box("cavity", (x, y + 0.004, 0.0562), (0.0045, 0.0009, 0.0004))
            b.box("cavity", (x, y - 0.005, 0.0553), (0.005, 0.005, 0.0006))
    b.decal(
        "rating",
        textures.power_rating("DIN  /  240 W", "OUTPUT   24 V  ⎓  10 A", "V-ADJ                      DC OK"),
        (0, 0.071, 0.0454),
        0.056,
        0.031,
    )
    b.cylinder("accent", (-0.018, 0.045, 0.046), 0.005, 0.002, "z", 16)
    b.box("cavity", (-0.018, 0.045, 0.0472), (0.006, 0.001, 0.0004))
    b.cylinder("led_green", (0.018, 0.045, 0.046), 0.002, 0.002, "z", 12)
    for y in (0.043, 0.082):
        b.beveled_box("stainless_brushed", (0, y, -0.053), (0.044, 0.004, 0.008), 0.0007)
    b.beveled_box("safety_orange", (0, 0.025, -0.052), (0.016, 0.032, 0.006), 0.001)
    for side in (-1, 1):
        for i in range(12):
            for cy in (0.031, 0.094):
                centre = (side * 0.0317, cy, -0.036 + i * 0.006)
                if b.detail == "detail":
                    b.rounded_box("cavity", centre, (0.0004, 0.041, 0.003), 0.0014, axis="x", corner_segs=3)
                else:
                    b.box("cavity", centre, (0.0004, 0.041, 0.003))
    return b


DESK_PERIPHERALS: tuple[tuple[str, str, Callable[[], Builder]], ...] = (
    ("full-size-keyboard", "Full-size keyboard", partial(desk_keyboard, compact=False)),
    ("compact-keyboard", "Compact tenkeyless keyboard", partial(desk_keyboard, compact=True)),
    ("optical-mouse", "Wired optical mouse", optical_mouse),
    ("usb-c-power-adapter", "USB-C laptop power adapter 100 W", usb_c_power_adapter),
    ("desktop-power-brick", "Desktop power brick 180 W", desktop_power_brick),
    ("wall-plug-dc-adapter", "Wall-plug DC adapter 12 V", wall_plug_dc_adapter),
    ("usb-c-dock", "USB-C docking station", usb_c_dock),
    ("multiport-gan-charger", "Desktop multiport charger", multiport_gan_charger),
    ("monitor-webcam", "Monitor-clip webcam", monitor_webcam),
    ("barcode-scanner-stand", "Handheld barcode scanner with stand", barcode_scanner_stand),
    ("desktop-rfid-reader", "Desktop RFID badge reader", desktop_rfid_reader),
    ("desktop-kvm-switch", "Desktop KVM switch 4 port", desktop_kvm_switch),
    ("portable-monitor", "Portable monitor 15.6-inch", portable_monitor),
    ("dual-monitor-arm", "Dual monitor desk arm", dual_monitor_arm),
    ("desktop-ups-tower", "Desktop UPS 1500 VA", desktop_ups_tower),
    ("cable-extension-reel", "Cable extension reel 25 m", cable_extension_reel),
    ("din-rail-power-supply", "DIN-rail power supply 24 V 240 W", din_rail_power_supply),
)


# Key, library name and builder of the batch 3 models that have no work surface below their top.
EMBEDDED_BATCH_3: tuple[tuple[str, str, Callable[[], Builder]], ...] = (
    ("bench-digital-multimeter", "Bench digital multimeter 6½ digit", bench_digital_multimeter),
    ("usb-oscilloscope-module", "USB oscilloscope module 4 channel", usb_oscilloscope_module),
    ("multi-channel-can-interface", "Four-channel CAN FD interface", multi_channel_can_interface),
    ("automotive-ethernet-converter", "Automotive Ethernet media converter", automotive_ethernet_converter),
    ("din-relay-module", "Eight-channel DIN relay module", din_relay_module),
    ("switched-bench-power-strip", "Switched bench power strip", switched_bench_power_strip),
    ("usb-serial-console-hub", "Serial console hub 8 port", usb_serial_console_hub),
    ("vehicle-battery-emulator", "Vehicle battery emulator", vehicle_battery_emulator),
    ("wireless-test-router", "Wireless test access point", wireless_test_router),
    ("din-remote-io-module", "DIN remote I/O node", din_remote_io_module),
    ("sbc-cluster-tray", "Single-board computer cluster", sbc_cluster_tray),
    ("thermocouple-data-logger", "Thermocouple data logger", thermocouple_data_logger),
    ("inspection-camera-arm", "Bench inspection camera", inspection_camera_arm),
    ("tabletop-rack-6u", "Tabletop open-frame rack 6U", tabletop_rack_6u),
    ("mobile-hil-rack-cart-16u", "Mobile HIL rack cart 16U", mobile_hil_rack_cart),
    ("ecu-harness-test-board", "ECU harness test board", ecu_harness_test_board),
    ("battery-test-cabinet", "Battery test cabinet", battery_test_cabinet),
    ("pegboard-tool-wall", "Pegboard tool wall", pegboard_tool_wall),
    ("cable-harness-rack", "Cable and harness rack", cable_harness_rack),
    ("device-charging-locker", "DUT charging locker", device_charging_locker),
    ("din-rail-test-panel", "DIN-rail control test panel", din_rail_test_panel),
)


# Batch 4 · Rack accessories


def wall_mount_rack_9u() -> Builder:
    """600 × 500 × 450 mm, typical 9U wall cabinet with a lift-off back bracket and removable skins."""
    b = Builder()
    span = 9 * U_PITCH
    bottom = (0.5 - span) / 2
    b.extras["labmango_rack"] = rack_zone(9, bottom)
    detail = b.detail == "detail"
    # Roof and base include a recessed brush strip at the back. The wall cleat takes the last 8 mm.
    for y in (bottom / 2, 0.5 - bottom / 2):
        b.beveled_box("powder_graphite", (0, y, 0.004), (0.6, bottom, 0.442), 0.003)
    b.decal(
        "identity", textures.rack_accessory_strip("NETWORK CABINET", "9U   /   19 IN"), (0, 0.475, 0.2254), 0.51, 0.032
    )
    b.box("panel", (0, 0.25, -0.215), (0.56, span, 0.004))
    for y in (0.075, 0.425):
        b.beveled_box("steel", (0, y, -0.221), (0.53, 0.042, 0.008))
        for x in (-0.22, 0.22):
            b.cylinder("cavity", (x, y, -0.2251), 0.006, 0.0002, "z", 10)
    b.rounded_box("rubber", (0, 0.5001, -0.148), (0.32, 0.0002, 0.054), 0.005, axis="y")
    b.box("cavity", (0, 0.5003, -0.148), (0.30, 0.0002, 0.007))
    if detail:
        for index in range(100):
            for side in (-1, 1):
                b.box(
                    "plastic_matte_grey",
                    ((index - 49.5) * 0.003, 0.5003, -0.148 + side * 0.012),
                    (0.0016, 0.0002, 0.019),
                )
    for sign, name in ((-1, "panel_left"), (1, "panel_right")):
        # The 9U scale ends at the inner faces of the roof and base, independent of door clearance.
        for z in (-0.174, 0.174):
            b.beveled_box("frame", (sign * 0.273, 0.25, z), (0.026, span, 0.048))
            b.box("rail", (sign * 0.242, 0.25, z), (0.036, span, 0.018))
            b.decal("rail_scale", textures.rack_scale(9), (sign * 0.238, 0.25, z + 0.0094), 0.022, span)
            if detail:
                _cage_nut_holes(b, sign * 0.224, z, bottom, 9, sign)
        panel = b.part(name, (sign * 0.292, 0.25, -0.007))
        panel.beveled_box("panel", (0, 0, 0), (0.012, span - 0.004, 0.402))
        panel.rounded_box("plastic_matte_black", (sign * 0.007, 0.07, 0), (0.002, 0.035, 0.095), 0.006, axis="x")
        panel.box("aluminum_brushed", (sign * 0.008, 0.078, 0), (0.0006, 0.006, 0.07))
        for i in range(18):
            z = (i - 8.5) * 0.018
            for y in (-0.14, 0.14):
                panel.box("cavity", (sign * 0.0062, y, z), (0.0004, 0.063, 0.006))
                if detail:
                    panel.rotated_box("frame", (sign * 0.0068, y, z + 0.002), (0.001, 0.063, 0.004), ry=sign * 0.3)
        if detail:
            for z in (-0.162, 0.162):
                panel.cylinder("chrome", (sign * 0.007, 0.067, z), 0.007, 0.002, "x")
                panel.box("cavity", (sign * 0.0082, 0.067, z), (0.0004, 0.008, 0.0016))
    door = b.part("door_front", (-0.291, 0.25, 0.212))
    door.rounded_collar("powder_graphite", (0.291, 0, 0), (0.58, span - 0.005, 0.017), 0.034, 0.041)
    door.rounded_collar("rubber", (0.291, 0, 0), (0.512, span - 0.073, 0.009), 0.004, 0.007)
    door.rounded_box("smoked_glass", (0.291, 0, 0), (0.504, span - 0.081, 0.005), 0.003)
    door.cylinder("chrome", (0.564, 0, 0.0105), 0.011, 0.004, "z")
    door.box("cavity", (0.564, 0, 0.0127), (0.002, 0.012, 0.0004))
    for y in (-0.135, 0.135):
        door.cylinder("steel", (0, y, 0), 0.003, 0.078)
        for k in (-1, 0, 1):
            owner = door if k == 0 else b
            centre = (0, y, 0) if k == 0 else (-0.291, 0.25 + y + k * 0.025, 0.212)
            owner.cylinder("frame", centre, 0.007, 0.024)
            if k:
                b.box("frame", (-0.288, centre[1], 0.202), (0.013, 0.024, 0.008))
    if detail:
        door.box("stainless_brushed", (0.566, 0, -0.01), (0.034, 0.012, 0.003))
        # Copper bonding strip on the rear wall with a row of clamping studs.
        b.beveled_box("copper", (0, 0.079, -0.21), (0.28, 0.022, 0.006))
        _chassis_screws(b, [(i * 0.021, 0.079, -0.207) for i in range(-6, 7)])
    # The bay is the opening between the rails' inner faces (x = ±0.224 m), not the 19-inch flange width.
    _locker(b, 0.446, span, 0.348, bottom, {"door_front": -110}, {"panel_left": -0.28, "panel_right": 0.28})
    return b


def two_post_relay_rack_45u() -> Builder:
    """520 × 2134 × 380 mm, typical seven-foot 45U relay frame, 3-inch channels and 12-24 tapped rails."""
    b = Builder()
    span = 45 * U_PITCH
    bottom = 0.066
    b.extras["labmango_rack"] = rack_zone(45, bottom)
    cy = bottom + span / 2
    for side in (-1, 1):
        b.beveled_box("powder_graphite", (side * 0.257, cy, 0), (0.006, span, 0.068))
        for sign in (-1, 1):
            b.box("rail", (side * 0.242, cy, sign * 0.036), (0.036, span, 0.004))
            # Inner hole centre at +/-232.56 mm. Mirror the hole column without reversing the numerals.
            b.decal(
                "scale_right" if sign == side else "scale_left",
                textures.relay_rack_scale(45, sign == side),
                (side * 0.242, cy, sign * 0.0384),
                0.034,
                span,
                face="+z" if sign > 0 else "-z",
            )
        if b.detail == "detail":
            for unit in range(45):
                for offset in EIA_HOLE_OFFSETS:
                    y = bottom + unit * U_PITCH + offset
                    b.cylinder("cavity", (side * 0.23256, y, 0.03865), 0.0028, 0.0005, "z", 8)
        # Floor angles and anchor bores.
        b.beveled_box("powder_graphite", (side * 0.222, 0.004, 0), (0.076, 0.008, 0.38))
        b.beveled_box("frame", (side * 0.254, 0.037, 0), (0.012, 0.058, 0.38))
        for sign in (-1, 1):
            b.cylinder("cavity", (side * 0.213, 0.0082, sign * 0.154), 0.009, 0.0004, "y", 12)
            b.cylinder("chrome", (side * 0.246, 0.036, sign * 0.112), 0.006, 0.004, "x", 8)
        # Twin ladder saddles with upturned tabs.
        b.beveled_box("steel", (side * 0.219, 2.111, 0), (0.082, 0.006, 0.145))
        for sign in (-1, 1):
            b.beveled_box("steel", (side * 0.219, 2.124, sign * 0.0695), (0.082, 0.02, 0.006))
            b.cylinder("cavity", (side * 0.219, 2.124, sign * 0.0727), 0.004, 0.0004, "z", 12)
    b.beveled_box("powder_graphite", (0, 0.037, 0), (0.496, 0.058, 0.076))
    b.beveled_box("powder_graphite", (0, (bottom + span + 2.108) / 2, 0), (0.52, 2.108 - bottom - span, 0.076))
    b.decal("header", textures.rack_accessory_strip("RELAY FRAME", "45U   /   12-24"), (0, 2.087, 0.0384), 0.44, 0.028)
    return b


def _accessory_flange(b: Builder, key: str) -> tuple[float, float]:
    """19-inch rack ears with EIA end slots and pan heads at the mounting plane."""
    units, depth, _ = RACK_DEVICES[key]
    h = units * U_PITCH - 0.0008
    for sign in (-1, 1):
        b.beveled_box("powder_graphite", (sign * 0.23065, h / 2, -0.002), (0.0213, h, 0.004))
        for y in (0.00595, h - 0.00595):
            x = sign * 0.23256
            b.rounded_box("cavity", (x, y, 0.0002), (0.012, 0.007, 0.0004), 0.003, corner_segs=2)
            if b.detail == "detail":
                b.cylinder("steel", (x, y, 0.0014), 0.005, 0.002, "z", 10)
                b.cylinder("chrome", (x, y, 0.0028), 0.004, 0.0008, "z")
                b.cylinder("cavity", (x, y, 0.0033), 0.002, 0.0002, "z", 6)
            else:
                b.cylinder("steel", (x, y, 0.0019), 0.005, 0.003, "z", 10)
    return h, depth


def _accessory_storage(
    b: Builder, kind: str, dimensions_mm: tuple[int, int, int], origin: Vec, travel: float = 0
) -> None:
    """Only the clear area is usable. The keyboard tray has free space behind the keybed."""
    node = {"shelf": None, "drawer": "drawer_01", "tray": "tray_keyboard"}[kind]
    width, height, depth = dimensions_mm
    b.storage_spec = {
        "schema_version": STORAGE_SPEC_SCHEMA_VERSION,
        "compartments": [
            {
                "id": kind,
                "label": {"shelf": "Vented shelf", "drawer": "Lockable drawer", "tray": "Rear utility tray"}[kind],
                "kind": kind,
                "width_mm": width,
                "height_mm": height,
                "depth_mm": depth,
                "surface_origin_m": list(origin),
                "attach_to_node": node,
                "door_nodes": [],
            }
        ],
        "actuators": [{"node": node, "kind": "slide", "axis": "z", "travel_m": travel, "compartment_id": kind}]
        if node
        else [],
    }


def rack_cantilever_shelf() -> Builder:
    """Typical 1U vented cantilever, 482.6 × 43.65 × 400 mm, with folded lips and side braces."""
    b = Builder()
    h, depth = _accessory_flange(b, "rack-cantilever-shelf-1u")
    for side in (-1, 1):
        b.beveled_box("powder_graphite", (side * 0.218, h / 2, -depth / 2), (0.004, h, depth))
        # Tapered side brace from the flange to the deck.
        b.rotated_box("panel", (side * 0.214, 0.022, -0.118), (0.004, 0.006, 0.232), rx=0.14)
        for z in (-0.02, -0.11, -0.205):
            b.cylinder("chrome", (side * 0.2206, 0.039 + z * 0.14, z), 0.003, 0.0012, "x", 10)
    for z in (-0.002, -depth + 0.002):
        b.beveled_box("powder_graphite", (0, 0.009, z), (0.432, 0.018, 0.004))
    b.decal("face", textures.rack_accessory_strip("VENTED SHELF", "400 mm   /   1U"), (0, 0.009, 0.0004), 0.24, 0.015)
    # Through slots, cut in rows; the close-up rounds the rolled edges of the ribs.
    for i in range(5):
        z = -0.024 - i * 0.088
        b.box("powder_graphite", (0, 0.0015, z), (0.432, 0.003, 0.04))
    for row in range(4):
        for i in range(27):
            centre = ((i - 13) * 0.016, 0.0015, -0.068 - row * 0.088)
            if b.detail == "detail":
                b.beveled_box("powder_graphite", centre, (0.012, 0.003, 0.048), 0.00045)
            else:
                b.box("powder_graphite", centre, (0.012, 0.003, 0.048))
    _accessory_storage(b, "shelf", (424, 40, 392), (0, 0.003, -0.2))
    return b


def _rack_drawer(*, keyboard: bool) -> Builder:
    """Typical telescoping runner drawers, 482.6 mm flange, 1U × 500 mm or 3U × 450 mm."""
    b = Builder()
    h, d = _accessory_flange(b, "rack-keyboard-drawer-1u" if keyboard else "rack-lockable-drawer-3u")
    detail = b.detail == "detail"
    drawer = b.part("tray_keyboard" if keyboard else "drawer_01")
    # Fixed sleeve and rear stop.
    for y in (0.001, h - 0.001):
        b.beveled_box("powder_graphite", (0, y, -d / 2), (0.44, 0.002, d))
    b.box("panel", (0, h / 2, -d + 0.001), (0.432, h - 0.004, 0.002))
    for side in (-1, 1):
        b.box("powder_graphite", (side * 0.218, h / 2, -d / 2), (0.004, h - 0.004, d))
        b.beveled_box("rail", (side * 0.214, h / 2, -d / 2), (0.004, 0.025, d - 0.022))
        drawer.box("stainless_brushed", (side * 0.206, h / 2, -d / 2), (0.004, 0.023, d - 0.034))
        for edge in (-1, 1):
            drawer.box("steel", (side * 0.21, h / 2 + edge * 0.009, -d / 2), (0.004, 0.004, d - 0.036))
        if detail:
            for n in range(20):
                for edge in (-1, 1):
                    drawer.sphere(
                        "chrome", (side * 0.21, h / 2 + edge * 0.005, -0.04 - n * 0.019), 0.002, lat_segs=4, lon_segs=8
                    )
        drawer.beveled_box("panel", (side * 0.203, h / 2, -d / 2), (0.002, h - 0.012, d - 0.018))
    drawer.box("powder_graphite", (0, 0.005, -d / 2), (0.408, 0.002, d - 0.018))
    drawer.box("panel", (0, h / 2, -d + 0.01), (0.404, h - 0.012, 0.002))
    drawer.beveled_box("powder_graphite", (0, h / 2, -0.0045), (0.43, h - 0.006, 0.009))
    for side in (-1, 1):
        x = side * 0.16
        for edge in (-1, 1):
            drawer.cylinder("steel", (x + edge * 0.035, h / 2, 0.004), 0.004, 0.008, "z", 10)
        drawer.rounded_box("aluminum_brushed", (x, h / 2, 0.0095), (0.08, 0.008, 0.006), 0.003, axis="x")
    if keyboard:
        drawer.decal(
            "face", textures.rack_accessory_strip("KEYBOARD", "PULL TO OPEN"), (0, h / 2, 0.0004), 0.21, 0.013
        )
        drawer.rounded_box("plastic_matte_black", (-0.048, 0.01, -0.091), (0.305, 0.008, 0.143), 0.009, axis="y")
        drawer.decal("keys", textures.notebook_keys(), (-0.048, 0.0144, -0.091), 0.296, 0.128, face="+y")
        drawer.rounded_box("plastic_matte_grey", (0.153, 0.008, -0.10), (0.082, 0.004, 0.074), 0.005, axis="y")
        for x in (0.132, 0.174):
            drawer.beveled_box("plastic_matte_black", (x, 0.0085, -0.05), (0.04, 0.005, 0.018))
        drawer.box("panel", (0, 0.019, -0.173), (0.404, 0.026, 0.002))
        _accessory_storage(b, "tray", (404, 33, 315), (0, 0.006, -0.3315), 0.45)
    else:
        drawer.decal(
            "face", textures.rack_accessory_strip("SECURE DRAWER", "3U   /   450 mm"), (0, 0.031, 0.0004), 0.31, 0.019
        )
        drawer.cylinder("chrome", (0, 0.086, 0.002), 0.012, 0.004, "z")
        drawer.cylinder("aluminum_brushed", (0, 0.086, 0.0045), 0.008, 0.001, "z")
        drawer.box("cavity", (0, 0.086, 0.0052), (0.002, 0.011, 0.0004))
        drawer.box("steel", (0, 0.108, -0.011), (0.012, 0.044, 0.004))
        _accessory_storage(b, "drawer", (404, 120, 426), (0, 0.006, -0.226), 0.40)
    return b


def rack_vertical_pdu() -> Builder:
    """Typical 55 × 1800 × 60 mm toolless 0U strip, four protected banks of six C13 and one C19."""
    b = Builder()
    detail = b.detail == "detail"
    b.beveled_box("powder_graphite", (0, 0.9, -0.001), (0.055, 1.8, 0.048))
    for y in (0.125, 1.675):
        b.cylinder("steel", (0, y, -0.0265), 0.004, 0.003, "z", 12)
        b.cylinder("chrome", (0, y, -0.029), 0.008, 0.002, "z", 12)
    for bank in range(4):
        base = 0.038 + bank * 0.406
        for i in range(7):
            y = base + i * 0.05
            large = i == 6
            w, h = (0.036, 0.029) if large else (0.031, 0.024)
            material = "plastic_matte_grey" if large else "plastic_matte_black"
            if detail:
                b.rounded_box(material, (0, y, 0.025), (w, h, 0.004), 0.002, corner_segs=2)
                b.rounded_collar("bezel_dark", (0, y, 0.028), (w, h, 0.002), 0.002, 0.003, corner_segs=2)
            else:
                b.box(material, (0, y, 0.025), (w, h, 0.004))
            # C19 slots are turned 90 degrees relative to C13.
            for x, dy in ((-0.007, -0.003), (0, 0.004), (0.007, -0.003)):
                size = (0.005, 0.002, 0.0004) if large else (0.002, 0.005, 0.0004)
                b.box("cavity", (x, y + dy, 0.0272), size)
            b.box("led_green", (0.022, y, 0.0235), (0.002, 0.004, 0.001))
        b.beveled_box("plastic_matte_grey", (0, base + 0.355, 0.025), (0.033, 0.033, 0.004))
        b.beveled_box("red_safety", (0, base + 0.355, 0.0285), (0.022, 0.019, 0.003))
    b.rounded_box("plastic_matte_black", (0, 1.72, 0.0255), (0.051, 0.081, 0.005), 0.004)
    b.decal(
        "meter",
        textures.lab_screen("LOAD", ("231 V   50 Hz", "12.4 A", "2.86 kW"), "#7fffb5"),
        (0, 1.729, 0.0284),
        0.046,
        0.032,
        emissive=0.45,
    )
    for x in (-0.014, 0, 0.014):
        b.cylinder("plastic_matte_grey", (x, 1.695, 0.029), 0.004, 0.002, "z", 10)
    return b


def rack_cable_manager() -> Builder:
    """Typical 1U horizontal finger duct, 482.6 × 43.65 × 80 mm, with bottom-hinged dust cover."""
    b = Builder()
    h, d = _accessory_flange(b, "rack-cable-manager-1u")
    b.beveled_box("powder_graphite", (0, h / 2, -d + 0.002), (0.44, h, 0.004))
    for i in range(16):
        x = (i - 7.5) * 0.027
        for y in (0.002, h - 0.002):
            b.beveled_box("plastic_matte_black", (x, y, -0.041), (0.012, 0.004, 0.07))
            b.box("plastic_matte_black", (x, y, -0.009), (0.022, 0.004, 0.006))
    for i in range(5):
        # Open D rings along the wire path. The gap at the top admits a patch lead.
        x = (i - 2) * 0.089
        b.tube(
            "steel",
            [
                (x, 0.034, -0.045),
                (x, 0.034, -0.073),
                (x, 0.009, -0.073),
                (x, 0.009, -0.025),
                (x, 0.012, -0.02),
                (x, 0.028, -0.02),
                (x, 0.034, -0.025),
            ],
            0.0025,
            segments=8,
        )
    cover = b.part("cover", (0, 0.003, 0))
    cover.beveled_box("powder_graphite", (0, h / 2 - 0.003, 0), (0.436, h - 0.007, 0.004))
    cover.decal(
        "face", textures.rack_accessory_strip("CABLE ROUTING", "1U   /   80 mm"), (0, 0.019, 0.0024), 0.406, 0.025
    )
    for side in (-1, 1):
        x = side * 0.175
        cover.cylinder("steel", (x, 0, 0), 0.0029, 0.024, "x", 12)
        for offset in (-0.019, 0.019):
            b.cylinder("frame", (x + offset, 0.003, 0), 0.003, 0.013, "x", 10)
        cover.box("plastic_matte_grey", (x, 0.033, 0.003), (0.024, 0.005, 0.002))
    b.storage_spec = {
        "schema_version": 2,
        "compartments": [],
        "actuators": [{"node": "cover", "kind": "hinge", "axis": "x", "open_angle_deg": 105}],
    }
    return b


def rack_fan_tray() -> Builder:
    """Typical 482.6 × 43.65 × 350 mm thermostatic fan shelf, four 92 mm axial fans."""
    b = Builder()
    h, d = _accessory_flange(b, "rack-fan-tray-1u")
    b.beveled_box("powder_graphite", (0, h / 2, -0.004), (0.44, h, 0.008))
    b.decal(
        "face", textures.rack_accessory_strip("FAN TRAY", "4 × 92 mm   /   °C"), (-0.034, h / 2, 0.0004), 0.34, 0.021
    )
    b.knurled_cylinder("plastic_matte_grey", (0.177, h / 2, 0.006), 0.013, 0.012)
    b.box("led_white", (0.177, h / 2 + 0.008, 0.0122), (0.0015, 0.007, 0.0004))
    b.cylinder("led_green", (0.15, h / 2, 0.001), 0.002, 0.002, "z")
    b.box("panel", (0, h / 2, -d + 0.0094), (0.436, h, 0.004))
    _iec_inlet(b, -0.155, h / 2, -d + 0.0074)
    for side in (-1, 1):
        b.box("panel", (side * 0.219, h / 2, -0.179), (0.002, h, 0.342))
    for z in (-0.068, -0.2853):
        b.beveled_box("powder_graphite", (0, h - 0.004, z), (0.436, 0.002, 0.12 if z > -0.1 else 0.1066))
    for n in range(4):
        x, z = (n - 1.5) * 0.107, -0.18
        b.beveled_box("plastic_matte_black", (x, 0.019, z), (0.107, 0.034, 0.104))
        b.cylinder("cavity", (x, 0.0364, z), 0.046, 0.0008, "y", 16)
        b.cylinder("plastic_matte_grey", (x, 0.038, z), 0.012, 0.003, "y", 12)
        for i in range(7):
            theta = 2 * math.pi * i / 7
            b.rotated_box(
                "bezel_dark",
                (x + 0.027 * math.cos(theta), 0.0375, z - 0.027 * math.sin(theta)),
                (0.033, 0.0014, 0.013),
                ry=theta + 0.32,
            )
        if b.detail == "detail":
            for r in (0.014, 0.021, 0.028, 0.035, 0.042):
                b.rounded_collar("chrome", (x, 0.0405, z), (2 * r, 0.0014, 2 * r), 0.0014, r, axis="y")
            for angle in (-math.pi / 4, math.pi / 4):
                b.rotated_box("chrome", (x, 0.042, z), (0.116, 0.0016, 0.002), ry=angle)
            _chassis_screws(
                b, [(x + sx * 0.04125, 0.036, z + sz * 0.04125) for sx in (-1, 1) for sz in (-1, 1)], face="+y"
            )
        else:
            for i in range(-3, 4):
                b.box("steel", (x, 0.041, z + i * 0.012), (0.09, 0.0015, 0.002))
    return b


RACK_ACCESSORIES_BATCH_4: tuple[tuple[str, str, Callable[[], Builder]], ...] = (
    ("wall-mount-rack-9u", "Wall-mount network cabinet 9U", wall_mount_rack_9u),
    ("two-post-relay-rack-45u", "Two-post relay rack 45U", two_post_relay_rack_45u),
    ("rack-cantilever-shelf-1u", "Rack cantilever shelf 1U", rack_cantilever_shelf),
    ("rack-lockable-drawer-3u", "Rack lockable drawer 3U", partial(_rack_drawer, keyboard=False)),
    ("rack-keyboard-drawer-1u", "Rack keyboard drawer 1U", partial(_rack_drawer, keyboard=True)),
    ("rack-vertical-pdu-0u", "Vertical rack PDU 0U", rack_vertical_pdu),
    ("rack-cable-manager-1u", "Rack horizontal cable manager 1U", rack_cable_manager),
    ("rack-fan-tray-1u", "Rack fan tray 1U", rack_fan_tray),
)


# Batch 4: containers, security storage and lab safety.


def _batch4_compartment(
    key: str, label: str, kind: str, size: tuple[int, int, int], origin: Vec, doors: list[str], node: str | None = None
) -> dict[str, Any]:
    width, height, depth = size
    return {
        "id": key,
        "label": label,
        "kind": kind,
        "width_mm": width,
        "height_mm": height,
        "depth_mm": depth,
        "surface_origin_m": list(origin),
        "attach_to_node": node,
        "door_nodes": doors,
    }


def _batch4_hinge(node: str, axis: str, angle: float, covers: list[str]) -> dict[str, Any]:
    return {"node": node, "kind": "hinge", "axis": axis, "open_angle_deg": angle, "covers_compartments": covers}


def _batch4_storage(b: Builder, compartments: list[dict[str, Any]], actuators: list[dict[str, Any]]) -> None:
    b.storage_spec = {"schema_version": 2, "compartments": compartments, "actuators": actuators}


def _batch4_cabinet(b: Builder, w: float, h: float, d: float, y: float = 0.0, *, rear_access: bool = False) -> None:
    """Folded sheet carcass with front clearance for the gasket and moving door."""
    wall = 0.012
    mat = "powder_light_grey"
    b.beveled_box(mat, (0, y + wall / 2, 0), (w, wall, d), 0.003)
    b.beveled_box(mat, (0, y + h - wall / 2, 0), (w, wall, d), 0.003)
    for side in (-1, 1):
        x = side * (w - wall) / 2
        b.beveled_box(mat, (x, y + h / 2, 0), (wall, h - 2 * wall, d), 0.003)
        if b.detail == "detail":
            for z in (-d / 2 + 0.018, d / 2 - 0.027):
                b.beveled_box("stainless_brushed", (x - side * 0.008, y + h / 2, z), (0.004, h - 0.024, 0.014), 0.001)
                for i in range(16):
                    b.cylinder("bezel_dark", (x - side * 0.0105, y + h * (0.07 + i * 0.057), z), 0.0025, 0.001, "x", 8)
    if not rear_access:
        b.beveled_box(mat, (0, y + h / 2, -d / 2 + 0.007), (w - 0.024, h - 0.024, 0.014), 0.002)


def _batch4_door(
    b: Builder,
    name: str,
    x: float,
    y: float,
    z: float,
    width: float,
    height: float,
    *,
    side: int = 1,
    face: int = 1,
    window: bool = False,
    material: str = "powder_graphite",
) -> Builder:
    """Door local coordinates start at the hinge, with width extending toward the latch."""
    door = b.part(name, (x, y, z))
    centre = side * width / 2
    if window:
        stile = min(0.035, width / 7)
        for xx in (side * stile / 2, side * (width - stile / 2)):
            door.beveled_box(material, (xx, 0, 0), (stile, height, 0.013), 0.002)
        for yy in (-height / 2 + stile / 2, height / 2 - stile / 2):
            door.beveled_box(material, (centre, yy, 0), (width - 2 * stile, stile, 0.013), 0.002)
            door.box("rubber", (centre, yy - math.copysign(stile / 2, yy), 0), (width - 2 * stile, 0.006, 0.007))
        door.box("cabinet_glazing", (centre, 0, -0.001), (width - 2 * stile, height - 2 * stile, 0.003))
    else:
        door.beveled_box(material, (centre, 0, 0), (width, height, 0.013), 0.003)
        door.beveled_box("panel", (centre, 0, -face * 0.008), (width - 0.012, height - 0.012, 0.003), 0.001)
    latch_x = side * (width - 0.017)
    door.cylinder("stainless_brushed", (latch_x, 0, face * 0.008), 0.0085, 0.003, "z", 12)
    door.box("bezel_dark", (latch_x, 0, face * 0.010), (0.002, 0.008, 0.001))
    if b.detail == "detail":
        for yy in (-height * 0.31, height * 0.31):
            for n in range(3):
                door.cylinder("chrome", (side * 0.002, yy + (n - 1) * 0.009, face * 0.004), 0.004, 0.008, "y", 12)
            door.beveled_box("stainless_brushed", (side * 0.015, yy, -face * 0.009), (0.021, 0.025, 0.002), 0.001)
    return door


def _batch4_label(b: Builder, title: str, subtitle: str, centre: Vec, w: float, h: float, *, face: str = "+z") -> None:
    b.decal(title, textures.tex_storage_legend(title, subtitle), centre, w, h, face=face)


def _smart_key_cabinet(count: int, w: float, h: float, d: float) -> Builder:
    b = Builder()
    _batch4_cabinet(b, w, h, d)
    z = d / 2 - 0.014
    door = _batch4_door(b, "door", -w / 2 + 0.013, h / 2, z, w - 0.027, h - 0.032, window=True)
    # Screen bezel on the glazing, with the card reader below it.
    door.beveled_box("powder_graphite", (w * 0.5, -0.154, 0.007), (0.169, 0.113, 0.012), 0.004)
    door.decal(
        "key_status",
        textures.tex_key_grid(count, 5, touchscreen=True),
        (w * 0.5, -0.15, 0.0135),
        0.155,
        0.084,
        emissive=0.4,
    )
    door.beveled_box("plastic_matte_black", (w * 0.5 + 0.121, -0.152, 0.009), (0.053, 0.069, 0.012), 0.005)
    _batch4_label(door, "PRESENT CARD", "13.56 MHz", (w * 0.5 + 0.121, -0.152, 0.0155), 0.048, 0.026)
    columns = 4 if count == 20 else 5
    rows = count // columns
    dx, dy = (w - 0.07) / columns, (h - 0.058) / rows
    # The backplate supports the bolt grid, light pipes and printed index.
    board_z = -d / 2 + 0.036
    b.beveled_box("panel", (0, h / 2, board_z), (w - 0.047, h - 0.036, 0.012), 0.003)
    b.decal(
        "numbered_positions", textures.tex_key_grid(count, columns), (0, h / 2, board_z + 0.0065), w - 0.07, h - 0.058
    )
    b.beveled_box("stainless_brushed", (0, h - 0.04, -d / 2 + 0.0025), (w - 0.085, 0.026, 0.005), 0.001)
    b.cylinder("rubber", (w * 0.27, 0.018, -d / 2 + 0.035), 0.009, 0.012, "y", 16)
    compartments: list[dict[str, Any]] = []
    actuators: list[dict[str, Any]] = []
    for row in range(rows):
        y = h / 2 + (rows / 2 - 0.5 - row) * dy
        for col in range(columns):
            number = row * columns + col + 1
            x = (col - columns / 2 + 0.5) * dx
            slot = f"key_{number:02d}"
            simple = count == 50 and b.detail == "room"
            if simple:
                b.box("plastic_matte_grey", (x, y, board_z + 0.020), (0.043, 0.036, 0.024))
            else:
                b.beveled_box("plastic_matte_grey", (x, y, board_z + 0.020), (0.043, 0.036, 0.024), 0.003)
            b.cylinder("stainless_brushed", (x, y + 0.002, board_z + 0.037), 0.006, 0.015, "z", 6 if simple else 12)
            b.cylinder("led_green", (x + 0.015, y + 0.011, board_z + 0.033), 0.0025, 0.003, "z", 6 if simple else 8)
            if b.detail == "detail":
                for off in (-0.016, 0.016):
                    b.cylinder("chrome", (x + off, y - 0.011, board_z + 0.033), 0.0016, 0.001, "z", 8)
                b.cylinder("bezel_dark", (x, y + 0.002, board_z + 0.045), 0.004, 0.002, "z", 12)
            holder = b.part(f"fob_{number:02d}", (x, y - 0.021, board_z + 0.04)) if count == 20 else b
            fx, fy, fz = (0.0, 0.0, 0.0) if count == 20 else (x, y - 0.021, board_z + 0.04)
            if simple:
                holder.box("usb_blue", (fx, fy, fz), (0.026, 0.031, 0.012))
            else:
                holder.beveled_box("usb_blue", (fx, fy, fz), (0.026, 0.031, 0.012), 0.003)
            holder.box("steel", (fx, fy + 0.018, fz), (0.009, 0.013, 0.004))
            if b.detail == "detail" and count == 20:
                holder.rounded_collar(
                    "chrome", (fx, fy - 0.018, fz), (0.015, 0.013, 0.003), 0.004, 0.002, axis="z", corner_segs=3
                )
            if count == 20:
                compartments.append(
                    _batch4_compartment(
                        slot, f"Key {number:02d}", "locker", (50, 90, 50), (x, y - 0.058, board_z + 0.066), ["door"]
                    )
                )
                actuators.append(
                    {
                        "node": f"fob_{number:02d}",
                        "kind": "detach",
                        "axis": "y",
                        "travel_m": 0.06,
                        "requires": ["door"],
                    }
                )
        if count != 20:
            compartments.append(
                _batch4_compartment(
                    f"row_{row + 1:02d}",
                    f"Row {row + 1:02d}",
                    "locker",
                    (round((w - 0.07) * 1000), 60, 70),
                    (0, y - 0.05, board_z + 0.074),
                    ["door"],
                )
            )
    actuators.insert(0, _batch4_hinge("door", "y", -110, [item["id"] for item in compartments]))
    _batch4_storage(b, compartments, actuators)
    return b


def smart_key_cabinet_20() -> Builder:
    """673 × 622 × 230 mm wall cabinet, CK-GYC20 dimensions from the quality-pass brief."""
    return _smart_key_cabinet(20, 0.673, 0.622, 0.230)


def smart_key_cabinet_50() -> Builder:
    """700 × 850 × 190 mm wall cabinet, typical of 50-position electronic lockers."""
    return _smart_key_cabinet(50, 0.7, 0.85, 0.19)


def mechanical_key_cabinet_48() -> Builder:
    """300 × 400 × 80 mm wall cabinet, typical of 48-hook mechanical key storage."""
    b = Builder()
    _batch4_cabinet(b, 0.3, 0.4, 0.08)
    door = _batch4_door(b, "door", -0.136, 0.2, 0.029, 0.272, 0.367)
    _batch4_label(door, "KEY REGISTER", "48 HOOKS", (0.133, 0.104, 0.007), 0.12, 0.043)
    b.decal("numbered_hooks", textures.tex_key_grid(48, 8), (0, 0.2, -0.023), 0.26, 0.34)
    for row in range(6):
        yy = 0.2 + (2.5 - row) * 0.056
        b.box("panel", (0, yy, -0.021), (0.262, 0.009, 0.006))
        for col in range(8):
            xx = (col - 3.5) * 0.0325
            b.tube(
                "stainless_brushed",
                [(xx, yy, -0.018), (xx, yy - 0.005, -0.006), (xx, yy + 0.004, -0.001)],
                0.0016,
                segments=8,
            )
            if b.detail == "detail":
                b.cylinder("chrome", (xx, yy, -0.017), 0.003, 0.002, "z", 12)
    compartment = _batch4_compartment("hooks", "Hook board", "locker", (260, 355, 50), (0, 0.014, 0.002), ["door"])
    _batch4_storage(b, [compartment], [_batch4_hinge("door", "y", -108, ["hooks"])])
    return b


def _numbered_storage_locker(w: float, h: float, d: float, rows: int, cols: int, *, garment: bool) -> Builder:
    b = Builder()
    _batch4_cabinet(b, w, h, d)
    dx, dy = (w - 0.06) / cols, (h - 0.11) / rows
    z = d / 2 - 0.018
    compartments: list[dict[str, Any]] = []
    actuators: list[dict[str, Any]] = []
    for row in range(rows):
        y = 0.024 + row * dy
        for col in range(cols):
            x = (col - cols / 2 + 0.5) * dx
            index = (rows - row - 1) * cols + col + 1
            name = f"bay_{index:02d}"
            node = f"door_{index:02d}"
            b.beveled_box("powder_light_grey", (x, y + 0.007, -0.009), (dx, 0.014, d - 0.045), 0.002)
            b.beveled_box("powder_light_grey", (x - dx / 2, y + dy / 2, -0.009), (0.011, dy - 0.014, d - 0.045), 0.001)
            door = _batch4_door(
                b,
                node,
                x - dx / 2 + 0.009,
                y + dy / 2,
                z,
                dx - 0.016,
                dy - 0.019,
                material="powder_light_grey" if garment else "powder_graphite",
            )
            _batch4_label(door, f"{index:02d}", "SMOCK" if garment else "BAY", (0.052, dy * 0.30, 0.007), 0.055, 0.027)
            if garment:
                b.cylinder("stainless_brushed", (x, y + dy - 0.071, 0.01), 0.009, dx - 0.025, "x", 16)
                b.box("panel", (x, y + 0.139, -0.014), (dx - 0.018, 0.009, d - 0.073))
                for k in range(7):
                    door.beveled_box(
                        "panel", (dx * 0.5 - 0.009, dy * 0.15 - k * 0.009, 0.007), (dx * 0.62, 0.004, 0.003), 0.001
                    )
                b.cylinder("chrome", (x, y + 0.045, -d / 2 + 0.018), 0.0055, 0.005, "z", 12)
            else:
                door.cylinder("led_blue", (0.065, dy * 0.29, 0.008), 0.0028, 0.003, "z", 8)
            if b.detail == "detail":
                for k in range(5):
                    door.beveled_box(
                        "stainless_brushed", (dx - 0.039, (k - 2) * 0.012, -0.011), (0.012, 0.007, 0.004), 0.001
                    )
            compartments.append(
                _batch4_compartment(
                    name,
                    f"Bay {index:02d}",
                    "locker",
                    (int((dx - 0.018) * 1000), int((dy - 0.022) * 1000), int((d - 0.052) * 1000)),
                    (x, y + 0.014, -0.009),
                    [node],
                )
            )
            actuators.append(_batch4_hinge(node, "y", -103, [name]))
    if not garment:
        b.beveled_box("bezel_dark", (0, h - 0.058, z), (0.26, 0.069, 0.019), 0.004)
        _batch4_label(b, "ASSET LOCKER", "TOUCH TO IDENTIFY", (0, h - 0.059, z + 0.010), 0.178, 0.045)
        _batch4_label(b, "RFID", "CARD", (0.109, h - 0.059, z + 0.010), 0.034, 0.029)
    _batch4_storage(b, compartments, actuators)
    return b


def smart_asset_locker_12() -> Builder:
    """900 × 1850 × 500 mm smart asset locker, typical 3-column, 4-row layout."""
    return _numbered_storage_locker(0.9, 1.85, 0.5, 4, 3, garment=False)


def esd_garment_locker() -> Builder:
    """900 × 1800 × 450 mm ESD garment locker, typical six-bay layout."""
    return _numbered_storage_locker(0.9, 1.8, 0.45, 2, 3, garment=True)


def laptop_charging_cart_16() -> Builder:
    """700 × 1000 × 550 mm 16-slot charging cart, typical 2-tier configuration."""
    b = Builder()
    w, d = 0.7, 0.55
    plinth = 0.095
    _batch4_cabinet(b, w, 0.878, d, plinth, rear_access=True)
    for x in (-0.292, 0.292):
        for z in (-0.209, 0.209):
            b.cylinder("rubber", (x, 0.039, z), 0.039, 0.031, "x", 18)
            b.cylinder("stainless_brushed", (x, 0.038, z), 0.013, 0.04, "x", 14)
            b.beveled_box("stainless_brushed", (x, 0.076, z), (0.031, 0.038, 0.042), 0.003)
            b.beveled_box("red_safety", (x, 0.063, z + 0.026), (0.023, 0.008, 0.02), 0.001)
    _batch4_door(b, "left_door", -0.333, 0.525, 0.259, 0.329, 0.817, window=True)
    _batch4_door(b, "right_door", 0.333, 0.525, 0.259, 0.329, 0.817, side=-1, window=True)
    rear = _batch4_door(b, "service_door", -0.33, 0.528, -0.259, 0.66, 0.814, face=-1)
    _batch4_label(rear, "CHARGE CART", "SERVICE PANEL", (0.337, 0.27, -0.007), 0.15, 0.039, face="-z")
    for x in (-0.30, 0.30):
        b.tube(
            "stainless_brushed",
            [(x, 0.919, -0.204), (x, 0.988, -0.204), (x, 0.988, 0.187), (x, 0.919, 0.187)],
            0.012,
            segments=12,
        )
    compartments = []
    for shelf in range(2):
        y = 0.137 + 0.36 * shelf
        b.beveled_box("powder_light_grey", (0, y - 0.009, -0.002), (0.665, 0.018, 0.49), 0.003)
        b.box("panel", (0, y + 0.247, -0.210), (0.639, 0.05, 0.031))
        for i in range(8):
            x = (i - 3.5) * 0.081
            if i > 0:
                b.beveled_box("powder_light_grey", (x - 0.0405, y + 0.147, 0.012), (0.006, 0.294, 0.401), 0.002)
            b.beveled_box("rubber", (x, y + 0.003, 0.012), (0.068, 0.006, 0.401), 0.001)
            b.box("bezel_dark", (x, y + 0.247, -0.191), (0.021, 0.013, 0.005))
            b.cylinder("led_green", (x + 0.016, y + 0.249, -0.189), 0.0024, 0.003, "z", 8)
            if b.detail == "detail":
                b.tube(
                    "plastic_matte_black",
                    [(x, y + 0.243, -0.187), (x, y + 0.229, -0.157), (x, y + 0.05, -0.157)],
                    0.0021,
                    segments=8,
                )
                for dx in (-0.027, 0.027):
                    b.cylinder("chrome", (x + dx, y + 0.242, -0.193), 0.002, 0.002, "z", 8)
            num = shelf * 8 + i + 1
            compartments.append(
                _batch4_compartment(
                    f"slot_{num:02d}",
                    f"Laptop {num:02d}",
                    "locker",
                    (72, 290, 400),
                    (x, y + 0.006, 0.012),
                    ["left_door" if x < 0 else "right_door"],
                )
            )
    _batch4_storage(
        b,
        compartments,
        [
            _batch4_hinge("left_door", "y", -109, [c["id"] for c in compartments if "left_door" in c["door_nodes"]]),
            _batch4_hinge("right_door", "y", 109, [c["id"] for c in compartments if "right_door" in c["door_nodes"]]),
            _batch4_hinge("service_door", "y", 105, []),
        ],
    )
    return b


def _batch4_tray_shell(b: Builder, w: float, d: float, h: float, wall: float, material: str) -> None:
    b.beveled_box(material, (0, wall / 2, 0), (w, wall, d), min(wall / 3, 0.004))
    for side in (-1, 1):
        b.beveled_box(material, (side * (w - wall) / 2, h / 2, 0), (wall, h, d), min(wall / 3, 0.004))
        b.beveled_box(material, (0, h / 2, side * (d - wall) / 2), (w - 2 * wall, h, wall), min(wall / 3, 0.004))


def esd_stackable_tote() -> Builder:
    """600 × 220 × 400 mm conductive Euro-footprint tote with split hinged lid."""
    b = Builder()
    _batch4_tray_shell(b, 0.6, 0.4, 0.207, 0.011, "plastic_matte_black")
    for x in (-0.274, 0.274):
        b.beveled_box("plastic_matte_grey", (x, 0.014, 0), (0.025, 0.023, 0.378), 0.003)
    for side in (-1, 1):
        for i in range(10):
            x = (i - 4.5) * 0.055
            b.beveled_box("powder_graphite", (x, 0.105, side * 0.192), (0.012, 0.174, 0.011), 0.002)
        lid = b.part("lid_left" if side < 0 else "lid_right", (side * 0.295, 0.210, 0))
        lid.beveled_box("plastic_matte_black", (-side * 0.1465, 0.003, 0), (0.292, 0.014, 0.398), 0.003)
        for z in (-0.144, 0.0, 0.144):
            lid.cylinder("stainless_brushed", (0, 0, z), 0.004, 0.02, "z", 12)
        if b.detail == "detail":
            for row in range(7):
                for col in range(5):
                    lid.beveled_box(
                        "plastic_matte_grey",
                        (-side * (0.034 + col * 0.053), -0.006, (row - 3) * 0.052),
                        (0.043, 0.004, 0.038),
                        0.001,
                    )
    _batch4_label(b, "ESD TOTE", "CONDUCTIVE 600 × 400", (0, 0.134, 0.2005), 0.119, 0.032)
    ids = ["contents"]
    _batch4_storage(
        b,
        # Usable floor between the two 25 mm runners (inner faces at x = ±0.2615).
        [_batch4_compartment("contents", "Tote", "tray", (520, 194, 376), (0, 0.011, 0), ["lid_left", "lid_right"])],
        [_batch4_hinge("lid_left", "z", 108, ids), _batch4_hinge("lid_right", "z", -108, ids)],
    )
    return b


def esd_component_organizer() -> Builder:
    """330 × 55 × 215 mm organizer with 24 removable 50 mm cell inserts."""
    b = Builder()
    _batch4_tray_shell(b, 0.330, 0.215, 0.047, 0.003, "plastic_matte_black")
    lid = b.part("lid", (0, 0.048, -0.104))
    lid.beveled_box("cabinet_glazing", (0, 0.003, 0.104), (0.329, 0.008, 0.209), 0.002)
    lid.beveled_box("plastic_matte_grey", (0, -0.003, 0.207), (0.043, 0.008, 0.007), 0.002)
    _batch4_label(lid, "24-CELL ORGANIZER", "ESD COMPONENT STORAGE", (0, 0.0075, 0.028), 0.143, 0.024, face="+y")
    compartments = []
    actuators = [_batch4_hinge("lid", "x", -105, [f"cell_{i:02d}" for i in range(1, 25)])]
    for row in range(4):
        for col in range(6):
            number = row * 6 + col + 1
            x, z = (col - 2.5) * 0.054, (row - 1.5) * 0.052
            node = b.part(f"insert_{number:02d}", (x, 0.003, z))
            _batch4_tray_shell(node, 0.0535, 0.0518, 0.036, 0.0008, "plastic_matte_grey")
            if b.detail == "detail":
                for sx in (-1, 1):
                    node.beveled_box("plastic_matte_black", (sx * 0.025, 0.019, 0), (0.002, 0.013, 0.022), 0.0006)
            compartments.append(
                _batch4_compartment(
                    f"cell_{number:02d}",
                    f"Cell {number:02d}",
                    "tray",
                    (50, 33, 50),
                    (0, 0.0008, 0),
                    ["lid"],
                    f"insert_{number:02d}",
                )
            )
            actuators.append(
                {"node": f"insert_{number:02d}", "kind": "detach", "axis": "y", "travel_m": 0.075, "requires": ["lid"]}
            )
    _batch4_storage(b, compartments, actuators)
    return b


def smd_reel_tower() -> Builder:
    """400 × 1200 × 400 mm ESD tower with slotted 7- and 13-inch reel decks.

    The decks are drawn empty: the reels are what users place there, so none is modelled inside a compartment.
    """
    b = Builder()
    for x in (-0.185, 0.185):
        for z in (-0.185, 0.185):
            b.beveled_box("powder_graphite", (x, 0.609, z), (0.03, 1.182, 0.03), 0.003)
            b.beveled_box("rubber", (x, 0.009, z), (0.03, 0.018, 0.03), 0.004)
    compartments = []
    for tier, y in enumerate((0.052, 0.425, 0.798)):
        b.beveled_box("powder_light_grey", (0, y - 0.008, 0), (0.374, 0.016, 0.381), 0.002)
        _batch4_label(b, f"REEL TIER {tier + 1}", "CONDUCTIVE STORAGE", (0, y - 0.008, 0.191), 0.144, 0.014)
        for j in range(9):
            x = (j - 4) * 0.039
            b.beveled_box("powder_graphite", (x, y + 0.022, 0), (0.009, 0.044, 0.335), 0.002)
            if b.detail == "detail":
                for z in (-0.15, -0.075, 0.0, 0.075, 0.15):
                    b.cylinder("chrome", (x, y + 0.044, z), 0.0024, 0.001, "y", 8)
        # Reels stand in the slots; anything else rests on the 44 mm dividers, up to the underside of the next
        # deck (0.313 m clear) or, on the top deck, the frame height.
        clear_mm = 310 if tier < 2 else 355
        compartments.append(
            _batch4_compartment(
                f"reels_{tier + 1}", f"Reel deck {tier + 1}", "shelf", (340, clear_mm, 348), (0, y + 0.044, -0.002), []
            )
        )
    _batch4_storage(b, compartments, [])
    return b


def rolling_hard_case() -> Builder:
    """560 × 360 × 230 mm rolling instrument case envelope with pull handle."""
    b = Builder()
    _batch4_tray_shell(b, 0.544, 0.216, 0.253, 0.012, "powder_graphite")
    _batch4_tray_shell(b, 0.512, 0.188, 0.242, 0.006, "plastic_matte_black")
    for x in (-0.228, 0.228):
        b.cylinder("rubber", (x, 0.040, -0.083), 0.040, 0.024, "x", 20)
        b.cylinder("stainless_brushed", (x, 0.040, -0.083), 0.013, 0.027, "x", 14)
    lid = b.part("lid", (0, 0.253, -0.105))
    lid.beveled_box("powder_graphite", (0, 0.054, 0.105), (0.560, 0.106, 0.220), 0.013)
    lid.beveled_box("rubber", (0, 0.002, 0.105), (0.514, 0.004, 0.186), 0.001)
    floor = 0.042
    b.beveled_box("plastic_matte_black", (0, 0.027, 0), (0.496, 0.030, 0.17), 0.002)
    for x in (-0.214, 0.224):
        b.beveled_box("plastic_matte_grey", (x, 0.054, 0), (0.052, 0.024, 0.163), 0.001)
    for z in (-0.062, 0.062):
        b.beveled_box("plastic_matte_grey", (0.005, 0.054, z), (0.386, 0.024, 0.038), 0.001)
    b.decal("foam_grid", textures.tex_storage_foam(), (0.005, floor + 0.0005, 0), 0.377, 0.083, face="+y")
    for x in (-0.172, 0.172):
        lid.beveled_box("stainless_brushed", (x, 0.014, 0.210), (0.037, 0.029, 0.005), 0.002)
        lid.beveled_box("powder_graphite", (x, 0.013, 0.214), (0.022, 0.022, 0.012), 0.003)
        for yy in (0.009, 0.025):
            lid.cylinder("chrome", (x, yy, 0.219), 0.004, 0.002, "z", 10)
        if b.detail == "detail":
            for i in range(5):
                b.cylinder("chrome", (x + (i - 2) * 0.005, 0.249, -0.105), 0.003, 0.004, "x", 10)
    b.cylinder("panel", (0.223, 0.221, 0.108), 0.010, 0.008, "z", 18)
    lid.tube(
        "rubber",
        [(-0.073, 0.070, 0.177), (-0.059, 0.069, 0.208), (0.059, 0.069, 0.208), (0.073, 0.070, 0.177)],
        0.012,
        segments=10,
    )
    handle = b.part("pull_handle", (0, 0.272, -0.101))
    for x in (-0.196, 0.196):
        b.beveled_box("plastic_matte_black", (x, 0.161, -0.101), (0.026, 0.175, 0.022), 0.003)
        handle.beveled_box("aluminum_brushed", (x, -0.095, 0), (0.013, 0.315, 0.012), 0.002)
    handle.beveled_box("rubber", (0, 0.070, 0), (0.417, 0.026, 0.027), 0.004)
    _batch4_storage(
        b,
        [_batch4_compartment("tray", "Foam tray", "tray", (370, 210, 80), (0.005, floor, 0), ["lid"])],
        [
            _batch4_hinge("lid", "x", -100, ["tray"]),
            {"node": "pull_handle", "kind": "slide", "axis": "y", "travel_m": 0.4},
        ],
    )
    return b


def lithium_battery_safe_cabinet() -> Builder:
    """600 × 1100 × 600 mm double-door charging enclosure, typical lab cabinet."""
    w, h, d = 0.6, 1.1, 0.6
    b = Builder()
    _batch4_cabinet(b, w, h - 0.035, d)
    b.beveled_box("powder_graphite", (0.188, h - 0.018, -0.19), (0.122, 0.036, 0.118), 0.004)
    b.cylinder("bezel_dark", (0.188, h - 0.004, -0.19), 0.043, 0.008, "y", 22)
    front = d / 2 - 0.018
    for sign, name in ((-1, "left"), (1, "right")):
        door = _batch4_door(b, name, sign * 0.286, 0.53, front, 0.281, 1.026, side=-sign, material="powder_light_grey")
        _batch4_label(door, "BATTERY CHARGING", "KEEP DOORS SHUT", (-sign * 0.132, 0.285, 0.007), 0.191, 0.047)
        for row in range(9):
            door.beveled_box("panel", (-sign * 0.14, -0.248 - row * 0.008, 0.007), (0.138, 0.004, 0.003), 0.001)
        if b.detail == "detail":
            for yy in (-0.363, 0.0, 0.363):
                door.cylinder("chrome", (-sign * 0.248, yy, -0.012), 0.005, 0.008, "z", 14)
                door.beveled_box("panel", (-sign * 0.251, yy - 0.014, -0.011), (0.043, 0.012, 0.006), 0.001)
    compartments = []
    for shelf, y in enumerate((0.052, 0.353, 0.654)):
        b.beveled_box("powder_graphite", (0, y - 0.010, 0), (0.571, 0.020, 0.541), 0.003)
        b.beveled_box("stainless_brushed", (0, y + 0.007, 0.264), (0.568, 0.014, 0.01), 0.002)
        for x in (-0.196, -0.064, 0.064, 0.196):
            b.beveled_box("panel", (x, y + 0.088, -0.26), (0.050, 0.048, 0.029), 0.003)
            for dx in (-0.008, 0.008):
                b.cylinder("bezel_dark", (x + dx, y + 0.084, -0.245), 0.003, 0.002, "z", 10)
            b.cylinder("stainless_brushed", (x, y + 0.098, -0.244), 0.003, 0.004, "z", 12)
        compartments.append(
            _batch4_compartment(
                f"charge_{shelf + 1}",
                f"Charging shelf {shelf + 1}",
                "shelf",
                # Clear of the outlet strip on the back wall (to z = -0.2455) and the front lip (from z = 0.259).
                (565, 275, 490),
                (0, y, 0.0075),
                ["left", "right"],
            )
        )
    ids = [item["id"] for item in compartments]
    _batch4_storage(b, compartments, [_batch4_hinge("left", "y", -112, ids), _batch4_hinge("right", "y", 112, ids)])
    return b


def esd_louvre_bin_wall() -> Builder:
    """1000 × 1000 × 200 mm louvred panel with four conductive hanging bin sizes."""
    b = Builder()
    b.beveled_box("powder_graphite", (0, 0.5, -0.083), (1.0, 1.0, 0.034), 0.009)
    for y in (0.019, 0.981):
        b.beveled_box("stainless_brushed", (0, y, -0.054), (0.969, 0.018, 0.021), 0.002)
    for row in range(18):
        yy = 0.034 + row * 0.053
        for col in range(9):
            xx = (col - 4) * 0.106
            if b.detail == "detail" or row % 2 == 0:
                b.rotated_box("steel", (xx, yy, -0.059), (0.079, 0.011, 0.015), rx=-0.31)
                if b.detail == "detail":
                    b.beveled_box("bezel_dark", (xx, yy + 0.007, -0.066), (0.08, 0.007, 0.002), 0.0005)
    compartments = []
    index = 1
    for row, (w, h, d, cols) in enumerate(
        ((0.216, 0.161, 0.165, 4), (0.184, 0.142, 0.150, 5), (0.152, 0.120, 0.126, 6), (0.118, 0.099, 0.110, 7))
    ):
        y = 0.062 + row * 0.227
        z = -0.065 + d / 2
        for col in range(cols):
            x = (col - (cols - 1) / 2) * (0.95 / cols)
            b.beveled_box("plastic_matte_black", (x, y, z), (w, 0.012, d), 0.004)
            for side in (-1, 1):
                b.beveled_box("plastic_matte_black", (x + side * (w - 0.008) / 2, y + h / 2, z), (0.008, h, d), 0.002)
            b.beveled_box("plastic_matte_black", (x, y + h / 2, -0.060), (w - 0.016, h, 0.010), 0.002)
            b.beveled_box(
                "plastic_matte_grey", (x, y + h * 0.18, z + d / 2 - 0.006), (w - 0.016, h * 0.36, 0.012), 0.002
            )
            label_z = z + d / 2 + 0.0004
            _batch4_label(b, "ESD BIN", "COMPONENTS", (x, y + h * 0.19, label_z), 0.072, 0.022)
            compartments.append(
                _batch4_compartment(
                    f"bin_{index:02d}",
                    f"Bin {index:02d}",
                    "tray",
                    (round((w - 0.016) * 1000), round((h - 0.009) * 1000), round((d - 0.022) * 1000)),
                    (x, y + 0.006, z),
                    [],
                )
            )
            index += 1
    _batch4_storage(b, compartments, [])
    return b


def co2_fire_extinguisher() -> Builder:
    """140 mm cylinder, 650 mm tall with horn and wall bracket, typical 5 kg CO₂ class."""
    b = Builder()
    x = -0.044
    b.cylinder("red_safety", (x, 0.242, 0), 0.070, 0.456, segments=36)
    b.frustum("red_safety", (x, 0.503, 0), 0.070, 0.030, 0.066, segments=36)
    b.cylinder("rubber", (x, 0.012, 0), 0.070, 0.024, segments=36)
    b.cylinder("red_safety", (x, 0.556, 0), 0.029, 0.039, segments=20)
    b.cylinder("gold", (x, 0.589, 0), 0.022, 0.035, segments=18)
    b.beveled_box("red_safety", (x - 0.020, 0.636, 0), (0.107, 0.028, 0.024), 0.004)
    b.beveled_box("panel", (x - 0.027, 0.611, 0), (0.084, 0.011, 0.024), 0.002)
    b.cylinder("stainless_brushed", (x + 0.009, 0.620, 0.011), 0.003, 0.032, "z", 12)
    b.rounded_collar(
        "chrome", (x + 0.009, 0.620, 0.030), (0.025, 0.023, 0.003), 0.008, 0.0025, axis="z", corner_segs=4
    )
    b.tube(
        "rubber",
        [(x + 0.015, 0.592, 0), (0.043, 0.575, 0), (0.086, 0.540, 0), (0.099, 0.431, 0), (0.105, 0.377, 0)],
        0.007,
        segments=12,
    )
    b.frustum("plastic_matte_black", (0.105, 0.295, 0), 0.043, 0.013, 0.173, segments=30)
    b.cylinder("bezel_dark", (0.105, 0.209, 0), 0.041, 0.003, segments=32)
    b.beveled_box("stainless_brushed", (x, 0.292, -0.080), (0.100, 0.33, 0.02), 0.004)
    for y in (0.167, 0.412):
        b.rounded_collar("powder_graphite", (x, y, 0), (0.145, 0.145, 0.010), 0.064, 0.003, axis="y", corner_segs=7)
        if b.detail == "detail":
            for xx in (x - 0.034, x + 0.034):
                b.cylinder("chrome", (xx, y, -0.069), 0.005, 0.004, "z", 16)
    b.beveled_box("red_safety", (x, 0.320, 0.061), (0.091, 0.151, 0.018), 0.008)
    b.decal("co2_safety_label", textures.tex_co2_extinguisher_label(), (x, 0.320, 0.0705), 0.085, 0.141)
    return b


STORAGE_BATCH_4: tuple[tuple[str, str, Callable[[], Builder]], ...] = (
    ("smart-key-cabinet-20", "Smart key cabinet, 20 keys", smart_key_cabinet_20),
    ("smart-key-cabinet-50", "Smart key cabinet, 50 keys", smart_key_cabinet_50),
    ("mechanical-key-cabinet-48", "Key cabinet with hook board, 48 hooks", mechanical_key_cabinet_48),
    ("smart-asset-locker-12", "Smart asset locker, 12 doors", smart_asset_locker_12),
    ("laptop-charging-cart-16", "Laptop charging cart, 16 slots", laptop_charging_cart_16),
    ("esd-stackable-tote", "ESD stackable tote with lid, 600 × 400 mm", esd_stackable_tote),
    ("esd-component-organizer", "ESD component organizer, 24 cells", esd_component_organizer),
    ("smd-reel-tower", "SMD reel storage tower", smd_reel_tower),
    ("rolling-hard-case", "Rolling hard case with pull handle", rolling_hard_case),
    ("lithium-battery-safe-cabinet", "Lithium battery charging safe cabinet", lithium_battery_safe_cabinet),
    ("esd-louvre-bin-wall", "Louvre panel with hanging bins", esd_louvre_bin_wall),
    ("esd-garment-locker", "ESD smock locker, 6 doors", esd_garment_locker),
    ("co2-fire-extinguisher", "CO₂ fire extinguisher with wall bracket", co2_fire_extinguisher),
)


@dataclass(frozen=True)
class ReferenceModel:
    key: str
    name: str
    build: Callable[[], Builder]
    surface: float = 1.0  # work-surface height as a fraction of model height


def _dcim_name(key: str) -> str:
    """Keep common equipment acronyms legible in library filters."""
    terms = {"gpu", "pc", "plc", "cdu", "ups", "dwdm", "fpga", "sff"}
    words = key.split("-")
    words[0] = words[0].capitalize()
    return "Reference · " + " ".join(
        "NVMe"
        if word.lower() == "nvme"
        else word.upper()
        if word.lower() in terms or word in {"42u", "45u", "48u"}
        else word
        for word in words
    )


REFERENCE_MODELS: tuple[ReferenceModel, ...] = (
    ReferenceModel("server-rack", "Reference · Server rack 42U", server_rack),
    *(
        ReferenceModel(key, _dcim_name(key), partial(server_rack, dimensions))
        for key, dimensions in RACK_SHELLS.items()
    ),
    *(
        ReferenceModel(key, _dcim_name(key), partial(build, key))
        for table, build in (
            (_STANDARD_RACK_DEVICES, rack_device),
            (FACILITIES, facility),
            (DESKTOPS, computer_model),
            (BOARDS, development_board),
        )
        for key in table
    ),
    ReferenceModel("lab-workbench", "Reference · Lab workbench", lab_workbench, surface=round(0.904 / 1.74, 3)),
    ReferenceModel("storage-cabinet", "Reference · Storage cabinet", storage_cabinet),
    ReferenceModel("storage-shelving", "Reference · Storage shelving", storage_shelving),
    ReferenceModel("benchtop-instrument", "Reference · Benchtop instrument", benchtop_instrument),
    ReferenceModel("computer", "Reference · Desktop computer", computer_tower),
    ReferenceModel("monitor", "Reference · Monitor", monitor),
    ReferenceModel("vesa-monitor", "Reference · Monitor (VESA mount)", vesa_monitor),
    # Embedded systems lab components
    ReferenceModel("dc-power-supply", "Reference · Programmable DC power supply", dc_power_supply),
    ReferenceModel("oscilloscope", "Reference · Mixed-signal oscilloscope", oscilloscope),
    ReferenceModel("logic-analyzer-debugger", "Reference · JTAG debugger & logic analyzer", logic_analyzer_debugger),
    ReferenceModel("embedded-dev-kit", "Reference · Embedded dev board & DUT rig", embedded_dev_kit),
    ReferenceModel("network-switch", "Reference · Managed network switch 1U", network_switch),
    ReferenceModel("hil-test-rack", "Reference · HIL test cabinet", hil_test_rack, surface=round(0.983 / 2.07, 3)),
    ReferenceModel("soldering-rework-station", "Reference · Soldering & rework station", soldering_rework_station),
    ReferenceModel("thermal-chamber", "Reference · Environmental test chamber", thermal_chamber),
    ReferenceModel("rack-ups-pdu", "Reference · Rack UPS & power distribution", rack_ups_pdu),
    ReferenceModel("rf-signal-analyzer", "Reference · RF spectrum & signal analyzer", rf_signal_analyzer),
    # Specific automotive & embedded hardware reference models
    ReferenceModel("vector-vn1630a", "Reference · Vector VN1630A CAN/LIN interface", vector_vn1630a),
    ReferenceModel("vector-vn1640a", "Reference · Vector VN1640A CAN FD/LIN interface", vector_vn1640a),
    ReferenceModel("vector-vn5610a", "Reference · Vector VN5610A Ethernet/CAN interface", vector_vn5610a),
    ReferenceModel("vector-vn5620", "Reference · Vector VN5620 Ethernet/CAN interface", vector_vn5620),
    ReferenceModel("vector-vn5650", "Reference · Vector VN5650 multi-channel Ethernet interface", vector_vn5650),
    ReferenceModel("vector-vn4610", "Reference · Vector VN4610 V2X interface", vector_vn4610),
    ReferenceModel("vector-vn7640", "Reference · Vector VN7640 multi-bus interface", vector_vn7640),
    ReferenceModel("vector-vn8914", "Reference · Vector VN8914 real-time interface", vector_vn8914),
    ReferenceModel("vector-vt-system", "Reference · Vector VT System HIL chassis", vector_vt_system),
    ReferenceModel("lauterbach-powerdebug", "Reference · Lauterbach TRACE32 PowerDebug", lauterbach_powerdebug),
    ReferenceModel("segger-jlink", "Reference · SEGGER J-Link PRO debugger", segger_jlink),
    ReferenceModel("raspberry-pi", "Reference · Raspberry Pi SBC", raspberry_pi),
    ReferenceModel("stm32-nucleo-board", "Reference · STM32 Nucleo-144 dev board", stm32_nucleo_board),
    ReferenceModel("automotive-ecu-dut", "Reference · Automotive ADAS ECU DUT", automotive_ecu_dut),
    ReferenceModel("rigol-dp831", "Reference · Rigol DP831 DC power supply", rigol_dp831),
    ReferenceModel("toellner-toe8952", "Reference · Toellner TOE 8952 DC power supply", toellner_toe8952),
    ReferenceModel("electronic-dc-load", "Reference · ITECH IT8512A+ DC electronic load", electronic_dc_load),
    ReferenceModel("waveform-generator", "Reference · Keysight 33522B waveform generator", waveform_generator),
    ReferenceModel("fluke-multimeter", "Reference · Fluke 87V digital multimeter", fluke_multimeter),
    ReferenceModel("stereo-microscope", "Reference · Trinocular PCB stereo microscope", stereo_microscope),
    ReferenceModel(
        "embedded-test-rack",
        "Reference · Mobile embedded test rack",
        embedded_test_rack,
        surface=round(0.857 / 1.98, 3),
    ),
    # Embedded bench interfaces, fixtures, and measurement accessories.
    ReferenceModel("usb-can-fd-interface", "Reference · USB CAN FD interface", usb_can_fd_interface),
    ReferenceModel("ble-development-kit", "Reference · Bluetooth LE development kit", ble_development_kit),
    ReferenceModel("current-profiler", "Reference · Embedded current profiler", current_profiler),
    ReferenceModel("industrial-usb-hub", "Reference · Industrial seven-port USB hub", industrial_usb_hub),
    ReferenceModel("pcb-assembly-holder", "Reference · PCB assembly holder", pcb_assembly_holder),
    ReferenceModel("differential-probe", "Reference · Active differential probe", differential_probe),
    ReferenceModel("source-measure-unit", "Reference · Benchtop source-measure unit", source_measure_unit),
    ReferenceModel("rf-shielded-test-box", "Reference · RF shielded test box", rf_shielded_test_box),
    ReferenceModel("handheld-thermal-camera", "Reference · Handheld thermal camera", handheld_thermal_camera),
    ReferenceModel("can-bus-breakout-box", "Reference · Automotive ECU breakout box", can_bus_breakout_box),
    ReferenceModel("programmable-ac-source", "Reference · Programmable AC/DC power source 4U", programmable_ac_source),
    ReferenceModel("vector-network-analyzer", "Reference · Vector network analyzer (VNA)", vector_network_analyzer),
    ReferenceModel(
        "hot-air-rework-station", "Reference · Hot-air SMD rework station & preheater", hot_air_rework_station
    ),
    ReferenceModel(
        "battery-cell-simulator", "Reference · Multi-channel BMS battery simulator 2U", battery_cell_simulator
    ),
    ReferenceModel("esd-fume-extractor", "Reference · Benchtop solder fume extractor", esd_fume_extractor),
    ReferenceModel("rack-kvm-console", "Reference · 1U rackmount KVM console", rack_kvm_console),
    ReferenceModel(
        "industrial-edge-gateway", "Reference · Fanless industrial edge PC & DIN gateway", industrial_edge_gateway
    ),
    ReferenceModel(
        "automotive-radar-lidar-sensor",
        "Reference · Automotive LiDAR & radar sensor DUT",
        automotive_radar_lidar_sensor,
    ),
    # Precision test, EMC compliance, thermal & prototyping lab equipment.
    ReferenceModel("lcr-impedance-meter", "Reference · Precision LCR & impedance analyzer", lcr_impedance_meter),
    ReferenceModel(
        "power-quality-analyzer", "Reference · Precision multi-channel power analyzer", power_quality_analyzer
    ),
    ReferenceModel(
        "data-acquisition-mainframe", "Reference · Modular data acquisition (DAQ) unit", data_acquisition_mainframe
    ),
    ReferenceModel("esd-simulator-gun", "Reference · IEC 61000-4-2 ESD immunity simulator", esd_simulator_gun),
    ReferenceModel("hipot-safety-tester", "Reference · AC/DC Hipot & insulation safety analyzer", hipot_safety_tester),
    ReferenceModel("rf-signal-generator", "Reference · RF & microwave vector signal generator", rf_signal_generator),
    ReferenceModel(
        "benchtop-ultrasonic-cleaner", "Reference · Digital ultrasonic PCB cleaner", benchtop_ultrasonic_cleaner
    ),
    ReferenceModel("pcb-reflow-oven", "Reference · Benchtop SMD reflow oven", pcb_reflow_oven),
    ReferenceModel("precision-decade-box", "Reference · Precision resistance decade box", precision_decade_box),
    ReferenceModel("engineering-3d-printer", "Reference · Enclosed engineering 3D printer", engineering_3d_printer),
    # Batch 2: Analytical, RF/GNSS, EV HV, vibration, PXIe HIL & prototyping lab equipment.
    ReferenceModel(
        "precision-analytical-balance",
        "Reference · Precision analytical lab balance",
        precision_analytical_balance,
    ),
    ReferenceModel("rf-power-amplifier", "Reference · Broadband RF power amplifier 3U", rf_power_amplifier),
    ReferenceModel("gnss-rf-simulator", "Reference · Multi-constellation GNSS RF simulator", gnss_rf_simulator),
    ReferenceModel("protocol-can-logger", "Reference · Automotive multi-bus data logger", protocol_can_logger),
    ReferenceModel(
        "high-voltage-dc-supply", "Reference · Bidirectional HV DC power supply 3U", high_voltage_dc_supply
    ),
    ReferenceModel(
        "benchtop-vibrating-shaker",
        "Reference · Electrodynamic vibration shaker",
        benchtop_vibrating_shaker,
    ),
    ReferenceModel("pxie-modular-chassis", "Reference · PXIe 8-slot modular HIL chassis 4U", pxie_modular_chassis),
    ReferenceModel("pcb-milling-router", "Reference · Benchtop CNC PCB prototyping mill", pcb_milling_router),
    ReferenceModel(
        "usb-pd-protocol-analyzer",
        "Reference · USB-C PD & USB4 protocol analyzer",
        usb_pd_protocol_analyzer,
    ),
    ReferenceModel("lab-label-printer", "Reference · Industrial cable & lab label printer", lab_label_printer),
    # Lab furniture components
    ReferenceModel("perforated-cleanroom-table", "Reference · Perforated cleanroom table", perforated_cleanroom_table),
    ReferenceModel(
        "mobile-tool-drawer-cabinet",
        "Reference · Mobile tool drawer cabinet",
        mobile_tool_drawer_cabinet,
        surface=0.839 / 0.857,
    ),
    ReferenceModel("electronics-dry-cabinet", "Reference · Electronics dry cabinet", electronics_dry_cabinet),
    ReferenceModel("open-frame-rack-12u", "Reference · 12U open-frame rack", open_frame_rack_12u),
    ReferenceModel("esd-assembly-table", "Reference · ESD assembly table", esd_assembly_table),
    ReferenceModel(
        "two-tier-instrument-bench",
        "Reference · Two-tier instrument bench",
        two_tier_instrument_bench,
        surface=_ASSEMBLY_TABLE_SIZE[2] / _TIERED_BENCH_HEIGHT,
    ),
    ReferenceModel("sit-stand-engineering-desk", "Reference · Sit–stand engineering desk", sit_stand_engineering_desk),
    ReferenceModel("vibration-isolation-table", "Reference · Vibration isolation table", vibration_isolation_table),
    ReferenceModel("esd-parts-bin", "Reference · ESD parts bin", esd_parts_bin),
    ReferenceModel("instrument-transit-case", "Reference · Instrument transit case", instrument_transit_case),
    ReferenceModel(
        "ventilated-equipment-locker", "Reference · Ventilated equipment locker", ventilated_equipment_locker
    ),
    ReferenceModel(
        "esd-corner-bench", "Reference · ESD L-shaped workstation", esd_corner_bench, surface=round(0.904 / 1.658, 3)
    ),
    ReferenceModel(
        "mobile-lab-cart", "Reference · Mobile instrument cart", mobile_lab_cart, surface=round(0.878 / 0.98, 3)
    ),
    ReferenceModel("fume-hood", "Reference · Lab fume hood", fume_hood, surface=round(0.922 / 2.15, 3)),
    ReferenceModel("safety-cabinet", "Reference · Flammable safety cabinet", safety_cabinet),
    ReferenceModel("lab-chair", "Reference · ESD ergonomic lab stool", lab_chair),
    ReferenceModel("component-drawer-cabinet", "Reference · ESD component drawer cabinet", component_drawer_cabinet),
    ReferenceModel(
        "cable-tray-overhead",
        "Reference · Overhead cable & power gantry",
        cable_tray_overhead,
        surface=round(0.90 / 2.20, 3),
    ),
    # Batch 3: embedded lab devices, stations and embedded racks (original designs).
    *(ReferenceModel(key, f"Reference · {name}", build) for key, name, build in EMBEDDED_BATCH_3),
    *(ReferenceModel(key, f"Reference · {name}", build) for key, name, build in RACK_ACCESSORIES_BATCH_4),
    *(ReferenceModel(key, f"Reference · {name}", build) for key, name, build in DESK_PERIPHERALS),
    ReferenceModel(
        "hil-operator-workstation",
        "Reference · HIL operator workstation",
        hil_operator_workstation,
        surface=round(_HIL_DESK_SURFACE / _HIL_DESK_HEIGHT, 3),
    ),
    *(ReferenceModel(key, f"Reference · {name}", build) for key, name, build in STORAGE_BATCH_4),
)


def build_reference_asset(model: ReferenceModel, detail: str = "room") -> tuple[bytes, dict[str, Any]]:
    """Build deterministic GLB bytes together with the normalized storage_spec (or ``{}``).

    ``detail="room"`` is the light file the room scene loads; ``"detail"`` is the close-up file.
    """
    with detail_level(detail):
        builder = model.build()
    content = builder.glb(model.key)
    spec = validate_storage_spec(builder.storage_spec) if builder.storage_spec else {}
    return content, spec


def build_glb(model: ReferenceModel) -> bytes:
    return build_reference_asset(model)[0]
