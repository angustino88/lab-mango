"""Desk peripherals: keyboards, mouse, adapters, docks, scanners and monitor mounts."""

import math
from collections.abc import Callable, Iterator
from functools import partial
from typing import Any

from .. import textures
from .builder import MATERIALS, Builder, Vec, _axis_frame, _Mesh, _rounded_rect_loop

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
