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
from typing import Any

from .. import surface_maps, textures
from ..storage_spec import validate_storage_spec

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
