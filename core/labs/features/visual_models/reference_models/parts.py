"""Small parts drawn by several model families: connectors and rail hardware."""

from .builder import Builder

U_PITCH = 0.04445


def _usb_receptacle(b: Builder, x: float, y: float, z: float, width: float, height: float, *, face: int = 1) -> None:
    """Metal surround, dark insert, and tongue on the exposed face of a USB port."""
    b.rounded_box("chrome", (x, y, z), (width, height, 0.004), 0.0012, corner_segs=3)
    b.rounded_box(
        "cavity", (x, y, z + face * 0.0021), (width - 0.0015, height - 0.0013, 0.0003), 0.0006, corner_segs=3
    )
    b.box("usb_blue", (x, y - height * 0.12, z + face * 0.0023), (width * 0.75, height * 0.24, 0.0005))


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


def _vector_rj45(b: Builder, x: float, y: float, z: float, *, face: int = 1, compact: bool = False) -> None:
    """High-detail shielded Ethernet RJ45 cage matching VN5620 with gold contacts and link/activity LEDs."""
    s = 0.86 if compact else 1.0
    b.rounded_box("chrome", (x, y, z + face * 0.0038), (0.017 * s, 0.015 * s, 0.0076), 0.0015 * s, axis="z")
    b.box("cavity", (x, y, z + face * 0.0072), (0.013 * s, 0.011 * s, 0.0020))
    b.box("gold", (x, y + 0.0028 * s, z + face * 0.0068), (0.009 * s, 0.0020 * s, 0.0015))
    b.box("led_green", (x - 0.0052 * s, y + 0.0050 * s, z + face * 0.0044), (0.0026 * s, 0.0020 * s, 0.0018))
    b.box("led_amber", (x + 0.0052 * s, y + 0.0050 * s, z + face * 0.0044), (0.0026 * s, 0.0020 * s, 0.0018))
