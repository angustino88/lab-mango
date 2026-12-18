"""Deterministic procedural PNG faceplate & LCD textures for Lab Mango 3D reference models.

All textures are rendered in-memory via Pillow (a core backend dependency) and embedded directly
into self-contained GLB v2 binary chunks with zero external URLs or runtime assets.
"""

from __future__ import annotations

import functools
import io
import math
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

_FONT_CANDIDATES_BOLD = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
)
_FONT_CANDIDATES_REG = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
)
_FONT_CANDIDATES_MONO = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
)


@functools.lru_cache(maxsize=64)
def _font_px(size: int, *, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = _FONT_CANDIDATES_MONO if mono else (_FONT_CANDIDATES_BOLD if bold else _FONT_CANDIDATES_REG)
    for path in candidates:
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def _font(size: int, *, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """The font for ``size`` decal pixels, drawn at the current decal scale."""
    return _font_px(_px(size), bold=bold, mono=mono)


def _default_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Pillow's bundled font for ``size`` decal pixels, drawn at the current decal scale."""
    return ImageFont.load_default(size=_px(size))


def _to_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


# --- Level-aware decals ---------------------------------------------------------------------------------------
#
# Every decal is drawn in its own pixel units ("decal pixels"). The room file draws them one to one, exactly as
# it always has, so room bytes never move. The close-up file draws the same artwork scaled up until its long
# edge is DETAIL_DECAL_LONG_EDGE pixels: the canvas, coordinates, line widths, radii and font sizes all scale,
# so legends are re-rendered sharp rather than resampled.

DECAL_LEVELS = ("room", "detail")
DETAIL_DECAL_LONG_EDGE = 2048
_DECAL_LEVEL: ContextVar[str] = ContextVar("labmango_decal_level", default="room")
_DECAL_SCALE: ContextVar[float] = ContextVar("labmango_decal_scale", default=1.0)


@contextmanager
def decal_level(level: str) -> Iterator[None]:
    """Draw every decal in this block for ``level``: "room" keeps today's pixels, "detail" scales up to 2048."""
    if level not in DECAL_LEVELS:
        raise ValueError(f"Unknown decal level: {level}")
    token = _DECAL_LEVEL.set(level)
    try:
        yield
    finally:
        _DECAL_LEVEL.reset(token)


def detail_scale(size: tuple[int, int]) -> float:
    """How much a decal of ``size`` room pixels grows in the close-up file (never shrinks)."""
    return max(1.0, DETAIL_DECAL_LONG_EDGE / max(size))


def _decal(fn: Callable[..., bytes]) -> Callable[..., bytes]:
    """Cache a decal per level; at "detail" draw it again with its long edge at ``DETAIL_DECAL_LONG_EDGE``."""
    room = functools.lru_cache(maxsize=None)(fn)

    @functools.lru_cache(maxsize=None)
    def detail(*args: Any, **kwargs: Any) -> bytes:
        scale = detail_scale(Image.open(io.BytesIO(room(*args, **kwargs))).size)
        if scale == 1.0:
            return room(*args, **kwargs)
        token = _DECAL_SCALE.set(scale)
        try:
            return fn(*args, **kwargs)
        finally:
            _DECAL_SCALE.reset(token)

    @functools.wraps(fn)
    def drawn(*args: Any, **kwargs: Any) -> bytes:
        return detail(*args, **kwargs) if _DECAL_LEVEL.get() == "detail" else room(*args, **kwargs)

    return drawn


def _px(value: float) -> int:
    """A whole pixel size (font, line width) at the current decal scale; exact at scale 1."""
    scale = _DECAL_SCALE.get()
    if scale == 1.0:
        return value  # type: ignore[return-value]
    return max(1, round(value * scale))


def _canvas(mode: str, size: tuple[int, int], color: Any = 0) -> Image.Image:
    """``Image.new`` for a decal of ``size`` decal pixels."""
    scale = _DECAL_SCALE.get()
    if scale == 1.0:
        return Image.new(mode, size, color)
    return Image.new(mode, (round(size[0] * scale), round(size[1] * scale)), color)


def _fit(img: Image.Image) -> Image.Image:
    """Resample an image computed per decal pixel (a smooth heat map) to the current decal scale."""
    scale = _DECAL_SCALE.get()
    if scale == 1.0:
        return img
    return img.resize((round(img.width * scale), round(img.height * scale)), Image.Resampling.BICUBIC)


def _scaled_xy(xy: Any, scale: float) -> Any:
    if isinstance(xy, (int, float)):
        return xy * scale
    return [_scaled_xy(v, scale) if isinstance(v, (list, tuple)) else v * scale for v in xy]


def _scaled_width(width: float, scale: float) -> int:
    return max(1, round(max(width, 1) * scale))


class _ScaledDraw:
    """``ImageDraw`` taking decal-pixel coordinates on a canvas drawn ``scale`` times larger."""

    def __init__(self, draw: ImageDraw.ImageDraw, scale: float) -> None:
        self._d = draw
        self._s = scale

    def rectangle(self, xy: Any, fill: Any = None, outline: Any = None, width: float = 1) -> None:
        self._d.rectangle(_scaled_xy(xy, self._s), fill, outline, _scaled_width(width, self._s))

    def ellipse(self, xy: Any, fill: Any = None, outline: Any = None, width: float = 1) -> None:
        self._d.ellipse(_scaled_xy(xy, self._s), fill, outline, _scaled_width(width, self._s))

    def rounded_rectangle(
        self, xy: Any, radius: float = 0, fill: Any = None, outline: Any = None, width: float = 1, **kwargs: Any
    ) -> None:
        self._d.rounded_rectangle(
            _scaled_xy(xy, self._s), radius * self._s, fill, outline, _scaled_width(width, self._s), **kwargs
        )

    def polygon(self, xy: Any, fill: Any = None, outline: Any = None, width: float = 1) -> None:
        self._d.polygon(_scaled_xy(xy, self._s), fill, outline, _scaled_width(width, self._s))

    def line(self, xy: Any, fill: Any = None, width: float = 0, joint: str | None = None) -> None:
        self._d.line(_scaled_xy(xy, self._s), fill, _scaled_width(width, self._s), joint)

    def arc(self, xy: Any, start: float, end: float, fill: Any = None, width: float = 1) -> None:
        self._d.arc(_scaled_xy(xy, self._s), start, end, fill, _scaled_width(width, self._s))

    def text(self, xy: Any, text: str, fill: Any = None, font: Any = None, anchor: str | None = None, **kwargs: Any):
        if font is None:
            raise ValueError("A scaled decal needs an explicit font from _font().")
        for key in ("spacing", "stroke_width"):
            if key in kwargs:
                kwargs[key] = round(kwargs[key] * self._s)
        self._d.text(_scaled_xy(xy, self._s), text, fill, font, anchor, **kwargs)

    def textbbox(self, xy: Any, text: str, font: Any = None, **kwargs: Any) -> tuple[float, float, float, float]:
        box = self._d.textbbox(_scaled_xy(xy, self._s), text, font, **kwargs)
        return tuple(v / self._s for v in box)  # type: ignore[return-value]


def _draw(img: Image.Image) -> Any:
    """``ImageDraw.Draw`` taking decal-pixel coordinates at the current decal scale."""
    scale = _DECAL_SCALE.get()
    draw = ImageDraw.Draw(img)
    return draw if scale == 1.0 else _ScaledDraw(draw, scale)


# --- Vector & Lauterbach automotive interfaces -------------------------------------------------------------


@_decal
def tex_vn1630a_top() -> bytes:
    """Vector VN1630A white top faceplate with grey/crimson bands and 5 labeled LEDs."""
    w, h = 640, 500
    img = _canvas("RGB", (w, h), (242, 244, 246))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(205, 210, 216), width=4)
    d.rectangle([48, 134, w - 48, 236], fill=(122, 126, 132))
    d.text((70, 152), "CAN-LIN 2", fill=(250, 251, 252), font=_font(62, bold=True))
    d.rectangle([48, 236, w - 48, 314], fill=(196, 16, 46))
    d.text((70, 254), "CAN/LIN Interface", fill=(252, 252, 253), font=_font(38, bold=True))
    labels = ("CH1", "CH2", "CH3", "CH4", "Status")
    led_fills = ((40, 210, 110), (40, 210, 110), (240, 175, 35), (40, 210, 110), (50, 220, 125))
    f_lbl = _font(18, bold=False)
    for i, (lbl, fill) in enumerate(zip(labels, led_fills, strict=True)):
        lx = 305 + i * 68
        ly = 398
        d.ellipse([lx - 9, ly - 9, lx + 9, ly + 9], fill=(175, 180, 186), outline=(130, 136, 142), width=2)
        d.ellipse([lx - 5, ly - 5, lx + 5, ly + 5], fill=fill)
        d.text((lx - 18 if lbl != "Status" else lx - 26, ly + 18), lbl, fill=(95, 100, 108), font=f_lbl)
    return _to_png(img)


@_decal
def tex_vn1630a_front() -> bytes:
    """Vector VN1630A matte-black front plate with crisp CH2/4, CH1/3, Sync labels."""
    w, h = 640, 192
    img = _canvas("RGB", (w, h), (22, 25, 30))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(26, bold=True)
    d.text((132, 20), "CH2/4", fill=(232, 236, 240), font=f)
    d.text((332, 20), "CH1/3", fill=(232, 236, 240), font=f)
    d.text((506, 20), "Sync", fill=(232, 236, 240), font=f)
    return _to_png(img)


@_decal
def tex_vn5620_top() -> bytes:
    """Vector VN5620 white top faceplate with bold crimson banner, BroadR-Reach specs & ETH/CAN legend."""
    w, h = 640, 620
    img = _canvas("RGB", (w, h), (242, 244, 246))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(205, 210, 216), width=4)
    d.rectangle([42, 134, w - 42, 314], fill=(196, 16, 46))
    d.text((76, 162), "ETH-T1 4", fill=(252, 252, 253), font=_font(64, bold=True))
    d.text((76, 246), "Ethernet/CAN Interface", fill=(246, 238, 240), font=_font(30, bold=False))
    specs = ("Auto Ethernet", "100BASE-T1", "1000BASE-T1", "100BASE-TX", "1000BASE-T")
    f_spec = _font(21, bold=True)
    for i, line in enumerate(specs):
        d.text((72, 344 + i * 26), line, fill=(58, 64, 72), font=f_spec)
    f_s = _font(19, bold=True)
    f_m = _font(17, bold=True)
    for i in range(4):
        ex = 114 + i * 74 + (14 if i >= 2 else 0)
        d.text((ex - 7, 502), "M", fill=(90, 96, 104), font=f_m)
        d.ellipse([ex - 7, 530, ex + 7, 544], fill=(42, 215, 115), outline=(120, 126, 132), width=2)
        d.text((ex - 5, 560), str(i + 1), fill=(52, 58, 66), font=f_s)
    d.text((54, 560), "ETH", fill=(52, 58, 66), font=f_s)
    d.text((406, 560), "CAN", fill=(52, 58, 66), font=f_s)
    for i in range(2):
        cx = 468 + i * 48
        d.ellipse([cx - 7, 530, cx + 7, 544], fill=(240, 175, 35), outline=(120, 126, 132), width=2)
        d.text((cx - 5, 560), str(5 + i), fill=(52, 58, 66), font=f_s)
    d.ellipse([562, 514, 584, 536], outline=(85, 92, 100), width=2)
    d.ellipse([566, 518, 580, 532], fill=(42, 215, 115))
    d.ellipse([562, 552, 584, 574], outline=(85, 92, 100), width=2)
    d.ellipse([566, 556, 580, 570], fill=(245, 248, 250))
    return _to_png(img)


@_decal
def tex_vn5620_front() -> bytes:
    """Vector VN5620 matte-black front bezel with ETH 1..4 and CAN 5/6 silkscreen."""
    w, h = 640, 180
    img = _canvas("RGB", (w, h), (22, 25, 30))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(21, bold=True)
    for i in range(4):
        d.text((66 + i * 94, 18), f"ETH {i + 1}", fill=(228, 232, 238), font=f)
    d.text((488, 18), "CAN 5/6", fill=(228, 232, 238), font=f)
    return _to_png(img)


@_decal
def tex_vt_system_front() -> bytes:
    """Vector VT System VT8012A 3U modular HIL chassis faceplate with 8 labeled VT blades."""
    w, h = 960, 290
    img = _canvas("RGB", (w, h), (28, 32, 38))
    d = _draw(img)
    # Top Vector header bar with crimson accent stripe.
    d.rectangle([0, 0, w, 46], fill=(22, 26, 32))
    d.rectangle([0, 46, w, 54], fill=(196, 16, 46))
    d.text((220, 13), "HIL SYSTEM  ·  12-SLOT Modular Test Chassis", fill=(208, 216, 226), font=_font(18, bold=True))
    d.text((826, 15), "SIM RT", fill=(240, 190, 60), font=_font(16, bold=True))
    # 8 individual brushed-aluminum VT modular card blades.
    blades = (
        ("SLOT 1", "RT PC", (45, 215, 115)),
        ("SLOT 2", "LOAD", (45, 215, 115)),
        ("SLOT 3", "STIM", (45, 215, 115)),
        ("SLOT 4", "DIG I/O", (245, 180, 40)),
        ("SLOT 5", "GP I/O", (45, 215, 115)),
        ("SLOT 6", "CAN-FD", (55, 205, 245)),
        ("SLOT 7", "ETH T1", (55, 205, 245)),
        ("SLOT 8", "POWER", (235, 75, 75)),
    )
    f_code = _font(15, bold=True)
    f_sub = _font(12, bold=True)
    card_w = 114
    for idx, (code, role, led_col) in enumerate(blades):
        x0 = 16 + idx * 116
        d.rectangle([x0, 62, x0 + card_w - 4, h - 14], fill=(196, 202, 210), outline=(72, 78, 88), width=2)
        d.rectangle([x0 + 2, 64, x0 + card_w - 6, 94], fill=(38, 44, 54))
        d.text((x0 + 10, 71), code, fill=(242, 246, 250), font=f_code)
        d.text((x0 + 14, 102), role, fill=(42, 48, 56), font=f_sub)
        # Status LED pair.
        d.ellipse([x0 + 16, 124, x0 + 26, 134], fill=led_col, outline=(62, 68, 76), width=1)
        d.ellipse([x0 + 36, 124, x0 + 46, 134], fill=(45, 215, 115), outline=(62, 68, 76), width=1)
        # Green Phoenix contact terminal strip graphic on lower half.
        d.rectangle([x0 + 16, 150, x0 + card_w - 20, h - 32], fill=(28, 122, 58), outline=(18, 82, 38), width=2)
        for p in range(6):
            py = 158 + p * 17
            d.ellipse([x0 + 26, py, x0 + 36, py + 10], fill=(195, 202, 208), outline=(42, 48, 54), width=1)
            d.rectangle([x0 + 44, py + 1, x0 + card_w - 28, py + 9], fill=(22, 32, 26))
    return _to_png(img)


@_decal
def tex_lauterbach_top() -> bytes:
    """Lauterbach TRACE32 PowerDebug pearl-white top deck with crisp LED legends & port silkscreen."""
    w, h = 480, 920
    img = _canvas("RGB", (w, h), (234, 236, 239))
    d = _draw(img)
    d.rounded_rectangle([12, 12, w - 12, h - 12], radius=16, outline=(202, 206, 212), width=3)
    f_sm = _font(20, bold=True)
    f_xs = _font(17, bold=True)
    d.text((394, 42), "CE", fill=(72, 78, 86), font=f_sm)
    d.text((84, 72), "A", fill=(52, 58, 66), font=f_sm)
    d.text((84, 168), "B", fill=(52, 58, 66), font=f_sm)
    d.text((126, 122), "DEBUG / TRACE  PROBE", fill=(62, 68, 76), font=f_xs)
    d.rectangle([62, 286, w - 62, 620], fill=(208, 212, 218), outline=(172, 178, 186), width=2)
    d.text((140, 678), "DEBUG PROBE  USB 3.0", fill=(68, 74, 84), font=_font(17, bold=True))
    leds = (
        ("POWER", (32, 195, 92), 728),
        ("RUNNING", (235, 155, 20), 762),
        ("DEBUG", (38, 165, 235), 796),
    )
    for label, color, ly in leds:
        d.ellipse([90, ly, 108, ly + 18], fill=color, outline=(62, 68, 76), width=2)
        d.text((122, ly - 1), label, fill=(38, 42, 48), font=f_xs)
    d.line([84, 872, 392, 872], fill=(110, 116, 126), width=2)
    d.ellipse([96, 844, 122, 870], outline=(62, 68, 76), width=2)
    d.text((130, 848), "DBG", fill=(45, 50, 58), font=f_xs)
    d.text((212, 848), "USB", fill=(45, 50, 58), font=f_xs)
    d.ellipse([300, 844, 326, 870], outline=(62, 68, 76), width=2)
    d.text((334, 840), "POWER", fill=(45, 50, 58), font=_font(15, bold=True))
    d.text((334, 858), "5.0 V", fill=(65, 72, 80), font=_font(14, bold=True))
    return _to_png(img)


# --- Debuggers & logic analyzers (Saleae Logic Pro 16, SEGGER J-Link PRO) ----------------------------------


@_decal
def tex_saleae_logic_top() -> bytes:
    """Saleae Logic Pro 16 sleek anodized charcoal aluminum pod top silkscreen."""
    w, h = 640, 480
    img = _canvas("RGB", (w, h), (34, 38, 44))
    d = _draw(img)
    d.rounded_rectangle([12, 12, w - 12, h - 12], radius=24, fill=(38, 42, 50), outline=(66, 74, 86), width=3)
    # Subtle brushed diagonal highlight stripe.
    d.line([36, 98, w - 36, 98], fill=(64, 72, 84), width=2)
    d.text((246, 48), "LOGIC 16", fill=(95, 198, 245), font=_font(28, bold=True))
    d.text((48, 124), "16-Channel Digital & Analog Logic Analyzer", fill=(176, 186, 200), font=_font(20, bold=False))
    d.text(
        (48, 156), "500 MS/s Digital  ·  50 MS/s Analog  ·  USB 3.0", fill=(132, 144, 160), font=_font(17, bold=True)
    )
    # Subtle minimalist Saleae waveform emblem center.
    pts = [
        (64, 256),
        (138, 256),
        (138, 208),
        (222, 208),
        (222, 286),
        (312, 286),
        (312, 224),
        (410, 224),
        (410, 256),
        (576, 256),
    ]
    d.line(pts, fill=(68, 185, 240), width=4)
    # Status RGB LED dot.
    d.ellipse([546, 48, 566, 68], fill=(45, 215, 120), outline=(140, 150, 162), width=2)
    # Front-edge pinout silkscreen above the 2x8 headers (+Z bottom).
    d.line([36, 368, w - 36, 368], fill=(64, 72, 84), width=2)
    f_ch = _font(17, bold=True, mono=True)
    for i in range(8):
        d.text((54 + i * 32, 386), str(i), fill=(224, 232, 240), font=f_ch)
        d.text((342 + i * 32, 386), str(i + 8), fill=(224, 232, 240), font=f_ch)
    d.text((104, 422), "CH 0 - 7   (GND BELOW)", fill=(142, 154, 170), font=_font(16, bold=True))
    d.text((388, 422), "CH 8 - 15  (GND BELOW)", fill=(142, 154, 170), font=_font(16, bold=True))
    return _to_png(img)


@_decal
def tex_segger_jlink_top() -> bytes:
    """Debug probe with a signal trace above the interface and link legends."""
    w, h = 640, 420
    img = _canvas("RGB", (w, h), (22, 25, 30))
    d = _draw(img)
    d.rounded_rectangle([24, 24, w - 24, h - 24], radius=24, fill=(226, 233, 236), outline=(42, 48, 56), width=4)
    # Three clock pulses with a common baseline.
    for x in (56, 232, 408):
        d.line(
            [(x, 146), (x + 44, 146), (x + 44, 78), (x + 132, 78), (x + 132, 146), (x + 176, 146)],
            fill=(14, 138, 68),
            width=9,
        )
    d.text((56, 206), "SWD PROBE", fill=(24, 30, 38), font=_font(52, bold=True))
    d.text((58, 274), "JTAG / SWD  ·  USB + 100M Ethernet", fill=(72, 80, 92), font=_font(20, bold=True))
    # Bottom status LED legends.
    d.line([54, 326, w - 54, 326], fill=(195, 204, 212), width=2)
    d.ellipse([60, 344, 80, 364], fill=(42, 215, 110), outline=(72, 80, 88), width=2)
    d.text((92, 344), "TARGET / LINK", fill=(58, 66, 76), font=_font(17, bold=True))
    return _to_png(img)


# --- Power supplies, Electronic Load, DMM, Oscilloscope, AWG, RF Spectrum Analyzer -------------------------


@_decal
def tex_keysight_psu_front() -> bytes:
    """Keysight E36312A triple-output programmable DC power supply front bezel & 4.3-inch TFT."""
    w, h = 840, 460
    img = _canvas("RGB", (w, h), (38, 42, 48))
    d = _draw(img)
    d.rounded_rectangle([8, 8, w - 8, h - 8], radius=16, fill=(46, 51, 59), outline=(92, 98, 110), width=4)
    # Keysight signature top header with subtle crimson accent pulse bar.
    d.rectangle([28, 22, 168, 28], fill=(214, 28, 48))
    d.text((178, 36), "PS-3   Triple Output Programmable DC Supply", fill=(184, 194, 208), font=_font(18, bold=True))
    # Bright 4.3-inch color TFT bay.
    d.rounded_rectangle([28, 72, 476, 304], radius=8, fill=(8, 13, 22), outline=(22, 26, 32), width=4)
    d.rectangle([34, 78, 470, 102], fill=(22, 32, 48))
    d.text((44, 82), "3-CH TRACKING   OVP/OCP ARMED   LAN · USB", fill=(185, 210, 236), font=_font(14, bold=True))
    cols = (
        (40, "1", "06.000", "0.850", "5.10 W", (252, 212, 48), "CV"),
        (184, "2", "+25.00", "0.420", "10.5 W", (65, 232, 128), "CV"),
        (328, "3", "-25.00", "0.120", "3.00 W", (58, 218, 248), "CV"),
    )
    for x0, ch, v_txt, a_txt, w_txt, col, mode in cols:
        d.rounded_rectangle([x0, 110, x0 + 134, 270], radius=6, fill=(14, 22, 34), outline=col, width=2)
        d.rectangle([x0 + 2, 112, x0 + 132, 136], fill=col)
        d.text((x0 + 10, 115), f"CH {ch}", fill=(12, 16, 22), font=_font(16, bold=True))
        d.text((x0 + 96, 116), mode, fill=(12, 16, 22), font=_font(15, bold=True))
        d.text((x0 + 10, 148), v_txt, fill=col, font=_font(24, bold=True, mono=True))
        d.text((x0 + 110, 156), "V", fill=(180, 195, 210), font=_font(14, bold=True))
        d.text((x0 + 14, 192), a_txt, fill=(238, 244, 250), font=_font(22, bold=True, mono=True))
        d.text((x0 + 110, 200), "A", fill=(180, 195, 210), font=_font(14, bold=True))
        d.text((x0 + 16, 236), w_txt, fill=(148, 168, 190), font=_font(15, bold=True, mono=True))
    for i, lbl in enumerate(("Meter", "Track", "List", "Log", "Store", "Util")):
        sx = 40 + i * 72
        d.rectangle([sx, 276, sx + 64, 296], fill=(32, 46, 68))
        d.text((sx + 10, 279), lbl, fill=(215, 228, 242), font=_font(13, bold=True))
    # Right rotary dials & channel buttons.
    d.ellipse([508, 102, 608, 202], fill=(28, 32, 38), outline=(105, 114, 126), width=3)
    d.text((524, 212), "VOLTAGE", fill=(180, 190, 204), font=_font(14, bold=True))
    d.ellipse([636, 102, 736, 202], fill=(28, 32, 38), outline=(105, 114, 126), width=3)
    d.text((652, 212), "CURRENT", fill=(180, 190, 204), font=_font(14, bold=True))
    for i, (lbl, col) in enumerate(
        (("ALL ON", (42, 185, 95)), ("CH1", (252, 212, 48)), ("CH2", (65, 232, 128)), ("CH3", (58, 218, 248)))
    ):
        bx = 508 + i * 76
        d.rounded_rectangle([bx, 252, bx + 66, 292], radius=5, fill=(64, 72, 84), outline=col, width=2)
        d.text((bx + 10 if len(lbl) > 3 else bx + 16, 263), lbl, fill=(242, 246, 250), font=_font(14, bold=True))
    # Bottom terminal legends.
    d.line([28, 326, w - 28, 326], fill=(84, 92, 106), width=2)
    d.text((40, 336), "POWER", fill=(186, 196, 210), font=_font(14, bold=True))
    d.text((192, 336), "CH1  6V / 5A", fill=(252, 212, 48), font=_font(15, bold=True))
    d.text((388, 336), "GND", fill=(110, 225, 145), font=_font(15, bold=True))
    d.text((488, 336), "CH2  +25V / 1A", fill=(65, 232, 128), font=_font(15, bold=True))
    d.text((674, 336), "CH3  -25V", fill=(58, 218, 248), font=_font(15, bold=True))
    return _to_png(img)


@_decal
def tex_rigol_dp831_front() -> bytes:
    """Rigol DP831A/DP831 triple-output programmable DC power supply front bezel & color TFT."""
    w, h = 800, 460
    img = _canvas("RGB", (w, h), (42, 46, 54))
    d = _draw(img)
    d.rounded_rectangle([8, 8, w - 8, h - 8], radius=18, fill=(52, 57, 66), outline=(88, 95, 108), width=4)
    d.text((152, 28), "PSU-3", fill=(245, 195, 45), font=_font(24, bold=True))
    d.text((248, 31), "Programmable DC Power Supply", fill=(168, 178, 192), font=_font(18, bold=False))
    d.rounded_rectangle([32, 68, 434, 304], radius=8, fill=(10, 16, 26), outline=(22, 26, 32), width=4)
    d.rectangle([38, 74, 428, 100], fill=(24, 38, 60))
    d.text((48, 79), "CH1: +8V/5A   CH2: +30V/2A   CH3: -30V/2A", fill=(185, 215, 245), font=_font(14, bold=True))
    ch_specs = (
        (44, "CH1", "+08.000", "0.500", "4.00W", (250, 210, 55), True),
        (172, "CH2", "+12.000", "1.250", "15.0W", (65, 225, 245), True),
        (300, "CH3", "-12.000", "0.000", "0.00W", (235, 105, 195), False),
    )
    for x0, ch, volts, amps, watts, col, on in ch_specs:
        d.rounded_rectangle([x0, 108, x0 + 120, 266], radius=6, fill=(18, 28, 44), outline=col, width=2)
        d.rectangle([x0 + 2, 110, x0 + 118, 134], fill=col)
        d.text((x0 + 8, 114), ch, fill=(12, 16, 24), font=_font(16, bold=True))
        d.text((x0 + 78, 115), "ON" if on else "OFF", fill=(12, 16, 24), font=_font(14, bold=True))
        d.text((x0 + 8, 146), volts, fill=col, font=_font(22, bold=True, mono=True))
        d.text((x0 + 96, 152), "V", fill=(175, 190, 210), font=_font(14, bold=True))
        d.text((x0 + 12, 188), amps, fill=(235, 242, 250), font=_font(20, bold=True, mono=True))
        d.text((x0 + 96, 194), "A", fill=(175, 190, 210), font=_font(14, bold=True))
        d.text((x0 + 14, 232), watts, fill=(140, 165, 190), font=_font(15, bold=True, mono=True))
    for i, lbl in enumerate(("Store", "Timer", "OCP", "OVP", "Utility")):
        sx = 44 + i * 76
        d.rectangle([sx, 274, sx + 68, 296], fill=(34, 52, 78))
        d.text((sx + 10, 278), lbl, fill=(215, 230, 245), font=_font(13, bold=True))
    d.ellipse([468, 102, 570, 204], fill=(32, 36, 42), outline=(105, 115, 128), width=3)
    d.text((488, 214), "ADJUST", fill=(175, 185, 198), font=_font(14, bold=True))
    keys = (("7", "8", "9"), ("4", "5", "6"), ("1", "2", "3"), (".", "0", "OK"))
    for r, row in enumerate(keys):
        for c, k in enumerate(row):
            kx = 602 + c * 52
            ky = 92 + r * 44
            d.rounded_rectangle(
                [kx, ky, kx + 42, ky + 34], radius=5, fill=(76, 84, 96), outline=(115, 124, 138), width=1
            )
            d.text((kx + 14 if len(k) == 1 else kx + 8, ky + 8), k, fill=(242, 246, 252), font=_font(16, bold=True))
    d.line([32, 326, w - 32, 326], fill=(82, 90, 104), width=2)
    d.text((46, 336), "POWER", fill=(185, 195, 208), font=_font(14, bold=True))
    d.text((196, 336), "CH1  +8V / 5A", fill=(250, 210, 55), font=_font(15, bold=True))
    d.text((386, 336), "GND", fill=(110, 225, 145), font=_font(15, bold=True))
    d.text((484, 336), "CH2  +30V / 2A", fill=(65, 225, 245), font=_font(15, bold=True))
    d.text((640, 336), "CH3  -30V", fill=(235, 105, 195), font=_font(15, bold=True))
    return _to_png(img)


@_decal
def tex_toellner_8952_front() -> bytes:
    """Toellner TOE 8952 low-profile German laboratory DC power supply front panel."""
    w, h = 960, 310
    img = _canvas("RGB", (w, h), (222, 224, 226))
    d = _draw(img)
    d.rounded_rectangle([6, 6, w - 6, h - 6], radius=10, fill=(216, 219, 222), outline=(145, 150, 158), width=4)
    d.rectangle([18, 16, w - 18, 56], fill=(38, 44, 54))
    d.text((206, 26), "LPS 32V", fill=(248, 195, 45), font=_font(22, bold=True))
    d.text((352, 28), "Laboratory Power Supply   0 - 32 V / 0 - 5 A", fill=(190, 200, 212), font=_font(17, bold=False))
    d.rounded_rectangle([24, 72, 464, 228], radius=8, fill=(18, 22, 28), outline=(72, 78, 88), width=3)
    d.rectangle([38, 88, 232, 180], fill=(8, 18, 12), outline=(42, 54, 48), width=2)
    d.text((50, 106), "13.80", fill=(65, 245, 125), font=_font(50, bold=True, mono=True))
    d.text((204, 144), "V", fill=(115, 225, 150), font=_font(22, bold=True))
    d.text((42, 190), "VOLTAGE  U [V]      CV", fill=(155, 225, 175), font=_font(15, bold=True))
    d.ellipse([212, 192, 226, 206], fill=(55, 235, 115))
    d.rectangle([254, 88, 448, 180], fill=(18, 12, 6), outline=(54, 46, 38), width=2)
    d.text((266, 106), "02.45", fill=(255, 180, 42), font=_font(50, bold=True, mono=True))
    d.text((422, 144), "A", fill=(235, 185, 95), font=_font(22, bold=True))
    d.text((258, 190), "CURRENT  I [A]      CC", fill=(230, 195, 130), font=_font(15, bold=True))
    d.ellipse([428, 192, 442, 206], fill=(90, 75, 50))
    for cx, title in ((560, "VOLTAGE"), (710, "CURRENT")):
        d.arc([cx - 50, 96, cx + 50, 196], start=135, end=405, fill=(75, 82, 92), width=3)
        d.text((cx - 38, 206), title, fill=(45, 50, 58), font=_font(16, bold=True))
    for i, lbl in enumerate(("OUTPUT", "OVP", "SENSE", "LOCAL")):
        bx = 816
        by = 78 + i * 38
        d.rounded_rectangle([bx, by, bx + 114, by + 28], radius=4, fill=(68, 76, 88), outline=(42, 48, 56), width=2)
        d.text((bx + 20, by + 6), lbl, fill=(238, 242, 248), font=_font(14, bold=True))
    d.line([24, 242, w - 24, 242], fill=(140, 146, 156), width=2)
    d.text((48, 254), "POWER", fill=(48, 54, 62), font=_font(15, bold=True))
    d.text((532, 254), "+ SENSE", fill=(185, 32, 42), font=_font(15, bold=True))
    d.text((642, 254), "+ OUT", fill=(185, 32, 42), font=_font(16, bold=True))
    d.text((734, 254), "PE", fill=(35, 138, 65), font=_font(16, bold=True))
    d.text((814, 254), "- OUT", fill=(35, 42, 52), font=_font(16, bold=True))
    return _to_png(img)


@_decal
def tex_dc_load_front() -> bytes:
    """ITECH IT8511A+ / Rigol DL3021 Programmable DC Electronic Load front panel."""
    w, h = 840, 420
    img = _canvas("RGB", (w, h), (34, 38, 44))
    d = _draw(img)
    d.rounded_rectangle([8, 8, w - 8, h - 8], radius=14, fill=(40, 45, 52), outline=(84, 92, 104), width=4)
    d.text(
        (132, 25),
        "EL-300   Programmable DC Electronic Load   150V / 30A / 300W",
        fill=(176, 188, 204),
        font=_font(17, bold=True),
    )
    # Bright VFD/TFT telemetry screen upper-left.
    d.rounded_rectangle([28, 62, 476, 258], radius=8, fill=(8, 16, 22), outline=(62, 74, 88), width=3)
    d.rectangle([34, 68, 470, 96], fill=(18, 44, 56))
    d.text(
        (46, 73),
        "CC MODE   ·   INPUT ON   ·   SENSE INT   ·   RANGE 30A",
        fill=(110, 232, 245),
        font=_font(14, bold=True),
    )
    d.text((46, 112), "12.002", fill=(68, 242, 175), font=_font(44, bold=True, mono=True))
    d.text((226, 132), "V", fill=(125, 225, 190), font=_font(22, bold=True))
    d.text((274, 112), "05.000", fill=(252, 198, 52), font=_font(44, bold=True, mono=True))
    d.text((442, 132), "A", fill=(235, 195, 98), font=_font(22, bold=True))
    d.line([42, 178, 462, 178], fill=(32, 54, 68), width=2)
    d.text((48, 194), "60.01 W", fill=(95, 212, 248), font=_font(30, bold=True, mono=True))
    d.text((246, 194), "2.400 \u03a9", fill=(210, 224, 240), font=_font(30, bold=True, mono=True))
    # Mode key cluster below screen.
    for i, (lbl, active) in enumerate(
        (("CC", True), ("CV", False), ("CR", False), ("CP", False), ("TRAN", False), ("LIST", False))
    ):
        bx = 30 + i * 74
        d.rounded_rectangle(
            [bx, 276, bx + 64, 314],
            radius=5,
            fill=(36, 128, 168) if active else (62, 70, 82),
            outline=(112, 122, 136),
            width=2,
        )
        d.text((bx + 12 if len(lbl) > 2 else bx + 20, 286), lbl, fill=(246, 250, 252), font=_font(15, bold=True))
    # Right keypad + ON/OFF illuminated button legend.
    keys = (("7", "8", "9"), ("4", "5", "6"), ("1", "2", "3"), (".", "0", "ENT"))
    for r, row in enumerate(keys):
        for c, k in enumerate(row):
            kx = 626 + c * 58
            ky = 74 + r * 46
            d.rounded_rectangle(
                [kx, ky, kx + 48, ky + 36], radius=5, fill=(68, 76, 88), outline=(108, 118, 132), width=1
            )
            d.text((kx + 16 if len(k) == 1 else kx + 8, ky + 9), k, fill=(240, 244, 250), font=_font(16, bold=True))
    d.rounded_rectangle([510, 214, 598, 258], radius=6, fill=(32, 152, 78), outline=(110, 232, 150), width=2)
    d.text((520, 228), "ON / OFF", fill=(248, 252, 248), font=_font(15, bold=True))
    # Bottom heavy-duty high-current terminal legends.
    d.line([28, 330, w - 28, 330], fill=(78, 86, 98), width=2)
    d.text((48, 342), "POWER", fill=(182, 192, 206), font=_font(14, bold=True))
    d.text((494, 340), "SENSE +/-", fill=(195, 205, 218), font=_font(14, bold=True))
    d.text((624, 340), "INPUT + (30A)", fill=(232, 76, 76), font=_font(15, bold=True))
    d.text((748, 340), "INPUT -", fill=(210, 218, 228), font=_font(15, bold=True))
    return _to_png(img)


@_decal
def tex_awg_front() -> bytes:
    """Keysight 33500B / Rigol DG4000 dual-channel arbitrary waveform generator front panel."""
    w, h = 840, 400
    img = _canvas("RGB", (w, h), (38, 43, 50))
    d = _draw(img)
    d.rounded_rectangle([8, 8, w - 8, h - 8], radius=16, fill=(46, 52, 60), outline=(92, 100, 114), width=4)
    d.rectangle([28, 20, 152, 25], fill=(214, 28, 48))
    d.text((168, 32), "WG-2   30 MHz Arbitrary Waveform Generator", fill=(186, 196, 210), font=_font(17, bold=True))
    # Dual-channel waveform preview TFT.
    d.rounded_rectangle([28, 66, 464, 286], radius=8, fill=(9, 15, 26), outline=(24, 28, 36), width=4)
    # CH1 Yellow Sine panel.
    d.rounded_rectangle([38, 76, 454, 174], radius=5, fill=(14, 24, 38), outline=(248, 208, 48), width=2)
    d.rectangle([40, 78, 120, 102], fill=(248, 208, 48))
    d.text((48, 81), "CH1 ON", fill=(14, 18, 24), font=_font(15, bold=True))
    d.text((132, 80), "SINE   1.00000 kHz   5.00 Vpp   HiZ", fill=(248, 215, 78), font=_font(15, bold=True, mono=True))
    pts_sin = [(52 + x, int(138 - 22 * math.sin(x * 0.055))) for x in range(0, 384, 3)]
    d.line(pts_sin, fill=(248, 208, 48), width=3)
    # CH2 Cyan Pulse panel.
    d.rounded_rectangle([38, 182, 454, 276], radius=5, fill=(14, 24, 38), outline=(52, 218, 248), width=2)
    d.rectangle([40, 184, 120, 208], fill=(52, 218, 248))
    d.text((48, 187), "CH2 ON", fill=(14, 18, 24), font=_font(15, bold=True))
    d.text((132, 186), "PULSE  100.00 kHz   3.30 Vpp   50%", fill=(95, 228, 248), font=_font(15, bold=True, mono=True))
    pts_sq = [(52 + x, 224 if (x // 32) % 2 == 0 else 260) for x in range(0, 384, 2)]
    d.line(pts_sq, fill=(52, 218, 248), width=3)
    # Waveform type softkey grid & right keypad.
    for i, wf in enumerate(("Sine", "Square", "Ramp", "Pulse", "Noise", "Arb")):
        wx = 488 + (i % 3) * 62
        wy = 76 + (i // 3) * 44
        d.rounded_rectangle([wx, wy, wx + 54, wy + 34], radius=5, fill=(66, 74, 88), outline=(108, 118, 134), width=1)
        d.text((wx + 8, wy + 9), wf, fill=(236, 242, 248), font=_font(13, bold=True))
    d.ellipse([696, 86, 792, 182], fill=(28, 32, 38), outline=(105, 114, 128), width=3)
    d.text((718, 192), "ADJUST", fill=(182, 192, 204), font=_font(13, bold=True))
    # Bottom BNC output callouts.
    d.line([28, 304, w - 28, 304], fill=(82, 90, 104), width=2)
    d.text((44, 316), "POWER", fill=(184, 194, 208), font=_font(14, bold=True))
    d.text((476, 316), "SYNC", fill=(190, 200, 214), font=_font(14, bold=True))
    d.text((572, 316), "CH1 OUT 50\u03a9", fill=(248, 208, 48), font=_font(14, bold=True))
    d.text((698, 316), "CH2 OUT 50\u03a9", fill=(52, 218, 248), font=_font(14, bold=True))
    return _to_png(img)


@_decal
def tex_dmm_front() -> bytes:
    """Keysight 34461A / Fluke 8846A 6.5-Digit Benchtop Digital Multimeter front panel."""
    w, h = 860, 340
    img = _canvas("RGB", (w, h), (40, 45, 52))
    d = _draw(img)
    d.rounded_rectangle([8, 8, w - 8, h - 8], radius=14, fill=(46, 52, 60), outline=(92, 100, 114), width=4)
    d.rectangle([28, 18, 146, 23], fill=(214, 28, 48))
    d.text(
        (156, 30),
        "DM-6   6\u00bd Digit Precision Digital Multimeter",
        fill=(186, 196, 210),
        font=_font(17, bold=True),
    )
    # High-contrast numeric Truevolt display.
    d.rounded_rectangle([28, 62, 502, 238], radius=8, fill=(9, 15, 25), outline=(22, 26, 34), width=4)
    d.rectangle([34, 68, 496, 94], fill=(20, 36, 56))
    d.text(
        (46, 73),
        "DC VOLTAGE   ·   AUTO 10V   ·   10 PLC   ·   10G\u03a9",
        fill=(168, 212, 244),
        font=_font(14, bold=True),
    )
    d.text((46, 114), "+12.00428", fill=(68, 232, 248), font=_font(56, bold=True, mono=True))
    d.text((394, 142), "V DC", fill=(180, 224, 242), font=_font(26, bold=True))
    # Mini bar-trend indicator below digits.
    d.rectangle([48, 198, 480, 212], fill=(20, 32, 48), outline=(48, 72, 98), width=1)
    d.rectangle([50, 200, 312, 210], fill=(56, 218, 148))
    d.text(
        (48, 216),
        "Min: +11.9981V    Avg: +12.0039V    Max: +12.0064V",
        fill=(142, 168, 196),
        font=_font(13, bold=True, mono=True),
    )
    # Measurement function keys below display.
    for i, (lbl, act) in enumerate(
        (
            ("DCV", True),
            ("ACV", False),
            ("DCI", False),
            ("\u03a9 2W", False),
            ("\u03a9 4W", False),
            ("Freq", False),
            ("Cont", False),
        )
    ):
        bx = 30 + i * 68
        d.rounded_rectangle(
            [bx, 254, bx + 60, 294],
            radius=5,
            fill=(32, 124, 172) if act else (66, 74, 86),
            outline=(112, 122, 136),
            width=1,
        )
        d.text((bx + 10, 266), lbl, fill=(244, 248, 252), font=_font(14, bold=True))
    # Right side safety jack labeling (4W Sense + Input HI/LO + 10A Fused).
    d.rounded_rectangle([526, 62, w - 26, 294], radius=8, fill=(56, 63, 74), outline=(92, 102, 116), width=2)
    d.text((544, 72), "4W SENSE", fill=(210, 218, 230), font=_font(14, bold=True))
    d.text((662, 72), "INPUT  HI", fill=(238, 86, 86), font=_font(14, bold=True))
    d.text((766, 72), "CAT II", fill=(246, 204, 52), font=_font(14, bold=True))
    d.text((548, 174), "SENSE LO", fill=(195, 204, 216), font=_font(14, bold=True))
    d.text((664, 174), "INPUT  LO", fill=(210, 218, 230), font=_font(14, bold=True))
    d.text((766, 174), "10A MAX", fill=(238, 86, 86), font=_font(14, bold=True))
    return _to_png(img)


@_decal
def tex_fluke_dmm_front() -> bytes:
    """Fluke 87V industrial handheld True-RMS multimeter front face (LCD, keys, rotary dial & jacks)."""
    w, h = 420, 860
    img = _canvas("RGB", (w, h), (52, 56, 62))
    d = _draw(img)
    d.rounded_rectangle([14, 14, w - 14, h - 14], radius=28, fill=(58, 62, 70), outline=(36, 40, 46), width=4)
    # Iconic Fluke yellow brand badge top-left.
    d.rectangle([38, 38, 180, 74], fill=(245, 192, 18))
    d.text((196, 44), "87V", fill=(242, 246, 250), font=_font(26, bold=True))
    d.text((258, 50), "TRUE RMS", fill=(190, 198, 210), font=_font(15, bold=True))
    # Backlit LCD display.
    d.rounded_rectangle([38, 92, w - 38, 282], radius=10, fill=(142, 168, 148), outline=(28, 32, 36), width=5)
    d.text((54, 106), "AUTO   DC   TRUE RMS", fill=(24, 34, 28), font=_font(15, bold=True))
    d.text((54, 136), "12.04", fill=(18, 26, 22), font=_font(72, bold=True, mono=True))
    d.text((314, 166), "V", fill=(18, 26, 22), font=_font(36, bold=True))
    # Analog bar graph at bottom of LCD.
    for i in range(22):
        bx = 54 + i * 14
        bh = 16 if i % 5 == 0 else 10
        d.rectangle([bx, 252 - bh, bx + 8, 252], fill=(24, 34, 28) if i < 14 else (112, 134, 118))
    # 4 yellow/grey function softkeys.
    keys = (
        ("2nd", (245, 192, 18), (22, 24, 28)),
        ("MIN", (82, 88, 98), (238, 242, 246)),
        ("RNG", (82, 88, 98), (238, 242, 246)),
        ("HOLD", (82, 88, 98), (238, 242, 246)),
    )
    for i, (lbl, bg, fg) in enumerate(keys):
        kx = 42 + i * 86
        d.rounded_rectangle([kx, 304, kx + 76, 348], radius=8, fill=bg, outline=(32, 36, 42), width=2)
        d.text((kx + 12, 318), lbl, fill=fg, font=_font(16, bold=True))
    # Rotary dial scale legends around center (210, 504).
    cx, cy = 210, 504
    d.ellipse([cx - 108, cy - 108, cx + 108, cy + 108], fill=(46, 50, 56), outline=(88, 96, 108), width=3)
    dial_marks = (
        (-135, "OFF"),
        (-102, "V~"),
        (-68, "V="),
        (-34, "mV"),
        (0, "\u03a9"),
        (34, "mA"),
        (68, "\u03bcA"),
    )
    f_dial = _font(18, bold=True)
    for deg, lbl in dial_marks:
        rad = math.radians(deg - 90)
        tx = int(cx + 134 * math.cos(rad)) - 18
        ty = int(cy + 134 * math.sin(rad)) - 10
        d.text((tx, ty), lbl, fill=(245, 192, 18) if lbl == "V=" else (232, 236, 242), font=f_dial)
    # Bottom 4 safety terminal legends.
    d.line([36, 682, w - 36, 682], fill=(92, 98, 110), width=2)
    jacks = (("10A", (235, 78, 78)), ("mA", (235, 78, 78)), ("COM", (215, 222, 230)), ("V \u03a9", (235, 78, 78)))
    for i, (lbl, col) in enumerate(jacks):
        jx = 56 + i * 88
        d.text((jx, 700), lbl, fill=col, font=_font(18, bold=True))
    d.text((76, 804), "CAT IV 600V  ·  CAT III 1000V", fill=(245, 192, 18), font=_font(15, bold=True))
    return _to_png(img)


@_decal
def tex_oscilloscope_screen() -> bytes:
    """4-channel mixed-signal oscilloscope display with graticule, real waveforms & CAN/SPI trigger bar."""
    w, h = 768, 480
    img = _canvas("RGB", (w, h), (7, 13, 24))
    d = _draw(img)
    d.rectangle([0, 0, w, 34], fill=(16, 28, 48))
    d.rectangle([10, 6, 68, 28], fill=(24, 155, 82))
    d.text((19, 9), "RUN", fill=(245, 252, 248), font=_font(15, bold=True))
    d.text(
        (84, 9),
        "5.00 GS/s   100 us/div   Trig: CH1 Rising 1.65V   CAN-FD",
        fill=(195, 220, 242),
        font=_font(15, bold=True),
    )
    gx0, gy0, gx1, gy1 = 20, 44, w - 20, h - 46
    d.rectangle([gx0, gy0, gx1, gy1], fill=(9, 17, 30), outline=(42, 64, 92), width=2)
    for i in range(1, 10):
        x = gx0 + int((gx1 - gx0) * i / 10)
        d.line([x, gy0, x, gy1], fill=(24, 42, 66), width=1)
    for j in range(1, 8):
        y = gy0 + int((gy1 - gy0) * j / 8)
        d.line([gx0, y, gx1, y], fill=(24, 42, 66), width=1)
    cx, cy = (gx0 + gx1) // 2, (gy0 + gy1) // 2
    d.line([cx, gy0, cx, gy1], fill=(44, 72, 104), width=2)
    d.line([gx0, cy, gx1, cy], fill=(44, 72, 104), width=2)
    span = gx1 - gx0
    pts1 = [
        (gx0 + px, int(gy0 + 82 + 42 * math.sin(px * 0.055) * (0.75 + 0.25 * math.cos(px * 0.011))))
        for px in range(0, span, 2)
    ]
    d.line(pts1, fill=(252, 215, 48), width=3)
    pts2 = []
    for px in range(0, span, 3):
        bit = ((px // 18) * 7 + (px // 31)) % 3 == 0
        level = 175 if (120 < px < 610 and bit) else 212
        pts2.append((gx0 + px, gy0 + level))
    d.line(pts2, fill=(45, 224, 248), width=3)
    pts3 = [(gx0 + px, int(gy0 + 286 - 52 * math.exp(-px * 0.005) * math.sin(px * 0.08))) for px in range(0, span, 2)]
    d.line(pts3, fill=(238, 92, 196), width=3)
    pts4 = [(gx0 + px, gy0 + (342 if (px // 24) % 2 == 0 else 372)) for px in range(0, span, 2)]
    d.line(pts4, fill=(58, 232, 128), width=3)
    d.rectangle([0, h - 38, w, h], fill=(14, 24, 42))
    badges = (
        ("CH1 2.0V", (252, 215, 48)),
        ("CH2 1.0V", (45, 224, 248)),
        ("CH3 500mV", (238, 92, 196)),
        ("CH4 3.3V", (58, 232, 128)),
    )
    for i, (txt, col) in enumerate(badges):
        bx = 16 + i * 144
        d.rounded_rectangle([bx, h - 32, bx + 130, h - 6], radius=4, fill=(22, 34, 54), outline=col, width=2)
        d.text((bx + 12, h - 28), txt, fill=col, font=_font(15, bold=True))
    d.text((598, h - 28), "f=500.0 kHz", fill=(210, 228, 245), font=_font(15, bold=True, mono=True))
    return _to_png(img)


@_decal
def tex_rf_spectrum_screen() -> bytes:
    """Rohde & Schwarz FSVA / Keysight EXA RF spectrum analyzer screen with carrier peak & markers."""
    w, h = 768, 480
    img = _canvas("RGB", (w, h), (7, 12, 22))
    d = _draw(img)
    d.rectangle([0, 0, w, 36], fill=(18, 30, 52))
    d.text(
        (14, 9),
        "SPECTRUM  ·  Ref 0.0 dBm   Att 10 dB   RBW 100 kHz   VBW 300 kHz",
        fill=(198, 222, 246),
        font=_font(15, bold=True),
    )
    gx0, gy0, gx1, gy1 = 46, 48, w - 20, h - 54
    d.rectangle([gx0, gy0, gx1, gy1], fill=(10, 16, 28), outline=(44, 68, 98), width=2)
    for i in range(1, 10):
        x = gx0 + int((gx1 - gx0) * i / 10)
        d.line([x, gy0, x, gy1], fill=(24, 42, 66), width=1)
    for j in range(1, 8):
        y = gy0 + int((gy1 - gy0) * j / 8)
        d.line([gx0, y, gx1, y], fill=(24, 42, 66), width=1)
        d.text((6, y - 7), f"-{j * 10}", fill=(125, 148, 175), font=_font(12, bold=True, mono=True))
    span = gx1 - gx0
    pts_live = []
    pts_max = []
    for px in range(0, span, 2):
        # Noise floor + 2.442 GHz carrier + modulated skirts + harmonic spur.
        u = px / span
        carrier = 278 * math.exp(-(((u - 0.44) / 0.022) ** 2))
        side_l = 122 * math.exp(-(((u - 0.37) / 0.032) ** 2))
        side_r = 122 * math.exp(-(((u - 0.51) / 0.032) ** 2))
        spur = 165 * math.exp(-(((u - 0.76) / 0.015) ** 2))
        ripple = 10 * math.sin(px * 0.43) + 6 * math.cos(px * 0.91)
        y_val = int(gy1 - 44 - carrier - side_l - side_r - spur - ripple)
        y_val = max(gy0 + 8, min(gy1 - 8, y_val))
        pts_live.append((gx0 + px, y_val))
        pts_max.append((gx0 + px, max(gy0 + 6, y_val - 14)))
    d.line(pts_max, fill=(45, 198, 245), width=2)
    d.line(pts_live, fill=(252, 212, 42), width=3)
    # Red marker diamond on main peak.
    mx = gx0 + int(span * 0.44)
    my = gy1 - 44 - 278
    d.polygon([(mx, my - 10), (mx + 9, my), (mx, my + 10), (mx - 9, my)], fill=(238, 62, 74))
    d.rounded_rectangle([w - 280, 58, w - 32, 118], radius=6, fill=(18, 28, 46), outline=(238, 62, 74), width=2)
    d.text((w - 268, 66), "M1  2.44200 GHz", fill=(252, 212, 42), font=_font(16, bold=True, mono=True))
    d.text((w - 268, 90), "    -11.82 dBm", fill=(236, 244, 250), font=_font(16, bold=True, mono=True))
    d.rectangle([0, h - 42, w, h], fill=(14, 24, 42))
    d.text((22, h - 31), "Start 2.350 GHz", fill=(180, 206, 232), font=_font(15, bold=True, mono=True))
    d.text((284, h - 31), "CF 2.450 GHz  ·  Span 200 MHz", fill=(242, 248, 252), font=_font(15, bold=True, mono=True))
    d.text((612, h - 31), "Stop 2.550 GHz", fill=(180, 206, 232), font=_font(15, bold=True, mono=True))
    return _to_png(img)


# --- Embedded boards, ECUs, Network, Soldering, HIL, Climatic, UPS, Furniture decals -----------------------


@_decal
def tex_raspberry_pi_pcb() -> bytes:
    """Raspberry Pi 5/4B high-density green PCB top surface with copper traces, GPIO labels & silkscreen."""
    w, h = 640, 420
    img = _canvas("RGB", (w, h), (22, 118, 56))
    d = _draw(img)
    for x in range(18, w - 18, 24):
        d.line([x, 18, x, h - 18], fill=(28, 134, 65), width=2)
    for y in range(24, h - 24, 26):
        d.line([18, y, w - 18, y], fill=(26, 128, 62), width=2)
    for i in range(10):
        d.line([160 + i * 12, 92, 260 + i * 12, 195], fill=(42, 162, 82), width=3)
        d.line([290 + i * 10, 215, 420 + i * 10, 310], fill=(42, 162, 82), width=3)
    for mx, my in ((38, 38), (38, h - 38), (455, 38), (455, h - 38)):
        d.ellipse([mx - 22, my - 22, mx + 22, my + 22], fill=(218, 178, 62), outline=(168, 130, 35), width=3)
        d.ellipse([mx - 12, my - 12, mx + 12, my + 12], fill=(16, 20, 24))
    d.rounded_rectangle([8, 8, w - 8, h - 8], radius=24, outline=(225, 242, 232), width=3)
    d.text((88, 32), "GPIO 40-PIN  J8", fill=(235, 246, 238), font=_font(16, bold=True))
    d.text((70, 276), "Single-board PC", fill=(242, 250, 244), font=_font(24, bold=True))
    d.text((70, 306), "8GB  LPDDR4X   PCIe 2.0", fill=(208, 234, 218), font=_font(15, bold=True))
    d.text((84, 382), "PWR IN 5V   HDMI0   HDMI1   CAM/DISP", fill=(228, 244, 234), font=_font(14, bold=True))
    for px in range(120, 420, 34):
        d.ellipse([px, 344, px + 10, 354], fill=(224, 186, 72))
    return _to_png(img)


@_decal
def tex_stm32_nucleo_pcb() -> bytes:
    """STM32 Nucleo-144 crisp white solder-mask evaluation board silkscreen & trace pattern."""
    w, h = 480, 760
    img = _canvas("RGB", (w, h), (238, 241, 244))
    d = _draw(img)
    d.rounded_rectangle([8, 8, w - 8, h - 8], radius=16, outline=(188, 194, 202), width=3)
    # Subtle light-grey PCB trace routing under white solder mask.
    for i in range(14):
        d.line([62 + i * 26, 210, 62 + i * 26, 680], fill=(222, 226, 232), width=2)
    # Snap-off ST-LINK/V3E upper section with perforation line.
    d.line([16, 202, w - 16, 202], fill=(135, 142, 152), width=3)
    for px in range(32, w - 24, 24):
        d.ellipse([px, 197, px + 10, 207], fill=(170, 176, 184))
    d.rectangle([28, 28, 108, 72], fill=(16, 68, 152))
    d.text((40, 36), "EVB", fill=(248, 250, 252), font=_font(28, bold=True))
    d.text((126, 36), "SWD-LINK", fill=(32, 42, 56), font=_font(24, bold=True))
    d.text((126, 68), "EVB-144  SWD / VCP", fill=(95, 104, 118), font=_font(15, bold=True))
    # Main MCU section silkscreen (centered cleanly in open white PCB zone between Morpho headers).
    d.text((132, 218), "MCU-EVB-144", fill=(22, 54, 128), font=_font(22, bold=True))
    d.text((146, 246), "MCU-M7  ·  480MHz", fill=(82, 92, 106), font=_font(15, bold=True))
    # Header pin legends left & right.
    d.text((18, 286), "CN11", fill=(62, 70, 82), font=_font(13, bold=True))
    d.text((w - 58, 286), "CN12", fill=(62, 70, 82), font=_font(13, bold=True))
    d.text((120, 566), "B1 USER", fill=(24, 98, 198), font=_font(14, bold=True))
    d.text((280, 566), "B2 RESET", fill=(48, 54, 64), font=_font(14, bold=True))
    d.text((126, 718), "ETH  ·  USB OTG  ·  CAN-FD", fill=(58, 66, 78), font=_font(15, bold=True))
    # Corner mounting hole rings.
    for mx, my in ((34, 224), (w - 34, 224), (34, h - 34), (w - 34, h - 34)):
        d.ellipse([mx - 14, my - 14, mx + 14, my + 14], fill=(215, 178, 66), outline=(160, 126, 35), width=2)
        d.ellipse([mx - 7, my - 7, mx + 7, my + 7], fill=(26, 30, 36))
    return _to_png(img)


@_decal
def tex_eval_board_pcb() -> bytes:
    """Automotive SoC / ECU evaluation board (NXP S32G / AURIX style) green multi-layer PCB texture."""
    w, h = 640, 480
    img = _canvas("RGB", (w, h), (16, 98, 52))
    d = _draw(img)
    for x in range(20, w - 20, 22):
        d.line([x, 20, x, h - 20], fill=(22, 114, 62), width=2)
    for y in range(20, h - 20, 22):
        d.line([20, y, w - 20, y], fill=(20, 108, 58), width=2)
    for i in range(12):
        d.line([110 + i * 11, 140, 240 + i * 11, 270], fill=(38, 154, 86), width=3)
    d.rounded_rectangle([10, 10, w - 10, h - 10], radius=18, outline=(228, 242, 234), width=3)
    d.text(
        (34, 24),
        "AUTO-SOC-EVB  Rev 3.2   ·   JTAG / TRACE / CAN-FD / 1000BASE-T1",
        fill=(238, 248, 242),
        font=_font(15, bold=True),
    )
    d.text(
        (34, 434),
        "ETH0     USB-C     CAN-FD 1/2       RF SMA     12V IN",
        fill=(238, 248, 242),
        font=_font(16, bold=True),
    )
    for mx, my in ((34, 58), (w - 34, 58), (34, h - 54), (w - 34, h - 54)):
        d.ellipse([mx - 15, my - 15, mx + 15, my + 15], fill=(218, 178, 62), outline=(156, 122, 32), width=2)
        d.ellipse([mx - 8, my - 8, mx + 8, my + 8], fill=(18, 22, 26))
    return _to_png(img)


@_decal
def tex_eval_board_oled() -> bytes:
    """High-contrast diagnostic OLED screen for embedded dev kit."""
    w, h = 320, 200
    img = _canvas("RGB", (w, h), (6, 12, 22))
    d = _draw(img)
    d.rectangle([0, 0, w, 34], fill=(18, 52, 86))
    d.text((14, 8), "SOC-EVB  AUTOSAR OS", fill=(115, 228, 250), font=_font(16, bold=True))
    d.text((14, 48), "CPU: 400 MHz  38.4C", fill=(72, 238, 145), font=_font(18, bold=True, mono=True))
    d.text((14, 84), "CAN0: 5Mbps   OK", fill=(250, 208, 65), font=_font(18, bold=True, mono=True))
    d.text((14, 120), "ETH0: 1000T1  UP", fill=(78, 218, 248), font=_font(18, bold=True, mono=True))
    d.text((14, 156), "VDD: 3.30V   1.12A", fill=(215, 230, 242), font=_font(17, bold=True, mono=True))
    return _to_png(img)


@_decal
def tex_ecu_dut_top() -> bytes:
    """Die-cast automotive ECU / ADAS domain controller top nameplate & data-matrix label."""
    w, h = 640, 420
    img = _canvas("RGB", (w, h), (168, 174, 182))
    d = _draw(img)
    # Brushed cast-aluminum subtle texture lines.
    for y in range(0, h, 6):
        d.line([0, y, w, y], fill=(160, 166, 174), width=2)
    # Industrial white/dark asset nameplate sticker centered on lid.
    d.rounded_rectangle([54, 46, w - 54, h - 46], radius=14, fill=(242, 244, 246), outline=(56, 62, 72), width=4)
    d.rectangle([58, 50, w - 58, 114], fill=(28, 42, 64))
    d.text((80, 66), "AUTOMOTIVE ECU  ·  ADAS DOMAIN CTRL", fill=(245, 248, 252), font=_font(22, bold=True))
    d.text((80, 134), "P/N: ECU-0482-S20   ·   HW Rev 3.2", fill=(32, 38, 46), font=_font(20, bold=True, mono=True))
    d.text((80, 168), "12V DC  ·  4x CAN-FD  ·  1000BASE-T1", fill=(62, 70, 82), font=_font(18, bold=True))
    d.text((80, 200), "SW: AUTOSAR R22-11   DUT-BENCH", fill=(62, 70, 82), font=_font(17, bold=False))
    # Crisp 2D DataMatrix barcode block bottom-right.
    bx0, by0 = 438, 224
    d.rectangle([bx0, by0, bx0 + 112, by0 + 112], fill=(252, 252, 252), outline=(28, 32, 38), width=3)
    for r in range(9):
        for c in range(9):
            if r == 0 or c == 0 or ((r * 7 + c * 13 + r * c) % 3 == 0):
                d.rectangle(
                    [bx0 + 8 + c * 10, by0 + 8 + r * 10, bx0 + 16 + c * 10, by0 + 16 + r * 10], fill=(20, 24, 28)
                )
    # Linear barcode bottom-left.
    for i in range(44):
        bw = 4 if (i * 5 + 3) % 3 == 0 else 2
        if (i * 7 + 1) % 2 == 0:
            d.rectangle([80 + i * 7, 256, 80 + i * 7 + bw, 316], fill=(22, 26, 30))
    d.text((80, 324), "S/N: ECU-2026-0482-A    CE  ESD", fill=(45, 52, 62), font=_font(16, bold=True, mono=True))
    return _to_png(img)


@_decal
def tex_switch_front() -> bytes:
    """Cisco Catalyst / Netgear 1U 24-Port Managed Ethernet + 4xSFP+ Switch faceplate."""
    w, h = 960, 108
    img = _canvas("RGB", (w, h), (96, 106, 118))
    d = _draw(img)
    d.rectangle([3, 3, w - 4, h - 4], outline=(142, 152, 166), width=3)
    d.rectangle([10, 10, 134, 96], fill=(18, 30, 48), outline=(56, 98, 146), width=2)
    d.text((18, 18), "SWITCH", fill=(92, 212, 252), font=_font(18, bold=True))
    d.text((18, 44), "L2+ · 24G", fill=(230, 238, 246), font=_font(13, bold=True))
    d.text((18, 68), "SYST  PoE  OK", fill=(82, 238, 142), font=_font(12, bold=True))
    # Dark recessed port-bank bezels & crisp numbering above/below the 3D RJ45 cages.
    d.rounded_rectangle([146, 22, 396, 86], radius=4, fill=(32, 38, 46))
    d.rounded_rectangle([404, 22, 654, 86], radius=4, fill=(32, 38, 46))
    d.rounded_rectangle([668, 24, 864, 84], radius=4, fill=(28, 36, 46))
    f_num = _font(12, bold=True)
    for bank in range(2):
        for col in range(6):
            px = 166 + bank * 250 + col * 38
            d.text((px, 6), f"{bank * 12 + col * 2 + 1}", fill=(242, 248, 252), font=f_num)
            d.text((px, 88), f"{bank * 12 + col * 2 + 2}", fill=(242, 248, 252), font=f_num)
    d.text((674, 6), "SFP+ 10G   25    26    27    28", fill=(224, 244, 255), font=_font(12, bold=True))
    d.text((886, 6), "CON", fill=(242, 248, 252), font=_font(12, bold=True))
    return _to_png(img)


@_decal
def tex_soldering_front() -> bytes:
    """Weller WT / Quick ESD digital dual soldering & hot-air rework station faceplate."""
    w, h = 640, 400
    img = _canvas("RGB", (w, h), (26, 52, 74))
    d = _draw(img)
    d.rounded_rectangle([8, 8, w - 8, h - 8], radius=16, fill=(22, 46, 68), outline=(72, 108, 138), width=4)
    d.text((34, 22), "REWORK", fill=(242, 248, 252), font=_font(30, bold=True))
    d.text((168, 30), "RW-2   ESD Digital Rework Station", fill=(168, 206, 232), font=_font(18, bold=True))
    # Dual glowing red/amber 7-segment temperature windows.
    d.rounded_rectangle([32, 74, 308, 214], radius=10, fill=(14, 18, 24), outline=(64, 86, 108), width=3)
    d.text((48, 84), "CH1 SOLDER IRON", fill=(162, 184, 204), font=_font(15, bold=True))
    d.text((52, 114), "350\u00b0C", fill=(252, 178, 42), font=_font(56, bold=True, mono=True))
    d.rounded_rectangle([332, 74, w - 32, 214], radius=10, fill=(14, 18, 24), outline=(64, 86, 108), width=3)
    d.text((348, 84), "CH2 HOT AIR · 65%", fill=(162, 184, 204), font=_font(15, bold=True))
    d.text((352, 114), "380\u00b0C", fill=(245, 78, 72), font=_font(56, bold=True, mono=True))
    # Preset temperature buttons.
    for i, lbl in enumerate(("250\u00b0", "350\u00b0", "400\u00b0", "AIR -", "AIR +")):
        bx = 38 + i * 114
        d.rounded_rectangle([bx, 234, bx + 98, 276], radius=6, fill=(44, 72, 98), outline=(92, 128, 158), width=2)
        d.text((bx + 22, 246), lbl, fill=(238, 246, 252), font=_font(17, bold=True))
    d.text((40, 344), "ESD SAFE  ·  CH1 IRON", fill=(180, 212, 234), font=_font(16, bold=True))
    d.text((386, 344), "CH2 HOT AIR", fill=(180, 212, 234), font=_font(16, bold=True))
    return _to_png(img)


@_decal
def tex_hil_screen() -> bytes:
    """dSPACE SCALEXIO / NI HIL real-time simulator live telemetry monitor screen."""
    w, h = 768, 420
    img = _canvas("RGB", (w, h), (10, 18, 30))
    d = _draw(img)
    d.rectangle([0, 0, w, 34], fill=(20, 40, 66))
    d.text(
        (16, 8),
        "HIL REAL-TIME SIMULATOR  ·  RT CONSOLE  ·  1.0 kHz",
        fill=(165, 216, 248),
        font=_font(15, bold=True),
    )
    # KPI cards across top.
    cards = (
        ("ECU STATE", "RUN · OK", (52, 228, 128)),
        ("VEH SPEED", "84.2 km/h", (62, 218, 248)),
        ("HV BATT", "398.4 V", (252, 206, 48)),
        ("TESTS PASS", "142 / 142", (52, 228, 128)),
    )
    for i, (lbl, val, col) in enumerate(cards):
        cx = 16 + i * 186
        d.rounded_rectangle([cx, 46, cx + 174, 126], radius=8, fill=(16, 28, 46), outline=(38, 62, 92), width=2)
        d.text((cx + 12, 56), lbl, fill=(142, 174, 206), font=_font(13, bold=True))
        d.text((cx + 12, 82), val, fill=col, font=_font(24, bold=True, mono=True))
    # Live closed-loop simulation plot.
    d.rounded_rectangle([16, 140, w - 16, h - 16], radius=8, fill=(12, 20, 34), outline=(38, 62, 92), width=2)
    d.text(
        (32, 152),
        "Closed-Loop Powertrain Torque & Motor Current Trace",
        fill=(192, 216, 240),
        font=_font(15, bold=True),
    )
    p1 = [(34 + x, int(268 - 54 * math.sin(x * 0.018) - 18 * math.cos(x * 0.06))) for x in range(0, 700, 4)]
    p2 = [(34 + x, int(312 - 36 * math.cos(x * 0.014))) for x in range(0, 700, 4)]
    d.line(p1, fill=(58, 222, 248), width=3)
    d.line(p2, fill=(65, 232, 138), width=3)
    return _to_png(img)


@_decal
def tex_hil_patch_panel() -> bytes:
    """HIL Fault-Injection Unit (FIU) & ECU Breakout Patch Panel silkscreen."""
    w, h = 768, 320
    img = _canvas("RGB", (w, h), (22, 42, 68))
    d = _draw(img)
    d.rectangle([6, 6, w - 7, h - 7], outline=(82, 118, 158), width=3)
    d.rectangle([10, 10, w - 10, 52], fill=(14, 26, 44))
    d.text(
        (24, 20),
        "FIU / ECU BREAKOUT PATCH PANEL  ·  CAN1-4 · LIN · FlexRay · KL30/KL15",
        fill=(215, 232, 248),
        font=_font(16, bold=True),
    )
    rows = ("CAN-FD / ETH", "ANALOG I/O", "KL30 / KL15 / GND")
    for r, title in enumerate(rows):
        ry = 70 + r * 80
        d.text((24, ry), title, fill=(148, 198, 236), font=_font(15, bold=True))
        d.line([24, ry + 22, w - 24, ry + 22], fill=(56, 86, 122), width=2)
    return _to_png(img)


@_decal
def tex_thermal_controller() -> bytes:
    """ESPEC / Weiss Technik environmental chamber PID touchscreen controller."""
    w, h = 480, 280
    img = _canvas("RGB", (w, h), (14, 22, 34))
    d = _draw(img)
    d.rectangle([0, 0, w, 38], fill=(24, 52, 86))
    d.text((14, 10), "CLIMATIC CHAMBER  ·  PROGRAM RUN", fill=(195, 228, 250), font=_font(16, bold=True))
    d.rounded_rectangle([16, 52, 234, 152], radius=8, fill=(10, 18, 30), outline=(52, 212, 245), width=2)
    d.text((28, 60), "TEMP PV (SP -40.0)", fill=(142, 188, 222), font=_font(14, bold=True))
    d.text((28, 86), "-40.0\u00b0C", fill=(62, 224, 250), font=_font(42, bold=True, mono=True))
    d.rounded_rectangle([248, 52, w - 16, 152], radius=8, fill=(10, 18, 30), outline=(56, 224, 134), width=2)
    d.text((260, 60), "HUMIDITY (SP 65%)", fill=(142, 206, 174), font=_font(14, bold=True))
    d.text((260, 86), "65.0%", fill=(64, 234, 138), font=_font(42, bold=True, mono=True))
    # Mini ramp curve graph.
    d.rounded_rectangle([16, 166, w - 16, h - 14], radius=8, fill=(10, 16, 26), outline=(42, 64, 92), width=2)
    pts = [(32, 246), (110, 246), (176, 186), (312, 186), (378, 246), (448, 246)]
    d.line(pts, fill=(252, 196, 48), width=4)
    d.text(
        (34, 174),
        "CYCLE 04/20  -40\u00b0C \u2194 +85\u00b0C  SOAK 2h",
        fill=(186, 206, 228),
        font=_font(14, bold=True),
    )
    return _to_png(img)


@_decal
def tex_ups_lcd() -> bytes:
    """APC Smart-UPS 3000VA backlit blue LCD telemetry screen."""
    w, h = 420, 240
    img = _canvas("RGB", (w, h), (16, 62, 118))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(112, 186, 242), width=3)
    d.rectangle([8, 8, w - 8, 48], fill=(12, 46, 92))
    d.text((18, 16), "ONLINE  ·  UPS 3000VA", fill=(224, 242, 255), font=_font(19, bold=True))
    d.text((20, 62), "OUT: 230V  50.0Hz", fill=(238, 248, 255), font=_font(24, bold=True, mono=True))
    d.text((20, 102), "LOAD: 48%  1.44kW", fill=(135, 246, 185), font=_font(24, bold=True, mono=True))
    d.text((20, 142), "BATT: 100%  42min", fill=(252, 226, 95), font=_font(24, bold=True, mono=True))
    # Load bar graph.
    d.rectangle([20, 186, w - 20, 214], fill=(10, 38, 76), outline=(118, 188, 242), width=2)
    for i in range(6):
        d.rectangle([26 + i * 32, 192, 52 + i * 32, 208], fill=(92, 240, 162))
    return _to_png(img)


@_decal
def storage_card(label: str) -> bytes:
    """Replaceable bin card with a coloured index tab and inventory marks."""
    image = _canvas("RGB", (512, 112), "#edf0e9")
    draw = _draw(image)
    draw.rectangle((0, 0, 24, 112), "#f7b431")
    draw.text((48, 55), label, font=_font(44, bold=True), anchor="lm", fill="#203246")
    for index in range(18):
        x = 378 + index * 6
        draw.line((x, 19, x, 93), fill="#203246", width=1 + index * 7 % 5)
    return _to_png(image)


@_decal
def pick_foam() -> bytes:
    """Scored foam with a narrow light-catching edge along each cut."""
    image = _canvas("RGB", (648, 432), "#343941")
    draw = _draw(image)
    for x in range(0, 648, 24):
        for y in range(0, 432, 24):
            draw.rounded_rectangle((x, y, x + 23, y + 23), 2, fill="#464a50", outline="#22272e")
            draw.line((x + 3, y + 2, x + 20, y + 2), fill="#60656c")
    return _to_png(image)


@_decal
def particle_board() -> bytes:
    """Compressed mixed wood chips on the shelf deck, drawn from a stable pattern."""
    image = _canvas("RGB", (768, 312), "#c79969")
    draw = _draw(image)
    shades = ("#d7ad80", "#b1875d", "#e3bb8e", "#b78e60", "#ca9e72")
    for i in range(4200):
        x = (i * 73 + i * i * 3) % 768
        y = (i * 71 + i // 53 * 5) % 312
        draw.line((x, y, x + 3 + i % 8, y + i % 7 - 3), fill=shades[i % len(shades)], width=2)
    return _to_png(image)


@_decal
def tex_safety_placard() -> bytes:
    """Flammable Safety Cabinet red-and-white industrial hazard warning placard."""
    w, h = 512, 220
    img = _canvas("RGB", (w, h), (242, 244, 246))
    d = _draw(img)
    d.rectangle([8, 8, w - 8, h - 8], fill=(246, 246, 246), outline=(196, 20, 28), width=10)
    d.rectangle([20, 20, w - 20, 118], fill=(196, 20, 28))
    d.text((88, 36), "FLAMMABLE", fill=(252, 252, 252), font=_font(54, bold=True))
    d.text((76, 138), "KEEP FIRE AWAY", fill=(196, 20, 28), font=_font(40, bold=True))
    return _to_png(img)


@_decal
def tex_fume_hood_monitor() -> bytes:
    """Laboratory fume hood digital face-velocity airflow safety monitor."""
    w, h = 420, 160
    img = _canvas("RGB", (w, h), (24, 30, 38))
    d = _draw(img)
    d.rounded_rectangle([6, 6, w - 6, h - 6], radius=10, fill=(28, 36, 46), outline=(74, 88, 104), width=3)
    d.text((22, 18), "AIRFLOW MONITOR · SASH OK", fill=(176, 202, 226), font=_font(17, bold=True))
    d.rounded_rectangle([22, 52, 258, 136], radius=6, fill=(10, 18, 26), outline=(48, 72, 92), width=2)
    d.text((34, 68), "0.52 m/s", fill=(62, 236, 134), font=_font(40, bold=True, mono=True))
    d.ellipse([292, 60, 344, 112], fill=(42, 218, 112), outline=(140, 245, 180), width=3)
    d.text((294, 118), "SAFE", fill=(92, 236, 148), font=_font(16, bold=True))
    return _to_png(img)


@_decal
def tex_monitor_screen() -> bytes:
    """Realistic dark automotive embedded IDE & CANoe/telemetry dashboard screen for lab monitors."""
    w, h = 768, 440
    img = _canvas("RGB", (w, h), (13, 20, 32))
    d = _draw(img)
    d.rectangle([0, 0, w, 28], fill=(20, 32, 50))
    d.text(
        (14, 6),
        "DEBUG / BUS SIM  ·  ECU Bench Telemetry  ·  1000BASE-T1",
        fill=(165, 205, 238),
        font=_font(14, bold=True),
    )
    d.rectangle([0, 28, 152, h], fill=(16, 25, 40))
    for i, item in enumerate(
        ("ECU_Main.elf", "CAN_FD_Bus1", "Eth_SOMEIP", "PowerRail_12V", "Watch_Vars", "Trace_Buffer")
    ):
        d.text((14, 46 + i * 28), item, fill=(140, 178, 212) if i != 1 else (95, 225, 245), font=_font(13, bold=True))
    d.rounded_rectangle([166, 40, w - 14, 236], radius=6, fill=(10, 17, 29), outline=(34, 54, 82), width=2)
    d.text((180, 48), "Live Bus Load & Voltage Rail", fill=(185, 212, 238), font=_font(14, bold=True))
    pts_a = [(180 + x, int(146 - 44 * math.sin(x * 0.028) - 14 * math.cos(x * 0.08))) for x in range(0, 550, 4)]
    pts_b = [(180 + x, int(176 - 24 * math.cos(x * 0.022))) for x in range(0, 550, 4)]
    d.line(pts_a, fill=(52, 212, 245), width=3)
    d.line(pts_b, fill=(58, 224, 138), width=3)
    d.rounded_rectangle([166, 250, w - 14, h - 14], radius=6, fill=(10, 17, 29), outline=(34, 54, 82), width=2)
    rows = (
        ("0.0124s  CAN1  0x2F4  Rx  8   4A 12 00 F8 7C 01 9B 44  OK", (110, 228, 158)),
        ("0.0148s  CAN1  0x1A0  Tx  8   01 80 3F 00 00 12 A0 0E  OK", (110, 205, 245)),
        ("0.0172s  ETH1  SOMEIP 64  Svc 0x1042  Method 0x0012   200", (245, 205, 85)),
        ("0.0196s  DBG0  Core0  RUN  PC=0x8004A210  Temp=41.2C  OK", (185, 205, 225)),
        ("0.0220s  PSU1  CH1=+13.80V  I=2.44A  P=33.7W  CV      OK", (110, 228, 158)),
    )
    f_log = _font(13, bold=True, mono=True)
    for i, (line, col) in enumerate(rows):
        d.text((180, 266 + i * 28), line, fill=col, font=f_log)
    return _to_png(img)


@_decal
def tex_workstation_front() -> bytes:
    """Modern Dell Precision / Lenovo ThinkStation style honeycomb-mesh front bezel."""
    w, h = 256, 512
    img = _canvas("RGB", (w, h), (22, 25, 30))
    d = _draw(img)
    d.rounded_rectangle([6, 6, w - 6, h - 6], radius=12, fill=(26, 30, 36), outline=(52, 58, 68), width=3)
    d.rectangle([18, 22, w - 18, 108], fill=(34, 39, 48), outline=(58, 66, 78), width=2)
    d.ellipse([36, 48, 64, 76], fill=(22, 26, 32), outline=(65, 205, 245), width=3)
    for ux in (98, 132, 166):
        d.rectangle([ux, 54, ux + 22, 68], fill=(12, 15, 20), outline=(92, 102, 118), width=2)
    d.rounded_rectangle([202, 56, 222, 66], radius=4, fill=(12, 15, 20), outline=(120, 132, 148), width=2)
    d.rounded_rectangle([18, 128, w - 18, h - 22], radius=8, fill=(16, 19, 24), outline=(44, 50, 60), width=2)
    for y in range(142, h - 32, 12):
        d.line([28, y, w - 28, y], fill=(36, 42, 52), width=4)
    for x in range(38, w - 34, 24):
        d.line([x, 134, x, h - 28], fill=(20, 24, 30), width=3)
    return _to_png(img)


@_decal
def tex_embedded_badge(title: str, subtitle: str) -> bytes:
    """Unbranded panel legend with a bundled Pillow font for deterministic builds."""
    badge = _canvas("RGB", (360, 132), (21, 32, 42))
    draw = _draw(badge)
    draw.rectangle((0, 0, 12, 131), fill=(72, 203, 203))
    draw.text((27, 23), title, font=_default_font(29), fill=(235, 243, 249))
    draw.text((28, 79), subtitle, font=_default_font(20), fill=(164, 199, 211))
    return _to_png(badge)


def _draw_led_ring(
    d: ImageDraw.ImageDraw,
    x: int,
    y: int,
    fill: tuple[int, int, int],
    label: str = "",
    *,
    radius: int = 8,
    label_y_offset: int = 16,
    font_size: int = 17,
    label_fill: tuple[int, int, int] = (75, 80, 88),
) -> None:
    """Crisp recessed status LED ring with optional centered label below."""
    d.ellipse([x - radius, y - radius, x + radius, y + radius], fill=(175, 180, 186), outline=(122, 128, 136), width=2)
    inner = max(3, radius - 3)
    d.ellipse([x - inner, y - inner, x + inner, y + inner], fill=fill)
    if label:
        f = _font(font_size, bold=True)
        bbox = d.textbbox((0, 0), label, font=f)
        tw = bbox[2] - bbox[0]
        d.text((x - tw // 2, y + label_y_offset), label, fill=label_fill, font=f)


def _draw_centered_text(
    d: ImageDraw.ImageDraw,
    cx: int,
    y: int,
    text: str,
    *,
    fill: tuple[int, int, int],
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> None:
    bbox = d.textbbox((0, 0), text, font=font)
    d.text((cx - (bbox[2] - bbox[0]) // 2, y), text, fill=fill, font=font)


@_decal
def tex_thermal_preview() -> bytes:
    """High-DPI illustrative ironbow thermal PCB heatmap with hotspot crosshair and scale bar."""
    w, h = 320, 240
    # The heat map is computed per decal pixel, then resampled to the decal scale.
    image = Image.new("RGB", (w, h), (18, 16, 40))
    palette = (
        (22, 14, 64),
        (82, 22, 132),
        (178, 42, 108),
        (238, 114, 38),
        (254, 198, 52),
        (255, 250, 210),
    )
    pixels = image.load()
    assert pixels is not None
    for y in range(28, 214):
        for x in range(14, 274):
            board = 0.16 if 28 < x < 258 and 42 < y < 198 else 0.0
            mcu = 0.78 * math.exp(-(((x - 156) / 42) ** 2 + ((y - 118) / 34) ** 2))
            vrm = 0.56 * math.exp(-(((x - 76) / 24) ** 2 + ((y - 152) / 22) ** 2))
            ldo = 0.36 * math.exp(-(((x - 216) / 20) ** 2 + ((y - 84) / 18) ** 2))
            trace = 0.14 * math.exp(-(((y - 134) / 8) ** 2)) if 76 < x < 160 else 0.0
            shade = min(4.999, (board + mcu + vrm + ldo + trace) * 5.0)
            idx = int(shade)
            frac = shade - idx
            c0, c1 = palette[idx], palette[idx + 1]
            pixels[x, y] = (
                round(c0[0] + (c1[0] - c0[0]) * frac),
                round(c0[1] + (c1[1] - c0[1]) * frac),
                round(c0[2] + (c1[2] - c0[2]) * frac),
            )
    image = _fit(image)
    d = _draw(image)
    # Top HUD bar
    d.rectangle([0, 0, w - 1, 26], fill=(16, 20, 28))
    d.text((10, 5), "84.6 C", fill=(255, 240, 150), font=_font(16, bold=True, mono=True))
    d.text((112, 6), "e=0.95  IRON", fill=(195, 208, 222), font=_font(13, bold=True))
    d.rectangle([282, 7, 308, 19], outline=(190, 205, 220), width=1)
    d.rectangle([284, 9, 302, 17], fill=(55, 220, 120))
    d.rectangle([308, 10, 311, 16], fill=(190, 205, 220))
    # Right-side continuous thermal scale bar
    bar_x0, bar_x1 = 284, 298
    bar_y0, bar_y1 = 44, 198
    for y in range(bar_y0, bar_y1):
        t = 1.0 - (y - bar_y0) / (bar_y1 - bar_y0)
        s = min(4.999, t * 5.0)
        idx = int(s)
        frac = s - idx
        c0, c1 = palette[idx], palette[idx + 1]
        col = (
            round(c0[0] + (c1[0] - c0[0]) * frac),
            round(c0[1] + (c1[1] - c0[1]) * frac),
            round(c0[2] + (c1[2] - c0[2]) * frac),
        )
        d.line([(bar_x0, y), (bar_x1, y)], fill=col)
    d.rectangle([bar_x0, bar_y0, bar_x1, bar_y1], outline=(180, 190, 204), width=1)
    d.text((278, 29), "85C", fill=(255, 244, 180), font=_font(12, bold=True))
    d.text((278, 202), "22C", fill=(155, 170, 215), font=_font(12, bold=True))
    # Central hotspot crosshair
    cx, cy = 156, 118
    d.ellipse([cx - 12, cy - 12, cx + 12, cy + 12], outline=(255, 255, 255), width=2)
    d.line([(cx - 18, cy), (cx - 6, cy)], fill=(255, 255, 255), width=2)
    d.line([(cx + 6, cy), (cx + 18, cy)], fill=(255, 255, 255), width=2)
    d.line([(cx, cy - 18), (cx, cy - 6)], fill=(255, 255, 255), width=2)
    d.line([(cx, cy + 6), (cx, cy + 18)], fill=(255, 255, 255), width=2)
    # Bottom status bar
    d.rectangle([0, 216, w - 1, h - 1], fill=(16, 20, 28))
    d.text((12, 220), "SP1 84.6C   MIN 22.4C   AUTO", fill=(185, 200, 218), font=_font(12, bold=True, mono=True))
    return _to_png(image)


# --- Vector VN1640A / VN5610A / VN7640 / VN4610 / VN8914 / VN5650 textures --------------------------------


@_decal
def tex_vn1640a_top() -> bytes:
    """Vector VN1640A white top faceplate matching VN1630A design language with 5 labeled LEDs."""
    w, h = 640, 560
    img = _canvas("RGB", (w, h), (242, 244, 246))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(205, 210, 216), width=4)
    d.rectangle([48, 128, w - 48, 228], fill=(122, 126, 132))
    d.text((70, 145), "CAN-FD 4", fill=(250, 251, 252), font=_font(60, bold=True))
    d.rectangle([48, 228, w - 48, 304], fill=(196, 16, 46))
    d.text((70, 246), "CAN FD/LIN Interface", fill=(252, 252, 253), font=_font(36, bold=True))
    d.text((66, 326), "4 x Piggyback  ·  CAN FD  ·  LIN  ·  IO", fill=(72, 78, 86), font=_font(22, bold=True))
    leds = (
        ("CH1", (40, 210, 110)),
        ("CH2", (40, 210, 110)),
        ("CH3", (240, 175, 35)),
        ("CH4", (40, 210, 110)),
        ("Status", (50, 220, 125)),
    )
    for i, (lbl, fill) in enumerate(leds):
        _draw_led_ring(d, 198 + i * 90, 444, fill, lbl, radius=10, label_y_offset=18, font_size=18)
    return _to_png(img)


@_decal
def tex_vn1640a_front() -> bytes:
    """Vector VN1640A matte-black front plate labeling the 4 single-channel DB9 connectors."""
    w, h = 640, 240
    img = _canvas("RGB", (w, h), (22, 25, 30))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(22, bold=True)
    _draw_centered_text(d, 192, 10, "CH1", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 448, 10, "CH2", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 192, 206, "CH3", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 448, 206, "CH4", fill=(232, 236, 240), font=f)
    return _to_png(img)


@_decal
def tex_vn1640a_rear() -> bytes:
    """Vector VN1640A matte-black rear plate labeling USB host and Sync port."""
    w, h = 640, 240
    img = _canvas("RGB", (w, h), (22, 25, 30))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(24, bold=True)
    _draw_centered_text(d, 195, 22, "USB", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 445, 22, "Sync", fill=(232, 236, 240), font=f)
    return _to_png(img)


@_decal
def tex_vn5610a_top() -> bytes:
    """Vector VN5610A white top faceplate matching the VN5000 Ethernet family aesthetic."""
    w, h = 640, 580
    img = _canvas("RGB", (w, h), (242, 244, 246))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(205, 210, 216), width=4)
    d.rectangle([44, 126, w - 44, 294], fill=(196, 16, 46))
    d.text((74, 150), "ETH-T1 2", fill=(252, 252, 253), font=_font(62, bold=True))
    d.text((74, 232), "Ethernet/CAN Interface", fill=(246, 238, 240), font=_font(30, bold=False))
    specs = ("100BASE-T1 (Auto Ethernet)", "100BASE-TX  ·  1000BASE-T", "2 x CAN / CAN FD  ·  DoIP IO")
    f_spec = _font(21, bold=True)
    for i, line in enumerate(specs):
        d.text((66, 320 + i * 28), line, fill=(58, 64, 72), font=f_spec)
    f_grp = _font(18, bold=True)
    d.text((58, 504), "ETH", fill=(52, 58, 66), font=f_grp)
    for i, (lbl, col) in enumerate((("1", (42, 215, 115)), ("2", (42, 215, 115)), ("BR", (55, 200, 245)))):
        _draw_led_ring(d, 134 + i * 56, 488, col, lbl, radius=9, label_y_offset=16, font_size=17)
    d.text((310, 504), "CAN", fill=(52, 58, 66), font=f_grp)
    for i, lbl in enumerate(("1", "2")):
        _draw_led_ring(d, 392 + i * 52, 488, (240, 175, 35), lbl, radius=9, label_y_offset=16, font_size=17)
    _draw_led_ring(d, 536, 488, (42, 215, 115), "Status", radius=10, label_y_offset=16, font_size=17)
    return _to_png(img)


@_decal
def tex_vn5610a_front() -> bytes:
    """Vector VN5610A matte-black Ethernet front plate (ETH 1, 100BASE-T1 DB9, ETH 2)."""
    w, h = 640, 210
    img = _canvas("RGB", (w, h), (22, 25, 30))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(22, bold=True)
    _draw_centered_text(d, 128, 18, "ETH 1", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 320, 18, "100BASE-T1", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 512, 18, "ETH 2", fill=(232, 236, 240), font=f)
    return _to_png(img)


@_decal
def tex_vn5610a_rear() -> bytes:
    """Vector VN5610A matte-black rear plate (USB, CAN 1/2, Sync/Pwr)."""
    w, h = 640, 210
    img = _canvas("RGB", (w, h), (22, 25, 30))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(22, bold=True)
    _draw_centered_text(d, 132, 18, "USB", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 320, 18, "CAN 1/2", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 508, 18, "Sync/Pwr", fill=(232, 236, 240), font=f)
    return _to_png(img)


@_decal
def tex_vn7640_top() -> bytes:
    """Vector VN7640 white top faceplate for FlexRay / CAN FD / LIN multi-bus interface."""
    w, h = 640, 560
    img = _canvas("RGB", (w, h), (242, 244, 246))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(205, 210, 216), width=4)
    d.rectangle([48, 126, w - 48, 224], fill=(122, 126, 132))
    d.text((70, 142), "FLX-CAN 4", fill=(250, 251, 252), font=_font(60, bold=True))
    d.rectangle([48, 224, w - 48, 300], fill=(196, 16, 46))
    d.text((70, 242), "FlexRay / CAN FD / LIN", fill=(252, 252, 253), font=_font(34, bold=True))
    d.text((64, 324), "4 x Piggyback  ·  CH5 DAIO  ·  ETH Host  ·  Sync", fill=(68, 74, 82), font=_font(20, bold=True))
    leds = (
        ("FR1", (55, 200, 245)),
        ("CH2", (40, 210, 110)),
        ("CH3", (40, 210, 110)),
        ("CH4", (240, 175, 35)),
        ("ETH", (40, 210, 110)),
        ("Status", (50, 220, 125)),
    )
    for i, (lbl, fill) in enumerate(leds):
        _draw_led_ring(d, 108 + i * 86, 444, fill, lbl, radius=9, label_y_offset=18, font_size=17)
    return _to_png(img)


@_decal
def tex_vn7640_front() -> bytes:
    """Vector VN7640 matte-black bus-side front plate labeling CH1..CH4."""
    w, h = 640, 240
    img = _canvas("RGB", (w, h), (22, 25, 30))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(21, bold=True)
    _draw_centered_text(d, 198, 10, "CH1 / FR", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 442, 10, "CH2", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 198, 206, "CH3", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 442, 206, "CH4", fill=(232, 236, 240), font=f)
    return _to_png(img)


@_decal
def tex_vn7640_rear() -> bytes:
    """Vector VN7640 matte-black rear plate labeling CH5 DAIO, USB, ETH, Sync and 12V Power."""
    w, h = 640, 240
    img = _canvas("RGB", (w, h), (22, 25, 30))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(19, bold=True)
    _draw_centered_text(d, 152, 12, "USB", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 152, 206, "CH5 DAIO", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 354, 18, "ETH Host", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 524, 12, "Sync", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 524, 206, "12V Pwr", fill=(232, 236, 240), font=f)
    return _to_png(img)


@_decal
def tex_vn4610_top() -> bytes:
    """Vector VN4610 white top faceplate for 802.11p V2X / GNSS / CAN FD interface."""
    w, h = 640, 680
    img = _canvas("RGB", (w, h), (242, 244, 246))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(205, 210, 216), width=4)
    d.rectangle([48, 138, w - 48, 242], fill=(122, 126, 132))
    d.text((70, 156), "V2X-RF 2", fill=(250, 251, 252), font=_font(62, bold=True))
    d.rectangle([48, 242, w - 48, 324], fill=(196, 16, 46))
    d.text((70, 260), "V2X / 802.11p / GNSS", fill=(252, 252, 253), font=_font(36, bold=True))
    specs = ("2 x IEEE 802.11p (5.9 GHz)", "Integrated GNSS Receiver", "2 x CAN / CAN FD  ·  DAIO")
    f_spec = _font(22, bold=True)
    for i, line in enumerate(specs):
        d.text((68, 360 + i * 32), line, fill=(58, 64, 72), font=f_spec)
    leds = (
        ("RF1", (55, 200, 245)),
        ("RF2", (55, 200, 245)),
        ("GNSS", (40, 210, 110)),
        ("CAN1", (240, 175, 35)),
        ("CAN2", (240, 175, 35)),
        ("Status", (50, 220, 125)),
    )
    for i, (lbl, fill) in enumerate(leds):
        _draw_led_ring(d, 98 + i * 88, 560, fill, lbl, radius=9, label_y_offset=18, font_size=17)
    return _to_png(img)


@_decal
def tex_vn4610_front() -> bytes:
    """Vector VN4610 matte-black front plate labeling RF1, RF2, GNSS SMA jacks & CAN 1/2."""
    w, h = 640, 240
    img = _canvas("RGB", (w, h), (22, 25, 30))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(20, bold=True)
    _draw_centered_text(d, 110, 28, "RF 1", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 212, 28, "RF 2", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 314, 28, "GNSS", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 488, 10, "CAN 1", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 488, 206, "CAN 2", fill=(232, 236, 240), font=f)
    return _to_png(img)


@_decal
def tex_vn4610_rear() -> bytes:
    """Vector VN4610 matte-black rear plate labeling DAIO, USB, ETH and Sync/Pwr."""
    w, h = 640, 240
    img = _canvas("RGB", (w, h), (22, 25, 30))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(19, bold=True)
    _draw_centered_text(d, 152, 12, "USB", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 152, 206, "DAIO", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 362, 18, "ETH", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 524, 18, "Sync/Pwr", fill=(232, 236, 240), font=f)
    return _to_png(img)


@_decal
def tex_vn8914_top() -> bytes:
    """Vector VN8914 white top faceplate seated forward of the extruded heatsink fins."""
    w, h = 720, 340
    img = _canvas("RGB", (w, h), (242, 244, 246))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(205, 210, 216), width=4)
    d.text((430, 34), "RT MODULAR BASE", fill=(102, 108, 118), font=_font(20, bold=True))
    d.rectangle([40, 96, 310, 178], fill=(122, 126, 132))
    d.text((62, 110), "RT BASE", fill=(250, 251, 252), font=_font(48, bold=True))
    d.rectangle([310, 96, w - 40, 178], fill=(196, 16, 46))
    d.text((330, 114), "Bus Plug-In", fill=(252, 252, 253), font=_font(32, bold=True))
    d.text((44, 198), "FlexRay  ·  CAN FD  ·  LIN  ·  Standalone RT", fill=(64, 70, 78), font=_font(20, bold=True))
    leds = (
        ("PWR", (40, 210, 110)),
        ("RT", (55, 200, 245)),
        ("TRIG", (240, 175, 35)),
        ("LOG", (40, 210, 110)),
        ("ERR", (225, 55, 55)),
    )
    for i, (lbl, fill) in enumerate(leds):
        _draw_led_ring(d, 130 + i * 114, 268, fill, lbl, radius=9, label_y_offset=16, font_size=16)
    return _to_png(img)


@_decal
def tex_vn8914_front() -> bytes:
    """Vector VN8914 two-zone front plate: upper brushed VN8970 plug-in blade + lower operator keypad."""
    w, h = 760, 260
    img = _canvas("RGB", (w, h), (22, 25, 30))
    d = _draw(img)
    # Upper brushed aluminum plug-in module fascia
    d.rectangle([8, 8, w - 9, 160], fill=(196, 202, 210), outline=(92, 98, 108), width=3)
    d.rectangle([10, 10, w - 11, 22], fill=(196, 16, 46))
    f_ch = _font(19, bold=True)
    for i, lbl in enumerate(("CH1", "CH2", "CH3", "CH4", "CH5")):
        _draw_centered_text(d, 112 + i * 134, 28, lbl, fill=(32, 36, 44), font=f_ch)
    d.text((22, 134), "BUS PLUG-IN MODULE", fill=(52, 58, 68), font=_font(14, bold=True))
    # Lower matte-black operator keypad & status LED legends
    d.rectangle([8, 168, w - 9, h - 9], fill=(24, 28, 34), outline=(50, 56, 66), width=2)
    f_btn = _font(14, bold=True)
    for i, lbl in enumerate(("START", "STOP", "TRIG", "F1")):
        _draw_centered_text(d, 108 + i * 96, 228, lbl, fill=(210, 216, 224), font=f_btn)
    for i, lbl in enumerate(("PWR", "RUN", "LOG", "SYNC")):
        _draw_centered_text(d, 512 + i * 58, 228, lbl, fill=(195, 202, 212), font=f_btn)
    return _to_png(img)


@_decal
def tex_vn8914_rear() -> bytes:
    """Vector VN8914 matte-black rear host/power plate."""
    w, h = 760, 260
    img = _canvas("RGB", (w, h), (22, 25, 30))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(18, bold=True)
    _draw_centered_text(d, 118, 24, "ETH 1", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 220, 24, "ETH 2", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 412, 24, "USB DEV", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 412, 218, "USB HOST 1-3", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 594, 24, "SYNC", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 676, 24, "12V PWR", fill=(232, 236, 240), font=f)
    return _to_png(img)


@_decal
def tex_vn5650_top() -> bytes:
    """Vector VN5650 flagship multi-channel Automotive Ethernet white top faceplate."""
    w, h = 840, 680
    img = _canvas("RGB", (w, h), (242, 244, 246))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(205, 210, 216), width=5)
    d.rectangle([48, 136, w - 48, 308], fill=(196, 16, 46))
    d.text((80, 158), "ETH-T1 12", fill=(252, 252, 253), font=_font(68, bold=True))
    d.text((80, 244), "Multi-Channel Ethernet / CAN Interface", fill=(246, 238, 240), font=_font(31, bold=False))
    left_specs = ("100BASE-T1 / 1000BASE-T1", "100BASE-TX / 1000BASE-T", "10GBASE-T Host  ·  SFP+")
    right_specs = ("12 x Automotive Ethernet", "2 x CAN / CAN FD  ·  DAIO", "IEEE 802.1AS / PTP Sync")
    f_spec = _font(21, bold=True)
    for i, (ls, rs) in enumerate(zip(left_specs, right_specs, strict=True)):
        d.text((64, 340 + i * 30), ls, fill=(52, 58, 66), font=f_spec)
        d.text((456, 340 + i * 30), rs, fill=(52, 58, 66), font=f_spec)
    # 12 ETH port status LEDs in two neat rows of 6 + CAN 1/2 + Status
    d.text((54, 488), "ETH", fill=(52, 58, 66), font=_font(19, bold=True))
    for i in range(6):
        _draw_led_ring(d, 144 + i * 74, 496, (42, 215, 115), str(i + 1), radius=8, label_y_offset=13, font_size=15)
        _draw_led_ring(d, 144 + i * 74, 574, (55, 200, 245), str(i + 7), radius=8, label_y_offset=13, font_size=15)
    d.text((606, 488), "CAN", fill=(52, 58, 66), font=_font(19, bold=True))
    _draw_led_ring(d, 682, 496, (240, 175, 35), "1", radius=8, label_y_offset=13, font_size=15)
    _draw_led_ring(d, 742, 496, (240, 175, 35), "2", radius=8, label_y_offset=13, font_size=15)
    _draw_led_ring(d, 682, 574, (42, 215, 115), "SYNC", radius=8, label_y_offset=13, font_size=15)
    _draw_led_ring(d, 742, 574, (42, 215, 115), "PWR", radius=8, label_y_offset=13, font_size=15)
    return _to_png(img)


@_decal
def tex_vn5650_front() -> bytes:
    """Vector VN5650 matte-black front plate labeling 12 Ethernet channels + 2 CAN FD ports."""
    w, h = 840, 160
    img = _canvas("RGB", (w, h), (22, 25, 30))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(17, bold=True)
    for i in range(6):
        _draw_centered_text(d, 96 + i * 94, 12, f"ETH {i + 1}", fill=(228, 232, 238), font=f)
        _draw_centered_text(d, 96 + i * 94, 130, f"ETH {i + 7}", fill=(228, 232, 238), font=f)
    _draw_centered_text(d, 718, 12, "CAN 1", fill=(228, 232, 238), font=f)
    _draw_centered_text(d, 718, 130, "CAN 2", fill=(228, 232, 238), font=f)
    return _to_png(img)


@_decal
def tex_vn5650_rear() -> bytes:
    """Vector VN5650 matte-black rear host plate labeling 10G Host, SFP+, USB-C, Sync & 12V Power."""
    w, h = 840, 160
    img = _canvas("RGB", (w, h), (22, 25, 30))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(18, bold=True)
    _draw_centered_text(d, 118, 16, "HOST 10G", fill=(228, 232, 238), font=f)
    _draw_centered_text(d, 254, 16, "SFP+", fill=(228, 232, 238), font=f)
    _draw_centered_text(d, 384, 16, "USB-C", fill=(228, 232, 238), font=f)
    _draw_centered_text(d, 558, 16, "DAIO", fill=(228, 232, 238), font=f)
    _draw_centered_text(d, 692, 16, "SYNC", fill=(228, 232, 238), font=f)
    _draw_centered_text(d, 768, 16, "12V DC", fill=(228, 232, 238), font=f)
    return _to_png(img)


# --- Upgraded high-DPI textures for existing instruments & bench accessories -------------------------------


@_decal
def tex_smu_front() -> bytes:
    """Keithley 2450-style SourceMeter SMU front panel with live touchscreen readouts & I-V sweep."""
    w, h = 760, 310
    img = _canvas("RGB", (w, h), (32, 36, 44))
    d = _draw(img)
    d.rounded_rectangle([6, 6, w - 6, h - 6], radius=12, fill=(38, 42, 50), outline=(66, 72, 84), width=3)
    # Top brand header
    d.text((22, 14), "SOURCE MEASURE UNIT  ·  200V / 1A / 20W", fill=(208, 216, 228), font=_font(16, bold=True))
    d.rounded_rectangle([626, 12, 738, 36], radius=5, fill=(28, 148, 76))
    d.text((638, 16), "OUTPUT ON", fill=(246, 252, 248), font=_font(14, bold=True))
    # 5-inch capacitive touchscreen area (left)
    sx0, sy0, sx1, sy1 = 22, 46, 426, 254
    d.rounded_rectangle([sx0, sy0, sx1, sy1], radius=8, fill=(10, 16, 26), outline=(78, 92, 110), width=2)
    # Top blue status strip inside touchscreen
    d.rectangle([sx0 + 2, sy0 + 2, sx1 - 2, sy0 + 28], fill=(22, 58, 96))
    d.text(
        (sx0 + 12, sy0 + 7),
        "4-WIRE SENSE   ·   AUTO RANGE   ·   LOCAL",
        fill=(215, 235, 252),
        font=_font(12, bold=True),
    )
    # Primary MEASURE readout (bright cyan)
    d.text((sx0 + 14, sy0 + 34), "MEASURE CURRENT", fill=(120, 175, 205), font=_font(12, bold=True))
    d.text((sx0 + 14, sy0 + 50), "+124.832 mA", fill=(65, 232, 255), font=_font(36, bold=True, mono=True))
    # Secondary SOURCE readout (amber-gold)
    d.line([(sx0 + 12, sy0 + 98), (sx0 + 266, sy0 + 98)], fill=(38, 52, 70), width=1)
    d.text((sx0 + 14, sy0 + 104), "SOURCE VOLTAGE", fill=(185, 162, 110), font=_font(12, bold=True))
    d.text((sx0 + 14, sy0 + 120), "+5.0000 V", fill=(252, 206, 68), font=_font(28, bold=True, mono=True))
    d.text((sx0 + 14, sy0 + 154), "LIMIT: 250.0 mA", fill=(150, 220, 160), font=_font(13, bold=True, mono=True))
    # Miniature live I-V curve plot on right side of screen
    gx0, gy0, gx1, gy1 = sx0 + 276, sy0 + 38, sx1 - 12, sy0 + 168
    d.rectangle([gx0, gy0, gx1, gy1], fill=(14, 24, 36), outline=(52, 74, 96), width=1)
    for k in range(1, 4):
        gy = gy0 + k * (gy1 - gy0) // 4
        d.line([(gx0 + 1, gy), (gx1 - 1, gy)], fill=(26, 42, 58), width=1)
    pts = []
    for k in range(24):
        t = k / 23.0
        px = gx0 + 6 + int(t * (gx1 - gx0 - 12))
        py = gy1 - 8 - int((t**1.8) * (gy1 - gy0 - 22))
        pts.append((px, py))
    d.line(pts, fill=(65, 232, 255), width=2)
    d.text((gx0 + 6, gy0 + 4), "I-V", fill=(170, 205, 225), font=_font(11, bold=True))
    # Touchscreen softkey bar
    for i, label in enumerate(("SOURCE", "MEAS", "GRAPH", "MENU")):
        kx0 = sx0 + 8 + i * 98
        d.rounded_rectangle(
            [kx0, sy1 - 28, kx0 + 90, sy1 - 6], radius=4, fill=(28, 42, 62), outline=(66, 92, 122), width=1
        )
        _draw_centered_text(d, kx0 + 45, sy1 - 23, label, fill=(224, 236, 248), font=_font(12, bold=True))
    # Front-panel silkscreen labels for power, USB, rotary dial & 4-wire binding posts
    d.text((28, 272), "POWER", fill=(185, 194, 206), font=_font(13, bold=True))
    d.text((112, 272), "USB", fill=(185, 194, 206), font=_font(13, bold=True))
    d.text((456, 52), "NAVIGATE", fill=(185, 194, 206), font=_font(13, bold=True))
    d.text((572, 52), "FORCE", fill=(235, 190, 190), font=_font(14, bold=True))
    d.text((666, 52), "SENSE", fill=(185, 210, 235), font=_font(14, bold=True))
    d.text((544, 108), "HI", fill=(242, 95, 95), font=_font(15, bold=True))
    d.text((544, 194), "LO", fill=(195, 202, 212), font=_font(15, bold=True))
    d.text((646, 266), "GUARD", fill=(110, 220, 130), font=_font(13, bold=True))
    return _to_png(img)


@_decal
def tex_rf_shield_box_front() -> bytes:
    """Industrial Rohde & Schwarz style RF shielded fixture nameplate."""
    w, h = 520, 180
    img = _canvas("RGB", (w, h), (28, 34, 42))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(112, 124, 140), width=3)
    d.rectangle([4, 4, 20, h - 5], fill=(38, 148, 214))
    d.text((38, 22), "RF SHIELDED TEST BOX", fill=(240, 245, 250), font=_font(30, bold=True))
    d.text((38, 66), "100 MHz – 12 GHz   ·   > 85 dB ISOLATION", fill=(120, 205, 245), font=_font(19, bold=True))
    d.line([(38, 104), (w - 28, 104)], fill=(70, 80, 94), width=2)
    d.text((38, 118), "50 OHM RF FEEDTHROUGH  ·  ESD SAFE CHAMBER", fill=(185, 196, 210), font=_font(15, bold=True))
    d.text((38, 144), "CLOSE DRAWER & ENGAGE CAM LOCK BEFORE TX", fill=(242, 188, 68), font=_font(13, bold=True))
    return _to_png(img)


@_decal
def tex_rf_shield_box_rear() -> bytes:
    """Rear bulkhead feedthrough silkscreen for RF shielded test box."""
    w, h = 640, 240
    img = _canvas("RGB", (w, h), (26, 30, 36))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(78, 86, 98), width=3)
    f = _font(18, bold=True)
    for i, lbl in enumerate(("RF 1", "RF 2", "RF 3", "RF 4")):
        _draw_centered_text(d, 92 + i * 86, 26, lbl, fill=(238, 204, 96), font=f)
    _draw_centered_text(d, 456, 26, "USB 3.0", fill=(140, 205, 245), font=f)
    _draw_centered_text(d, 558, 26, "ETH 1G", fill=(140, 205, 245), font=f)
    _draw_centered_text(
        d, 320, 202, "FILTERED RF / DATA BULKHEAD  ·  50 OHM SMA", fill=(176, 186, 198), font=_font(15, bold=True)
    )
    return _to_png(img)


@_decal
def tex_storage_legend(title: str, subtitle: str) -> bytes:
    """White registration and safety legends on a dark slate panel."""
    img = _canvas("RGB", (512, 224), "#18232e")
    draw = _draw(img)
    draw.rounded_rectangle((6, 6, 506, 218), 14, fill="#e6eef3")
    draw.rectangle((10, 10, 502, 44), fill="#225476")
    draw.text((256, 108), title, font=_font(38, bold=True), fill="#172538", anchor="mm")
    draw.text((256, 168), subtitle, font=_font(27), fill="#273e51", anchor="mm")
    return _to_png(img)


@_decal
def tex_key_grid(count: int, cols: int, *, touchscreen: bool = False) -> bytes:
    """Numbered position index. The controls use the same slot numbering as the backplate."""
    w, h = 640, 448
    img = _canvas("RGB", (w, h), "#172638")
    draw = _draw(img)
    rows = math.ceil(count / cols)
    header = 64 if touchscreen else 0
    if touchscreen:
        draw.rectangle((0, 0, w, header), fill="#224c69")
        draw.text((20, 30), "KEY CONTROL", font=_font(30, bold=True), fill="#eafbff", anchor="lm")
        draw.rounded_rectangle((471, 9, 625, 54), 7, fill="#1f7a78")
        draw.text((545, 31), "SIGN IN", font=_font(24, bold=True), fill="#ffffff", anchor="mm")
    dx, dy = w / cols, (h - header) / rows
    for i in range(count):
        row, col = divmod(i, cols)
        x, y = col * dx, header + row * dy
        draw.rounded_rectangle((x + 3, y + 3, x + dx - 4, y + dy - 4), 6, fill="#243c54", outline="#466785", width=2)
        draw.text(
            (x + dx * 0.24, y + dy * 0.28),
            f"{i + 1:02d}",
            font=_font(24, bold=True, mono=True),
            fill="#f5fbff",
            anchor="mm",
        )
        draw.ellipse((x + dx - 17, y + 10, x + dx - 9, y + 18), fill="#75dfae")
    return _to_png(img)


@_decal
def tex_co2_extinguisher_label() -> bytes:
    img = _canvas("RGB", (256, 420), "#ececeb")
    draw = _draw(img)
    draw.rectangle((0, 0, 256, 61), fill="#992230")
    draw.text((128, 30), "FIRE EXTINGUISHER", font=_font(23, bold=True), fill="white", anchor="mm")
    draw.text((128, 123), "CO₂", font=_font(85, bold=True), fill="#253447", anchor="mm")
    draw.text((128, 197), "5 kg", font=_font(34, bold=True), fill="#253447", anchor="mm")
    draw.line((24, 237, 232, 237), fill="#4a5968", width=3)
    for i, label in enumerate(("CARBON DIOXIDE", "DO NOT HOLD HORN", "INSPECTION RECORD")):
        draw.text((128, 271 + 46 * i), label, font=_font(21, bold=True), fill="#253447", anchor="mm")
    return _to_png(img)


@_decal
def tex_storage_foam() -> bytes:
    """Pick-and-pluck foam index whose 12 mm cubes remain visible at close range."""
    img = _canvas("RGB", (640, 144), "#212429")
    draw = _draw(img)
    for row in range(8):
        for col in range(32):
            x, y = col * 20, row * 18
            shade = 34 + (row * 11 + col * 7) % 6
            draw.rectangle((x + 1, y + 1, x + 18, y + 16), fill=(shade, shade + 2, shade + 4))
            draw.line((x + 2, y + 15, x + 17, y + 15), fill="#14191e")
    return _to_png(img)


@_decal
def tex_storage_reel() -> bytes:
    """Carrier tape peeking through the reel flange with a small identification label."""
    img = _canvas("RGB", (640, 514), "#22313d")
    draw = _draw(img)
    for y in range(18, 500, 40):
        draw.rectangle((15, y, 625, y + 26), fill="#334658")
        for x in range(26, 620, 36):
            draw.rounded_rectangle((x, y + 4, x + 22, y + 22), 3, fill="#17242e")
            draw.ellipse((x + 2, y - 6, x + 6, y - 2), fill="#b7bec6")
    draw.rounded_rectangle((193, 160, 447, 356), 15, fill="#fff9df")
    draw.text((320, 224), "SMD REEL", font=_font(37, bold=True), fill="#212a33", anchor="mm")
    draw.text((320, 288), "CARRIER TAPE", font=_font(22, mono=True), fill="#212a33", anchor="mm")
    return _to_png(img)


@_decal
def tex_dry_cabinet_controller() -> bytes:
    """Glowing digital RH% / temperature controller display for ESD dry cabinet."""
    w, h = 480, 140
    img = _canvas("RGB", (w, h), (14, 18, 24))
    d = _draw(img)
    d.rounded_rectangle([4, 4, w - 5, h - 5], radius=8, fill=(14, 18, 24), outline=(74, 84, 98), width=2)
    d.text((18, 12), "DRY STORAGE  ·  ESD SAFE", fill=(150, 170, 190), font=_font(13, bold=True))
    d.rounded_rectangle([358, 10, 464, 30], radius=4, fill=(20, 92, 52))
    d.text((368, 13), "DEHUMIDIFY", fill=(120, 252, 165), font=_font(12, bold=True))
    d.text((20, 38), "03.8", fill=(62, 245, 135), font=_font(54, bold=True, mono=True))
    d.text((160, 64), "%RH", fill=(95, 215, 145), font=_font(22, bold=True))
    d.line([(236, 40), (236, 118)], fill=(46, 56, 70), width=2)
    d.text((254, 40), "23.4", fill=(70, 215, 250), font=_font(42, bold=True, mono=True))
    d.text((368, 56), "C", fill=(125, 210, 240), font=_font(20, bold=True))
    d.text((254, 98), "SET 05.0%  ·  N2 AUTO", fill=(242, 186, 62), font=_font(14, bold=True, mono=True))
    d.text((20, 106), "ULTRA-LOW HUMIDITY", fill=(110, 132, 152), font=_font(12, bold=True))
    return _to_png(img)


@_decal
def tex_usb_can_fd_top() -> bytes:
    """Compact metallic-blue & silver top faceplate for USB-to-CAN FD bus interface."""
    w, h = 480, 280
    img = _canvas("RGB", (w, h), (24, 52, 92))
    d = _draw(img)
    d.rounded_rectangle([6, 6, w - 7, h - 7], radius=14, fill=(24, 52, 92), outline=(140, 178, 224), width=3)
    d.rectangle([16, 18, w - 16, 112], fill=(235, 240, 246))
    d.text((32, 26), "USB-CAN FD", fill=(18, 42, 78), font=_font(42, bold=True))
    d.text((32, 80), "ISO 11898-2  ·  UP TO 12 Mbit/s", fill=(64, 86, 116), font=_font(18, bold=True))
    d.text((30, 134), "GALVANICALLY ISOLATED BUS INTERFACE", fill=(185, 218, 248), font=_font(16, bold=True))
    d.text((30, 166), "DB9:  2=CAN-L   7=CAN-H   3=GND", fill=(150, 188, 222), font=_font(15, bold=True, mono=True))
    for lx, lbl, col in ((120, "PWR", (48, 225, 120)), (240, "CAN", (48, 225, 120)), (360, "ERR", (245, 175, 40))):
        _draw_led_ring(d, lx, 220, col, lbl, radius=9, label_y_offset=14, font_size=15, label_fill=(220, 232, 246))
    return _to_png(img)


@_decal
def tex_ble_devkit_pcb() -> bytes:
    """High-DPI royal-blue PCB silkscreen for Bluetooth LE radio evaluation kit."""
    w, h = 560, 360
    img = _canvas("RGB", (w, h), (16, 54, 118))
    d = _draw(img)
    d.rounded_rectangle([4, 4, w - 5, h - 5], radius=10, outline=(198, 214, 232), width=3)
    # Copper traces & ground stitch vias
    for i in range(12):
        y = 56 + i * 21
        d.line([(46, y), (166, y)], fill=(28, 78, 152), width=2)
        d.line([(394, y), (514, y)], fill=(28, 78, 152), width=2)
    for x in range(36, w - 30, 26):
        d.ellipse([x - 3, 18, x + 3, 24], fill=(212, 178, 72))
        d.ellipse([x - 3, h - 24, x + 3, h - 18], fill=(212, 178, 72))
    # Daughterboard socket silkscreen outline
    d.rectangle([182, 46, 378, 234], outline=(232, 240, 248), width=2)
    d.text((196, 56), "RF MODULE", fill=(232, 240, 248), font=_font(16, bold=True))
    # Header legends
    d.text((54, 34), "P0.0-15", fill=(232, 240, 248), font=_font(13, bold=True))
    d.text((436, 34), "P1.0-15", fill=(232, 240, 248), font=_font(13, bold=True))
    d.text((178, 250), "BLE 5.3 DEV KIT", fill=(242, 246, 252), font=_font(24, bold=True))
    d.text((182, 282), "2.4 GHz RADIO  ·  SWD  ·  UART", fill=(176, 210, 244), font=_font(14, bold=True))
    d.text((88, 314), "RST   USER", fill=(232, 240, 248), font=_font(13, bold=True))
    d.text((374, 314), "USB-C", fill=(232, 240, 248), font=_font(13, bold=True))
    return _to_png(img)


@_decal
def tex_current_profiler_pcb() -> bytes:
    """High-DPI dark-emerald PCB silkscreen for embedded current profiler (PPK2-style)."""
    w, h = 520, 340
    img = _canvas("RGB", (w, h), (14, 78, 42))
    d = _draw(img)
    d.rounded_rectangle([4, 4, w - 5, h - 5], radius=10, outline=(218, 232, 222), width=3)
    # Copper measurement traces
    for i in range(6):
        x = 76 + i * 24
        d.line([(x, 82), (x, 220)], fill=(26, 108, 60), width=3)
    d.text((104, 18), "USB DATA", fill=(238, 244, 240), font=_font(14, bold=True))
    d.text((314, 18), "USB PWR", fill=(238, 244, 240), font=_font(14, bold=True))
    d.rectangle([28, 174, w - 28, 246], fill=(10, 56, 30), outline=(190, 226, 200), width=2)
    d.text((44, 184), "CURRENT PROFILER", fill=(244, 250, 246), font=_font(24, bold=True))
    d.text((44, 216), "100 nA – 1 A  ·  100 kSPS  ·  SOURCE / AMPERE", fill=(168, 232, 186), font=_font(13, bold=True))
    d.text((66, 294), "VOUT  VIN  GND", fill=(238, 244, 240), font=_font(14, bold=True))
    d.text((294, 294), "LOGIC  D0 – D7", fill=(238, 244, 240), font=_font(14, bold=True))
    return _to_png(img)


@_decal
def tex_industrial_usb_hub_top() -> bytes:
    """Crisp matte-anodized industrial top plate for 7-port metal USB hub."""
    w, h = 640, 260
    img = _canvas("RGB", (w, h), (24, 28, 34))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(76, 84, 96), width=3)
    d.rectangle([4, 4, w - 5, 16], fill=(42, 148, 218))
    d.text((24, 28), "HOST USB 3.2", fill=(168, 182, 198), font=_font(15, bold=True))
    d.text((454, 28), "7–48V DC IN +/-", fill=(120, 228, 142), font=_font(15, bold=True))
    d.text((24, 76), "INDUSTRIAL 7-PORT USB 3.2 HUB", fill=(240, 244, 248), font=_font(26, bold=True))
    d.text((24, 114), "15 kV ESD  ·  5 Gbps  ·  DIN / BENCH MOUNT", fill=(132, 196, 238), font=_font(17, bold=True))
    d.line([(20, 166), (w - 20, 166)], fill=(64, 72, 84), width=2)
    f_num = _font(22, bold=True)
    for port in range(7):
        px = 74 + port * 82
        _draw_centered_text(d, px, 184, str(port + 1), fill=(232, 238, 244), font=f_num)
        d.polygon([(px - 7, 218), (px + 7, 218), (px, 232)], fill=(72, 186, 242))
    return _to_png(img)


@_decal
def tex_differential_probe_top() -> bytes:
    """Active high-voltage differential probe top silkscreen with polarity & range markings."""
    w, h = 360, 440
    img = _canvas("RGB", (w, h), (26, 30, 36))
    d = _draw(img)
    d.rounded_rectangle([6, 6, w - 7, h - 7], radius=14, outline=(74, 82, 94), width=3)
    d.rectangle([14, 16, w - 14, 96], fill=(236, 186, 22))
    _draw_centered_text(d, w // 2, 26, "ACTIVE PROBE", fill=(22, 24, 28), font=_font(28, bold=True))
    _draw_centered_text(d, w // 2, 62, "DIFFERENTIAL · 1 GHz", fill=(32, 34, 38), font=_font(18, bold=True))
    _draw_centered_text(d, w // 2, 122, "±42 Vpk CAT I", fill=(235, 240, 246), font=_font(24, bold=True))
    _draw_centered_text(d, w // 2, 158, "50 OHM OUTPUT", fill=(158, 174, 192), font=_font(17, bold=True))
    d.line([(30, 198), (w - 30, 198)], fill=(68, 76, 88), width=2)
    _draw_centered_text(d, w // 2, 214, "ATTENUATION", fill=(170, 184, 200), font=_font(16, bold=True))
    d.text((54, 244), "10:1", fill=(236, 242, 248), font=_font(22, bold=True))
    d.text((238, 244), "100:1", fill=(236, 242, 248), font=_font(22, bold=True))
    _draw_centered_text(d, w // 2, 300, "OVERLOAD / PWR", fill=(140, 225, 165), font=_font(15, bold=True))
    d.text((88, 368), "+", fill=(242, 72, 72), font=_font(44, bold=True))
    d.text((246, 368), "-", fill=(208, 214, 222), font=_font(44, bold=True))
    return _to_png(img)


@_decal
def tex_pcb_holder_board() -> bytes:
    """High-DPI populated DUT PCB silkscreen mounted inside the PCB assembly holder."""
    w, h = 560, 320
    img = _canvas("RGB", (w, h), (16, 94, 44))
    d = _draw(img)
    d.rounded_rectangle([4, 4, w - 5, h - 5], radius=10, outline=(204, 226, 208), width=3)
    # Copper trace fan-out from center MCU
    for i in range(10):
        y = 74 + i * 18
        d.line([(82, y), (220, y)], fill=(30, 128, 62), width=2)
        d.line([(300, y), (484, y)], fill=(30, 128, 62), width=2)
    for i in range(8):
        x = 128 + i * 38
        d.line([(x, 38), (x, 268)], fill=(24, 114, 54), width=2)
    d.rectangle([196, 98, 310, 212], outline=(232, 242, 234), width=2)
    d.text((208, 76), "U1 MCU-M7", fill=(236, 244, 238), font=_font(15, bold=True))
    for i in range(6):
        tx = 82 + i * 74
        d.ellipse([tx - 6, 268, tx + 6, 280], fill=(218, 182, 68), outline=(140, 112, 34), width=1)
        d.text((tx - 12, 284), f"TP{i + 1}", fill=(230, 240, 232), font=_font(12, bold=True))
    d.text((356, 30), "DUT BOARD REV 2.4", fill=(236, 244, 238), font=_font(16, bold=True))
    d.text((356, 54), "CAN / SPI / JTAG", fill=(176, 228, 188), font=_font(14, bold=True))
    return _to_png(img)


# --- New lab hardware, instrument & IT 3D model textures ---------------------------------------------------


@_decal
def tex_breakout_box_top() -> bytes:
    """Brushed-aluminum 32-channel automotive ECU harness breakout box panel."""
    w, h = 760, 420
    img = _canvas("RGB", (w, h), (212, 218, 226))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(98, 108, 120), width=4)
    d.rectangle([4, 4, w - 5, 58], fill=(28, 34, 44))
    d.rectangle([4, 58, w - 5, 66], fill=(196, 16, 46))
    d.text((22, 18), "AUTOMOTIVE ECU BREAKOUT BOX  ·  32-CH", fill=(242, 246, 250), font=_font(21, bold=True))
    d.text((624, 20), "60V / 15A", fill=(244, 194, 58), font=_font(18, bold=True))
    # Row bands & pin numbers aligned with 4x8 banana jack grid
    row_labels = (
        ("PWR / KL30 / KL15", (196, 36, 36)),
        ("CAN-H / CAN-L / FD", (204, 146, 14)),
        ("LIN / FLEXRAY / ETH", (26, 108, 182)),
        ("GND / SENSE / SHIELD", (36, 44, 54)),
    )
    f_row = _font(14, bold=True)
    f_pin = _font(15, bold=True, mono=True)
    for r, (label, col) in enumerate(row_labels):
        ry = 86 + r * 80
        d.rectangle([18, ry, 28, ry + 56], fill=col)
        d.text((38, ry - 2), label, fill=(44, 52, 62), font=f_row)
        for c in range(8):
            px = 78 + c * 86
            pin_no = r * 8 + c + 1
            _draw_centered_text(d, px, ry + 48, f"{pin_no:02d}", fill=(34, 40, 48), font=f_pin)
    return _to_png(img)


@_decal
def tex_ac_source_front() -> bytes:
    """4U programmable AC/DC power source front panel with OLED telemetry and output legends."""
    w, h = 840, 340
    img = _canvas("RGB", (w, h), (26, 30, 38))
    d = _draw(img)
    d.rounded_rectangle([6, 6, w - 7, h - 7], radius=10, fill=(30, 34, 42), outline=(68, 76, 88), width=3)
    d.rectangle([14, 14, w - 14, 48], fill=(20, 24, 30))
    d.text((24, 22), "PROGRAMMABLE AC/DC POWER SOURCE  ·  3 kVA", fill=(214, 222, 232), font=_font(17, bold=True))
    d.rounded_rectangle([702, 18, 818, 44], radius=5, fill=(28, 152, 80))
    d.text((714, 23), "AC OUT ON", fill=(246, 252, 248), font=_font(15, bold=True))
    # High-contrast multi-parameter OLED screen
    d.rounded_rectangle([24, 64, 434, 260], radius=8, fill=(8, 14, 24), outline=(72, 88, 108), width=2)
    d.text((40, 76), "Vrms", fill=(130, 178, 212), font=_font(15, bold=True))
    d.text((40, 96), "230.0 V", fill=(252, 208, 64), font=_font(40, bold=True, mono=True))
    d.text((246, 76), "FREQ", fill=(130, 178, 212), font=_font(15, bold=True))
    d.text((246, 96), "50.00 Hz", fill=(72, 230, 255), font=_font(34, bold=True, mono=True))
    d.line([(36, 152), (420, 152)], fill=(38, 52, 68), width=2)
    d.text((40, 164), "Irms: 4.82 A", fill=(90, 238, 145), font=_font(24, bold=True, mono=True))
    d.text((246, 164), "P: 1.11 kVA", fill=(235, 240, 248), font=_font(22, bold=True, mono=True))
    d.text(
        (40, 212),
        "PF 0.99   ·   PHASE 0.0°   ·   AC+DC MODE",
        fill=(166, 198, 224),
        font=_font(15, bold=True, mono=True),
    )
    # Right-side control & output legends
    d.text((464, 68), "VOLTAGE / FREQ", fill=(185, 196, 210), font=_font(14, bold=True))
    d.text((640, 68), "AC TEST OUTLET", fill=(242, 188, 68), font=_font(14, bold=True))
    d.text((464, 282), "POWER", fill=(185, 196, 210), font=_font(14, bold=True))
    d.text((612, 282), "L    N    PE   OUTPUT", fill=(236, 176, 176), font=_font(14, bold=True))
    return _to_png(img)


@_decal
def tex_vna_screen() -> bytes:
    """High-DPI RF Vector Network Analyzer dual display: Smith Chart + S11/S21 log magnitude."""
    w, h = 680, 420
    img = _canvas("RGB", (w, h), (10, 14, 22))
    d = _draw(img)
    # Top banner
    d.rectangle([0, 0, w - 1, 34], fill=(18, 28, 44))
    d.text(
        (14, 8), "VNA  ·  100 MHz – 18.0 GHz   IFBW 1 kHz   CAL ON", fill=(214, 232, 248), font=_font(15, bold=True)
    )
    d.text((572, 8), "2-PORT", fill=(72, 232, 148), font=_font(15, bold=True))
    # Left pane: Smith Chart
    cx, cy, r = 168, 212, 134
    d.rectangle([14, 44, 326, 376], fill=(12, 18, 28), outline=(52, 68, 88), width=2)
    d.text((24, 52), "Tr1  S11  Smith  50 Ω", fill=(74, 224, 255), font=_font(14, bold=True))
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(76, 102, 128), width=2)
    d.line([(cx - r, cy), (cx + r, cy)], fill=(54, 76, 98), width=1)
    # Constant-resistance circles touching right edge (cx + r, cy)
    for frac in (0.35, 0.55, 0.78):
        rr = int(r * frac)
        d.ellipse([cx + r - 2 * rr, cy - rr, cx + r, cy + rr], outline=(42, 62, 82), width=1)
    # Constant-reactance arcs (upper/lower)
    for sign in (-1, 1):
        d.arc(
            [cx, cy + sign * 2 - r, cx + 2 * r, cy + sign * 2 + r],
            120 if sign > 0 else 180,
            180 if sign > 0 else 240,
            fill=(42, 62, 82),
            width=1,
        )
    # S11 spiral locus
    smith_pts = []
    for k in range(60):
        t = k / 59.0
        ang = 0.6 + t * 4.4
        rad = r * (0.72 - 0.54 * math.sin(t * math.pi))
        smith_pts.append((cx + int(rad * math.cos(ang)), cy + int(rad * math.sin(ang))))
    d.line(smith_pts, fill=(74, 224, 255), width=3)
    # Right pane: S11 / S21 Log Mag plot
    gx0, gy0, gx1, gy1 = 342, 44, 666, 376
    d.rectangle([gx0, gy0, gx1, gy1], fill=(12, 18, 28), outline=(52, 68, 88), width=2)
    d.text((gx0 + 10, gy0 + 8), "Tr2 S21  10 dB/div", fill=(252, 206, 62), font=_font(14, bold=True))
    d.text((gx0 + 178, gy0 + 8), "M1: -24.8 dB", fill=(74, 224, 255), font=_font(14, bold=True))
    for i in range(1, 8):
        x = gx0 + i * (gx1 - gx0) // 8
        d.line([(x, gy0 + 34), (x, gy1 - 24)], fill=(28, 42, 58), width=1)
    for j in range(1, 6):
        y = gy0 + 34 + j * (gy1 - gy0 - 58) // 6
        d.line([(gx0 + 6, y), (gx1 - 6, y)], fill=(28, 42, 58), width=1)
    s21_pts, s11_pts = [], []
    for k in range(72):
        t = k / 71.0
        px = gx0 + 10 + int(t * (gx1 - gx0 - 20))
        # Bandpass S21 curve (gold)
        passband = math.exp(-(((t - 0.52) / 0.22) ** 2))
        py21 = gy1 - 36 - int(passband * 228)
        s21_pts.append((px, py21))
        # Return-loss S11 notch (cyan)
        notch = 0.82 * math.exp(-(((t - 0.52) / 0.08) ** 2)) + 0.35 * math.exp(-(((t - 0.38) / 0.07) ** 2))
        py11 = gy0 + 72 + int(notch * 215)
        s11_pts.append((px, py11))
    d.line(s21_pts, fill=(252, 206, 62), width=3)
    d.line(s11_pts, fill=(74, 224, 255), width=2)
    # Bottom status bar
    d.rectangle([0, 386, w - 1, h - 1], fill=(18, 28, 44))
    d.text(
        (14, 393),
        "START 100 MHz     CENTER 9.05 GHz     STOP 18.0 GHz     PWR 0 dBm",
        fill=(186, 206, 226),
        font=_font(13, bold=True, mono=True),
    )
    return _to_png(img)


@_decal
def tex_hot_air_front() -> bytes:
    """Digital hot-air SMD rework station front panel with temp & airflow readouts."""
    w, h = 520, 220
    img = _canvas("RGB", (w, h), (24, 28, 36))
    d = _draw(img)
    d.rounded_rectangle([6, 6, w - 7, h - 7], radius=10, fill=(26, 30, 38), outline=(66, 74, 88), width=3)
    d.text((22, 16), "HOT-AIR SMD REWORK  ·  1000W", fill=(208, 218, 228), font=_font(17, bold=True))
    # Dual glowing LED readout window
    d.rounded_rectangle([22, 48, 336, 152], radius=8, fill=(10, 12, 18), outline=(72, 82, 98), width=2)
    d.text((38, 56), "TEMP", fill=(215, 110, 110), font=_font(13, bold=True))
    d.text((36, 74), "380", fill=(255, 68, 58), font=_font(58, bold=True, mono=True))
    d.text((148, 96), "C", fill=(245, 110, 100), font=_font(24, bold=True))
    d.line([(188, 56), (188, 144)], fill=(44, 52, 66), width=2)
    d.text((204, 56), "AIRFLOW", fill=(110, 200, 230), font=_font(13, bold=True))
    d.text((204, 78), "65%", fill=(68, 222, 255), font=_font(44, bold=True, mono=True))
    # Preset channel buttons CH1/CH2/CH3
    for i, lbl in enumerate(("CH1", "CH2", "CH3")):
        bx = 354 + i * 50
        d.rounded_rectangle([bx, 58, bx + 42, 90], radius=5, fill=(44, 54, 68), outline=(92, 108, 126), width=1)
        _draw_centered_text(d, bx + 21, 66, lbl, fill=(230, 238, 246), font=_font(13, bold=True))
    d.text((356, 110), "PREHEAT 160C", fill=(245, 178, 52), font=_font(15, bold=True))
    d.text(
        (24, 176), "ESD SAFE   ·   BRUSHLESS TURBINE   ·   AUTO COOL", fill=(142, 160, 178), font=_font(14, bold=True)
    )
    return _to_png(img)


@_decal
def tex_bms_simulator_front() -> bytes:
    """2U 12-channel EV/BMS battery cell simulator front panel with cell-stack OLED bargraph."""
    w, h = 900, 200
    img = _canvas("RGB", (w, h), (26, 30, 38))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(68, 76, 88), width=3)
    d.rectangle([4, 4, w - 5, 36], fill=(18, 22, 28))
    d.rectangle([4, 36, w - 5, 41], fill=(34, 178, 118))
    d.text(
        (18, 10),
        "EV BMS BATTERY CELL SIMULATOR  ·  12-CH ISOLATED (0–5V / 5A)",
        fill=(224, 234, 242),
        font=_font(16, bold=True),
    )
    d.rounded_rectangle([768, 8, 884, 31], radius=4, fill=(24, 134, 76))
    d.text((778, 12), "HV ISO OK", fill=(240, 252, 244), font=_font(13, bold=True))
    # OLED Cell Stack Display (left)
    d.rounded_rectangle([18, 52, 344, 184], radius=6, fill=(8, 16, 24), outline=(70, 92, 110), width=2)
    d.text(
        (28, 58), "PACK 44.66 V   ·   SOC 78%   ·   25.0 C", fill=(104, 240, 165), font=_font(13, bold=True, mono=True)
    )
    for i in range(12):
        bx = 28 + i * 25
        bar_h = 56 + (i % 3) * 6
        d.rectangle([bx, 152 - bar_h, bx + 17, 152], fill=(42, 206, 138))
        d.text((bx + 2, 158), f"{i + 1:02d}", fill=(168, 198, 212), font=_font(10, bold=True, mono=True))
    # Channel terminal labels on right
    d.text((366, 54), "CELL OUTPUTS  (CH 1 – CH 12  ·  SENSE +/-)", fill=(204, 214, 226), font=_font(15, bold=True))
    for i in range(6):
        _draw_centered_text(
            d, 404 + i * 82, 82, f"C{i * 2 + 1}/C{i * 2 + 2}", fill=(176, 226, 190), font=_font(14, bold=True)
        )
    return _to_png(img)


@_decal
def tex_fume_extractor_panel() -> bytes:
    """Control panel display for benchtop ESD solder fume extractor."""
    w, h = 360, 180
    img = _canvas("RGB", (w, h), (22, 32, 42))
    d = _draw(img)
    d.rounded_rectangle([6, 6, w - 7, h - 7], radius=8, outline=(74, 92, 110), width=3)
    d.text((20, 16), "HEPA / CARBON EXTRACTOR", fill=(214, 228, 240), font=_font(18, bold=True))
    d.rounded_rectangle([20, 48, 340, 128], radius=6, fill=(10, 18, 26), outline=(58, 86, 108), width=2)
    d.text((34, 58), "FILTER 92%", fill=(72, 238, 142), font=_font(26, bold=True, mono=True))
    d.text((216, 64), "140 m3/h", fill=(74, 218, 252), font=_font(20, bold=True, mono=True))
    # Speed bars
    d.text((34, 98), "FAN", fill=(164, 188, 208), font=_font(14, bold=True))
    for i in range(6):
        col = (68, 216, 248) if i < 5 else (42, 54, 68)
        d.rectangle([82 + i * 38, 98, 112 + i * 38, 114], fill=col)
    d.text((22, 144), "ESD SAFE  ·  H13 HEPA  ·  LOW NOISE", fill=(144, 174, 198), font=_font(13, bold=True))
    return _to_png(img)


@_decal
def tex_kvm_screen() -> bytes:
    """17-inch rackmount KVM console dark Linux terminal display."""
    w, h = 640, 420
    img = _canvas("RGB", (w, h), (14, 18, 24))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, 32], fill=(28, 38, 54))
    d.text(
        (14, 7),
        "KVM CONSOLE  ·  PORT 03: lab-hil-node-01  (1920x1080)",
        fill=(214, 228, 246),
        font=_font(14, bold=True),
    )
    f_term = _font(15, bold=False, mono=True)
    lines = (
        ("Linux 6.8 LTS lab-hil-node-01 tty1", (210, 222, 236)),
        ("", (0, 0, 0)),
        ("[  OK  ] Started LabMango Telemetry Agent.", (72, 232, 138)),
        ("[  OK  ] Mounted /srv/hil-captures (NVMe RAID-1).", (72, 232, 138)),
        ("[  OK  ] Reached target Bus Real-Time Bridge.", (72, 232, 138)),
        ("", (0, 0, 0)),
        ("Host: 10.24.0.12   Load: 0.42   Temp: 38.2 C", (92, 208, 248)),
        ("IFACE  eth0 UP 10GbE  |  can0 UP 5M FD  |  can1 UP 2M", (244, 202, 74)),
        ("", (0, 0, 0)),
        ("lab-ops@lab-hil-node-01:~$ systemctl status lab-agent", (226, 234, 244)),
        ("● lab-agent.service - Active: active (running)", (72, 232, 138)),
        ("lab-ops@lab-hil-node-01:~$ _", (240, 246, 252)),
    )
    for i, (txt, col) in enumerate(lines):
        if txt:
            d.text((18, 48 + i * 27), txt, fill=col, font=f_term)
    return _to_png(img)


@_decal
def tex_edge_gateway_front() -> bytes:
    """Fanless rugged industrial edge PC & DIN gateway front silkscreen."""
    w, h = 680, 200
    img = _canvas("RGB", (w, h), (22, 26, 32))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(62, 70, 82), width=3)
    d.rectangle([4, 4, w - 5, 36], fill=(32, 38, 48))
    d.text(
        (18, 10), "INDUSTRIAL EDGE GATEWAY  ·  FANLESS PoE / CAN / 5G", fill=(224, 232, 242), font=_font(16, bold=True)
    )
    f = _font(14, bold=True)
    for i in range(4):
        _draw_centered_text(d, 74 + i * 74, 48, f"PoE {i + 1}", fill=(140, 210, 248), font=f)
    _draw_centered_text(d, 386, 48, "USB 3.2", fill=(214, 222, 232), font=f)
    _draw_centered_text(d, 496, 48, "COM/CAN", fill=(244, 202, 82), font=f)
    _draw_centered_text(d, 614, 48, "9-48V DC", fill=(116, 232, 146), font=f)
    d.text((22, 170), "PWR   HDD   5G   CAN   WDT", fill=(176, 190, 206), font=_font(13, bold=True))
    return _to_png(img)


@_decal
def tex_lidar_radar_label() -> bytes:
    """ADAS LiDAR & 77 GHz mmWave radar sensor DUT calibration baseplate label."""
    w, h = 420, 220
    img = _canvas("RGB", (w, h), (26, 30, 38))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(84, 96, 112), width=3)
    d.rectangle([4, 4, w - 5, 42], fill=(20, 96, 152))
    d.text((18, 11), "ADAS SENSOR DUT RIG", fill=(242, 248, 254), font=_font(20, bold=True))
    d.text((18, 60), "LiDAR: 128-CH · 905 nm CLASS 1", fill=(86, 226, 252), font=_font(16, bold=True))
    d.text((18, 92), "RADAR: 77 GHz 4D mmWave", fill=(246, 204, 72), font=_font(16, bold=True))
    d.line([(18, 128), (w - 18, 128)], fill=(66, 76, 90), width=2)
    d.text((18, 142), "1000BASE-T1  ·  FAKRA  ·  PTP SYNC", fill=(192, 204, 218), font=_font(15, bold=True))
    d.text((18, 176), "BORESIGHT CALIBRATED  ±0.05°", fill=(118, 232, 152), font=_font(14, bold=True))
    return _to_png(img)


# --- Precision test, EMC compliance, thermal & prototyping lab equipment -----------------------------------


@_decal
def tex_lcr_meter_screen() -> bytes:
    """High-DPI Keysight E4980A / Hioki IM3536 style LCR & impedance analyzer TFT display."""
    w, h = 760, 400
    img = _canvas("RGB", (w, h), (10, 14, 22))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, 38], fill=(20, 32, 50))
    d.text((16, 9), "PRECISION LCR METER  ·  20 Hz – 2 MHz", fill=(218, 234, 248), font=_font(16, bold=True))
    d.rounded_rectangle([590, 6, 744, 32], radius=4, fill=(24, 134, 78))
    d.text((602, 10), "4-TERM KELVIN", fill=(244, 252, 246), font=_font(13, bold=True))
    # Primary Cp / D measurement readouts.
    d.rounded_rectangle([14, 48, 598, 252], radius=8, fill=(12, 18, 28), outline=(54, 72, 94), width=2)
    d.text((28, 58), "Cp", fill=(252, 212, 72), font=_font(26, bold=True))
    d.text((98, 56), "47.024", fill=(255, 222, 82), font=_font(64, bold=True, mono=True))
    d.text((382, 86), "nF", fill=(252, 212, 72), font=_font(32, bold=True))
    d.line([(26, 144), (584, 144)], fill=(38, 52, 70), width=2)
    d.text((28, 160), "D", fill=(74, 226, 255), font=_font(26, bold=True))
    d.text((98, 156), "0.00142", fill=(84, 232, 255), font=_font(54, bold=True, mono=True))
    d.text((404, 164), "|Z| 33.845 Ω", fill=(182, 236, 198), font=_font(20, bold=True, mono=True))
    d.text((404, 196), "θ  -89.92°", fill=(182, 236, 198), font=_font(20, bold=True, mono=True))
    # Test signal parameter tiles.
    params = (
        ("FREQ", "100.0 kHz", (84, 224, 255)),
        ("LEVEL", "1.00 Vrms", (252, 206, 68)),
        ("DC BIAS", "0.00 V OFF", (176, 194, 212)),
        ("SPEED", "MED · AVG 4", (98, 234, 154)),
    )
    for i, (lbl, val, col) in enumerate(params):
        px = 14 + i * 148
        d.rounded_rectangle([px, 266, px + 140, 344], radius=6, fill=(16, 24, 36), outline=(52, 68, 88), width=2)
        d.text((px + 10, 274), lbl, fill=(142, 164, 188), font=_font(13, bold=True))
        d.text((px + 10, 302), val, fill=col, font=_font(17, bold=True, mono=True))
    # Right softkey menu bar.
    softkeys = ("FUNC\nCp-D", "FREQ\n100k", "LEVEL\n1.0V", "CORR\nOPEN", "TRIG\nINT")
    for i, sk in enumerate(softkeys):
        sy = 48 + i * 60
        d.rounded_rectangle([612, sy, 746, sy + 52], radius=5, fill=(28, 42, 62), outline=(74, 102, 134), width=2)
        lines = sk.split("\n")
        _draw_centered_text(d, 679, sy + 7, lines[0], fill=(154, 188, 222), font=_font(12, bold=True))
        _draw_centered_text(d, 679, sy + 26, lines[1], fill=(238, 246, 254), font=_font(15, bold=True))
    d.rectangle([0, 360, w - 1, h - 1], fill=(18, 28, 44))
    d.text(
        (16, 370),
        "ESR 48.1 mΩ   ·   OPEN/SHORT CAL ON   ·   AUTO RANGE   ·   LAN/GPIB",
        fill=(184, 204, 224),
        font=_font(13, bold=True, mono=True),
    )
    return _to_png(img)


@_decal
def tex_lcr_meter_panel() -> bytes:
    """Silkscreened 4-terminal Kelvin BNC bulkhead label strip for LCR meter."""
    w, h = 640, 120
    img = _canvas("RGB", (w, h), (26, 30, 38))
    d = _draw(img)
    d.rectangle([3, 3, w - 4, h - 4], outline=(76, 86, 100), width=2)
    labels = (("Hcur", (236, 94, 94)), ("Hpot", (246, 198, 68)), ("Lpot", (86, 212, 248)), ("Lcur", (92, 224, 148)))
    for i, (lbl, col) in enumerate(labels):
        cx = 76 + i * 124
        _draw_centered_text(d, cx, 14, lbl, fill=col, font=_font(24, bold=True))
    _draw_centered_text(d, 566, 14, "GUARD", fill=(208, 216, 226), font=_font(20, bold=True))
    d.line([(20, 82), (w - 20, 82)], fill=(64, 74, 88), width=2)
    _draw_centered_text(
        d,
        w // 2,
        90,
        "UNKNOWN  ·  ±42V PEAK MAX  ·  DISCHARGE CAPACITOR",
        fill=(224, 186, 78),
        font=_font(14, bold=True),
    )
    return _to_png(img)


@_decal
def tex_power_analyzer_screen() -> bytes:
    """High-DPI Yokogawa WT1800E / WT5000 style multi-channel precision power analyzer TFT."""
    w, h = 860, 440
    img = _canvas("RGB", (w, h), (10, 14, 22))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, 36], fill=(18, 30, 48))
    d.text((16, 8), "PRECISION POWER ANALYZER  ·  4-ELEMENT  ·  3P4W", fill=(218, 232, 248), font=_font(16, bold=True))
    d.rounded_rectangle([684, 6, 844, 30], radius=4, fill=(22, 128, 76))
    d.text((698, 9), "SYNC 50.00 Hz", fill=(244, 252, 246), font=_font(13, bold=True))
    # Left numeric measurement tiles.
    rows = (
        ("Urms1", "230.42", "V", (252, 214, 68)),
        ("Irms1", "14.852", "A", (74, 226, 255)),
        ("P Σ", "10.214", "kW", (92, 238, 150)),
        ("PF λ", "0.9942", "", (232, 240, 250)),
        ("η EFF", "96.42", "%", (255, 168, 72)),
    )
    for i, (lbl, val, unit, col) in enumerate(rows):
        ry = 48 + i * 70
        d.rounded_rectangle([14, ry, 396, ry + 62], radius=6, fill=(14, 22, 34), outline=(48, 66, 88), width=2)
        d.text((26, ry + 18), lbl, fill=(146, 174, 202), font=_font(18, bold=True))
        d.text((134, ry + 10), val, fill=col, font=_font(36, bold=True, mono=True))
        if unit:
            d.text((336, ry + 20), unit, fill=col, font=_font(20, bold=True))
    # Top-right: 3-phase voltage/current waveform scope pane.
    wx0, wy0, wx1, wy1 = 412, 48, 846, 222
    d.rounded_rectangle([wx0, wy0, wx1, wy1], radius=6, fill=(12, 18, 28), outline=(48, 66, 88), width=2)
    d.text((wx0 + 12, wy0 + 8), "3-PHASE WAVEFORMS (U1/U2/U3 · I1)", fill=(182, 206, 228), font=_font(13, bold=True))
    mid_y = (wy0 + wy1) // 2 + 10
    d.line([(wx0 + 10, mid_y), (wx1 - 10, mid_y)], fill=(36, 52, 70), width=1)
    for phase, col, amp in ((0.0, (252, 214, 68), 54), (2.094, (74, 226, 255), 54), (4.189, (242, 108, 128), 54)):
        pts = []
        for k in range(72):
            t = k / 71.0
            px = wx0 + 14 + int(t * (wx1 - wx0 - 28))
            py = mid_y - int(amp * math.sin(t * 4 * math.pi + phase))
            pts.append((px, py))
        d.line(pts, fill=col, width=2)
    # Bottom-right: Harmonic order spectrum H1..H19 bargraph.
    hx0, hy0, hx1, hy1 = 412, 234, 846, 392
    d.rounded_rectangle([hx0, hy0, hx1, hy1], radius=6, fill=(12, 18, 28), outline=(48, 66, 88), width=2)
    d.text(
        (hx0 + 12, hy0 + 8),
        "HARMONICS (IEC 61000-3-2)   THD-I: 1.24%",
        fill=(182, 206, 228),
        font=_font(13, bold=True),
    )
    heights = (104, 10, 44, 8, 62, 6, 36, 5, 24, 4, 18, 4, 14, 3, 10)
    for i, bh in enumerate(heights):
        bx = hx0 + 18 + i * 27
        col = (74, 226, 255) if i == 0 else ((252, 186, 62) if i in (2, 4, 6) else (62, 134, 186))
        d.rectangle([bx, hy1 - 24 - bh, bx + 17, hy1 - 24], fill=col)
        if i % 2 == 0:
            d.text((bx + 2, hy1 - 19), f"{i + 1}", fill=(142, 166, 188), font=_font(11, bold=True, mono=True))
    d.rectangle([0, 404, w - 1, h - 1], fill=(18, 30, 48))
    d.text(
        (16, 414),
        "EL1-3: 300V/30A   ·   EL4 DC BUS: 400.2 V / 26.4 A   ·   INTEG ON   ·   USB LOG",
        fill=(186, 208, 228),
        font=_font(13, bold=True, mono=True),
    )
    return _to_png(img)


@_decal
def tex_daq_mainframe_screen() -> bytes:
    """Keysight DAQ970A-style multi-channel data acquisition & switch unit scan display."""
    w, h = 760, 320
    img = _canvas("RGB", (w, h), (10, 15, 24))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, 36], fill=(18, 34, 54))
    d.text((16, 8), "DAQ SWITCH SYSTEM  ·  3-SLOT MAINFRAME", fill=(220, 236, 250), font=_font(16, bold=True))
    d.rounded_rectangle([586, 6, 746, 30], radius=4, fill=(26, 144, 84))
    d.text((600, 9), "SCANNING 250/s", fill=(244, 252, 246), font=_font(13, bold=True))
    # Left channel scan table.
    channels = (
        ("CH101", "TC-K", "24.62 °C", (74, 226, 255), "OK"),
        ("CH102", "TC-K", "68.45 °C", (252, 186, 58), "HI"),
        ("CH103", "DCV", "12.041 V", (92, 238, 150), "OK"),
        ("CH201", "DCV", "3.3125 V", (92, 238, 150), "OK"),
        ("CH202", "4W-Ω", "99.842 Ω", (218, 232, 248), "OK"),
    )
    for i, (ch, kind, val, col, st) in enumerate(channels):
        ry = 46 + i * 44
        bg = (16, 24, 36) if i % 2 == 0 else (12, 19, 30)
        d.rounded_rectangle([14, ry, 472, ry + 38], radius=4, fill=bg, outline=(42, 58, 78), width=1)
        d.text((24, ry + 9), ch, fill=(144, 188, 224), font=_font(17, bold=True, mono=True))
        d.text((110, ry + 10), kind, fill=(142, 160, 178), font=_font(15, bold=True))
        d.text((196, ry + 8), val, fill=col, font=_font(20, bold=True, mono=True))
        pill_col = (24, 128, 74) if st == "OK" else (196, 114, 18)
        d.rounded_rectangle([414, ry + 7, 462, ry + 31], radius=4, fill=pill_col)
        _draw_centered_text(d, 438, ry + 11, st, fill=(248, 252, 250), font=_font(13, bold=True))
    # Right live trend sparkline panel.
    tx0, ty0, tx1, ty1 = 486, 46, 746, 260
    d.rounded_rectangle([tx0, ty0, tx1, ty1], radius=6, fill=(12, 18, 28), outline=(52, 70, 92), width=2)
    d.text((tx0 + 12, ty0 + 8), "TREND: CH102 TEMP", fill=(252, 194, 72), font=_font(14, bold=True))
    for g in range(1, 4):
        gy = ty0 + 36 + g * 40
        d.line([(tx0 + 8, gy), (tx1 - 8, gy)], fill=(30, 44, 62), width=1)
    pts = []
    for k in range(44):
        t = k / 43.0
        px = tx0 + 14 + int(t * (tx1 - tx0 - 28))
        py = ty1 - 30 - int((0.28 + 0.56 * (1 - math.exp(-3.0 * t)) + 0.05 * math.sin(t * 14)) * 136)
        pts.append((px, py))
    d.line(pts, fill=(252, 188, 62), width=3)
    d.text((tx0 + 12, ty1 - 24), "SLOT1: 20CH MUX  SLOT2: MATRIX", fill=(148, 176, 202), font=_font(11, bold=True))
    d.rectangle([0, 278, w - 1, h - 1], fill=(18, 34, 54))
    d.text(
        (16, 289),
        "MEM: 48,210 RDGS   ·   USB STICK READY   ·   LAN 10.24.0.44   ·   6.5 DIGIT DMM",
        fill=(186, 208, 228),
        font=_font(13, bold=True, mono=True),
    )
    return _to_png(img)


@_decal
def tex_esd_simulator_front() -> bytes:
    """IEC 61000-4-2 ESD immunity simulator base station front display & hazard panel."""
    w, h = 620, 260
    img = _canvas("RGB", (w, h), (24, 28, 36))
    d = _draw(img)
    d.rounded_rectangle([6, 6, w - 7, h - 7], radius=10, fill=(26, 30, 38), outline=(74, 82, 94), width=3)
    # Yellow/black ESD compliance header stripe.
    d.rectangle([12, 12, w - 12, 46], fill=(228, 182, 18))
    d.text((24, 18), "IEC 61000-4-2  ·  ESD SIMULATOR  30 kV", fill=(18, 20, 24), font=_font(18, bold=True))
    d.rounded_rectangle([490, 16, 600, 42], radius=4, fill=(198, 26, 34))
    _draw_centered_text(d, 545, 21, "HV ARMED", fill=(252, 248, 248), font=_font(14, bold=True))
    # Main glowing HV discharge screen.
    d.rounded_rectangle([20, 58, 412, 198], radius=8, fill=(10, 14, 22), outline=(72, 86, 104), width=2)
    d.text((34, 68), "DISCHARGE VOLTAGE", fill=(148, 174, 198), font=_font(14, bold=True))
    d.text((34, 88), "+8.0 kV", fill=(255, 186, 48), font=_font(58, bold=True, mono=True))
    d.text((284, 72), "CONTACT", fill=(74, 226, 255), font=_font(18, bold=True))
    d.text((284, 98), "150 pF", fill=(194, 212, 228), font=_font(17, bold=True, mono=True))
    d.text((284, 122), "330 Ω", fill=(194, 212, 228), font=_font(17, bold=True, mono=True))
    d.line([(32, 158), (398, 158)], fill=(40, 52, 68), width=2)
    d.text(
        (34, 166), "PULSES: 010/010   1.0 Hz   POL: +/-", fill=(106, 236, 158), font=_font(15, bold=True, mono=True)
    )
    # Right status & network legend.
    d.rounded_rectangle([428, 58, 600, 198], radius=8, fill=(20, 24, 32), outline=(66, 76, 90), width=2)
    d.text((442, 70), "RC NETWORK", fill=(238, 192, 62), font=_font(14, bold=True))
    d.text((442, 94), "ISO 10605 OK", fill=(198, 214, 228), font=_font(15, bold=True))
    d.text((442, 120), "GND RETURN", fill=(102, 230, 152), font=_font(14, bold=True))
    d.text((442, 144), "INTERLOCK OK", fill=(102, 230, 152), font=_font(14, bold=True))
    d.text((442, 170), "TIP: CONICAL", fill=(74, 220, 252), font=_font(14, bold=True))
    d.text(
        (22, 216),
        "CAUTION: HIGH VOLTAGE ELECTROSTATIC DISCHARGE  ·  USE ESD GROUND STRAP",
        fill=(232, 192, 68),
        font=_font(13, bold=True),
    )
    return _to_png(img)


@_decal
def tex_esd_gun_rear() -> bytes:
    """Compact rear trigger-counter LCD on the back of the ESD discharge pistol."""
    w, h = 280, 160
    img = _canvas("RGB", (w, h), (12, 18, 26))
    d = _draw(img)
    d.rounded_rectangle([4, 4, w - 5, h - 5], radius=8, fill=(14, 20, 30), outline=(72, 92, 114), width=3)
    d.text((18, 14), "CONTACT  ·  150pF/330Ω", fill=(142, 186, 218), font=_font(15, bold=True))
    d.text((18, 44), "+8.0 kV", fill=(255, 194, 52), font=_font(48, bold=True, mono=True))
    d.rounded_rectangle([18, 112, 112, 142], radius=4, fill=(24, 142, 82))
    _draw_centered_text(d, 65, 118, "READY", fill=(246, 252, 248), font=_font(15, bold=True))
    d.text((132, 116), "CNT: 010", fill=(94, 232, 255), font=_font(20, bold=True, mono=True))
    return _to_png(img)


@_decal
def tex_hipot_front() -> bytes:
    """Chroma 19032 / Hioki ST5520 style AC/DC Hipot & insulation safety analyzer front panel."""
    w, h = 900, 280
    img = _canvas("RGB", (w, h), (26, 30, 38))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(70, 78, 92), width=3)
    d.rectangle([4, 4, w - 5, 40], fill=(18, 22, 30))
    d.text(
        (18, 11),
        "ELECTRICAL SAFETY ANALYZER  ·  AC/DC HIPOT & IR  ·  5 kV / 6 kV",
        fill=(224, 234, 244),
        font=_font(16, bold=True),
    )
    # Left live compliance LCD.
    d.rounded_rectangle([18, 52, 412, 260], radius=8, fill=(10, 16, 26), outline=(66, 86, 108), width=2)
    d.text((32, 62), "STEP 01 · AC WITHSTAND (ACW)", fill=(134, 184, 222), font=_font(15, bold=True))
    d.text((32, 88), "1.500 kV", fill=(252, 212, 68), font=_font(44, bold=True, mono=True))
    d.text((32, 146), "LEAK: 0.24 mA", fill=(84, 226, 255), font=_font(24, bold=True, mono=True))
    d.text((32, 182), "IR 500V: >9.99 GΩ", fill=(176, 212, 232), font=_font(18, bold=True, mono=True))
    d.text(
        (32, 216), "RAMP 2.0s  ·  DWELL 60.0s  ·  ARC OFF", fill=(144, 168, 190), font=_font(14, bold=True, mono=True)
    )
    d.rounded_rectangle([290, 96, 396, 166], radius=6, fill=(24, 152, 84))
    _draw_centered_text(d, 343, 116, "PASS", fill=(246, 254, 248), font=_font(30, bold=True))
    # Center HV caution banner above shrouded terminals.
    d.rounded_rectangle([430, 52, 698, 98], radius=4, fill=(230, 180, 18))
    _draw_centered_text(d, 564, 60, "DANGER · HIGH VOLTAGE", fill=(20, 20, 24), font=_font(17, bold=True))
    _draw_centered_text(d, 564, 80, "5 kV AC / 6 kV DC OUTPUT", fill=(168, 18, 22), font=_font(13, bold=True))
    d.text((456, 232), "HV OUT        RETURN        GUARD", fill=(224, 210, 186), font=_font(14, bold=True))
    # Right safety button legends.
    _draw_centered_text(d, 796, 60, "SAFETY CONTROL", fill=(198, 210, 224), font=_font(15, bold=True))
    _draw_centered_text(d, 756, 232, "TEST", fill=(102, 236, 154), font=_font(15, bold=True))
    _draw_centered_text(d, 838, 232, "STOP", fill=(248, 108, 108), font=_font(15, bold=True))
    return _to_png(img)


@_decal
def tex_rf_siggen_screen() -> bytes:
    """Rohde & Schwarz SMBV100B / Keysight MXG style RF Vector Signal Generator touchscreen."""
    w, h = 800, 420
    img = _canvas("RGB", (w, h), (10, 14, 22))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, 38], fill=(18, 30, 48))
    d.text((16, 9), "RF VECTOR SIGNAL GENERATOR  ·  8 kHz – 6.0 GHz", fill=(218, 234, 250), font=_font(16, bold=True))
    d.rounded_rectangle([588, 6, 682, 32], radius=4, fill=(24, 152, 84))
    _draw_centered_text(d, 635, 11, "RF ON", fill=(246, 254, 248), font=_font(14, bold=True))
    d.rounded_rectangle([692, 6, 786, 32], radius=4, fill=(24, 114, 186))
    _draw_centered_text(d, 739, 11, "MOD ON", fill=(246, 252, 255), font=_font(14, bold=True))
    # Main frequency & power level banner.
    d.rounded_rectangle([14, 48, 786, 186], radius=8, fill=(13, 20, 32), outline=(56, 76, 98), width=2)
    d.text((28, 56), "FREQUENCY", fill=(136, 178, 214), font=_font(14, bold=True))
    d.text((28, 78), "2.450 000 000", fill=(74, 226, 255), font=_font(54, bold=True, mono=True))
    d.text((494, 102), "GHz", fill=(136, 212, 238), font=_font(28, bold=True))
    d.line([(574, 60), (574, 174)], fill=(42, 58, 78), width=2)
    d.text((590, 56), "RF LEVEL", fill=(218, 190, 118), font=_font(14, bold=True))
    d.text((588, 86), "-10.00", fill=(252, 212, 68), font=_font(44, bold=True, mono=True))
    d.text((692, 144), "dBm", fill=(238, 202, 88), font=_font(22, bold=True))
    # Bottom-left: baseband modulation block & specs.
    d.rounded_rectangle([14, 198, 488, 376], radius=8, fill=(13, 20, 32), outline=(52, 70, 92), width=2)
    d.text((28, 210), "BASEBAND: 5G NR FR1  ·  DL-TM3.1a", fill=(218, 232, 248), font=_font(17, bold=True))
    d.text(
        (28, 246), "MODULATION: 256-QAM   ·   BW: 100 MHz", fill=(94, 234, 156), font=_font(16, bold=True, mono=True)
    )
    d.text(
        (28, 278),
        "SAMPLE RATE: 122.88 MHz   ·   EVM: 0.42%",
        fill=(182, 206, 228),
        font=_font(15, bold=True, mono=True),
    )
    d.text(
        (28, 310),
        "AWGN: OFF   ·   ALC: AUTO   ·   REF: 10 MHz INT",
        fill=(154, 178, 202),
        font=_font(14, bold=True, mono=True),
    )
    d.text(
        (28, 342),
        "CREST FACTOR: 10.4 dB   ·   IQ SRC: ARB",
        fill=(154, 178, 202),
        font=_font(14, bold=True, mono=True),
    )
    # Bottom-right: crisp QAM constellation plot.
    cx0, cy0, cx1, cy1 = 502, 198, 786, 376
    d.rounded_rectangle([cx0, cy0, cx1, cy1], radius=8, fill=(10, 16, 26), outline=(52, 70, 92), width=2)
    d.text((cx0 + 12, cy0 + 8), "I/Q CONSTELLATION", fill=(144, 186, 218), font=_font(13, bold=True))
    mx, my = (cx0 + cx1) // 2, (cy0 + cy1) // 2 + 10
    d.line([(cx0 + 28, my), (cx1 - 28, my)], fill=(38, 56, 76), width=1)
    d.line([(mx, cy0 + 30), (mx, cy1 - 14)], fill=(38, 56, 76), width=1)
    for row in range(-3, 4, 2):
        for col in range(-3, 4, 2):
            px = mx + col * 24
            py = my + row * 17
            d.ellipse([px - 4, py - 4, px + 4, py + 4], fill=(74, 228, 255))
    d.rectangle([0, 388, w - 1, h - 1], fill=(18, 30, 48))
    d.text(
        (16, 396),
        "PHASE NOISE -146 dBc/Hz   ·   50 Ω N-TYPE   ·   LAN / USB / GPIB",
        fill=(182, 204, 226),
        font=_font(13, bold=True, mono=True),
    )
    return _to_png(img)


@_decal
def tex_ultrasonic_panel() -> bytes:
    """Digital dual-frequency benchtop ultrasonic PCB cleaner front fascia."""
    w, h = 640, 180
    img = _canvas("RGB", (w, h), (22, 28, 36))
    d = _draw(img)
    d.rounded_rectangle([6, 6, w - 7, h - 7], radius=10, fill=(24, 30, 38), outline=(72, 86, 102), width=3)
    d.text(
        (22, 16), "ULTRASONIC PCB CLEANER  ·  37 / 80 kHz DUAL FREQ", fill=(214, 228, 240), font=_font(17, bold=True)
    )
    # Dual digital temperature & timer windows.
    d.rounded_rectangle([22, 50, 218, 134], radius=6, fill=(10, 14, 20), outline=(64, 82, 98), width=2)
    d.text((34, 56), "BATH TEMP", fill=(238, 142, 118), font=_font(12, bold=True))
    d.text((34, 76), "55.0 °C", fill=(255, 112, 74), font=_font(38, bold=True, mono=True))
    d.rounded_rectangle([234, 50, 434, 134], radius=6, fill=(10, 14, 20), outline=(64, 82, 98), width=2)
    d.text((246, 56), "TIMER · 37 kHz", fill=(124, 202, 232), font=_font(12, bold=True))
    d.text((246, 76), "08:30", fill=(74, 226, 255), font=_font(40, bold=True, mono=True))
    # Illuminated mode pills.
    modes = (("SWEEP", (26, 142, 84)), ("DEGAS", (28, 112, 178)), ("PULSE", (52, 64, 80)), ("HEAT", (196, 92, 26)))
    for i, (lbl, fill) in enumerate(modes):
        bx = 450 + (i % 2) * 86
        by = 52 + (i // 2) * 44
        d.rounded_rectangle([bx, by, bx + 78, by + 34], radius=5, fill=fill, outline=(120, 142, 162), width=1)
        _draw_centered_text(d, bx + 39, by + 9, lbl, fill=(246, 250, 254), font=_font(14, bold=True))
    d.text(
        (24, 148),
        "STAINLESS 304 CAVITATION TANK   ·   ESD SAFE   ·   AUTO DEGAS",
        fill=(146, 172, 194),
        font=_font(13, bold=True),
    )
    return _to_png(img)


@_decal
def tex_reflow_oven_screen() -> bytes:
    """Benchtop SMD reflow oven live SAC305 lead-free thermal profile touchscreen."""
    w, h = 440, 360
    img = _canvas("RGB", (w, h), (12, 16, 24))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, 36], fill=(22, 32, 48))
    d.text((14, 8), "SMD REFLOW  ·  SAC305 LEAD-FREE", fill=(220, 232, 246), font=_font(16, bold=True))
    # Live chamber temperature readout + phase pill.
    d.text((18, 48), "244.8 °C", fill=(255, 118, 62), font=_font(46, bold=True, mono=True))
    d.rounded_rectangle([282, 54, 422, 92], radius=5, fill=(196, 62, 24))
    _draw_centered_text(d, 352, 63, "REFLOW", fill=(254, 248, 244), font=_font(18, bold=True))
    d.text(
        (18, 108),
        "SET: 245°C   ·   ELAPSED: 03:42   ·   FAN 80%",
        fill=(172, 198, 222),
        font=_font(14, bold=True, mono=True),
    )
    # Plotted SAC305 reflow temperature curve.
    gx0, gy0, gx1, gy1 = 16, 138, 424, 314
    d.rounded_rectangle([gx0, gy0, gx1, gy1], radius=6, fill=(14, 20, 30), outline=(56, 74, 96), width=2)
    for i in range(1, 5):
        gy = gy0 + i * (gy1 - gy0) // 5
        d.line([(gx0 + 6, gy), (gx1 - 6, gy)], fill=(32, 46, 64), width=1)
    # Profile curve coordinates: Preheat -> Soak -> Reflow Peak -> Cool.
    curve = (
        (gx0 + 14, gy1 - 18),
        (gx0 + 96, gy1 - 84),
        (gx0 + 206, gy1 - 100),
        (gx0 + 278, gy0 + 26),
        (gx0 + 314, gy0 + 32),
        (gx1 - 18, gy1 - 36),
    )
    d.line(curve, fill=(255, 134, 58), width=4)
    # Glowing live progress marker near peak.
    px, py = gx0 + 276, gy0 + 27
    d.ellipse([px - 8, py - 8, px + 8, py + 8], fill=(255, 224, 88), outline=(255, 96, 48), width=2)
    d.text((gx0 + 22, gy1 - 24), "PREHEAT", fill=(138, 168, 196), font=_font(11, bold=True))
    d.text((gx0 + 132, gy1 - 24), "SOAK", fill=(138, 168, 196), font=_font(11, bold=True))
    d.text((gx0 + 252, gy1 - 24), "PEAK 245°C", fill=(252, 194, 72), font=_font(11, bold=True))
    d.rectangle([0, 326, w - 1, h - 1], fill=(22, 32, 48))
    d.text((14, 335), "QUARTZ IR + CONVECTION   ·   N2 READY", fill=(176, 202, 226), font=_font(13, bold=True))
    return _to_png(img)


@_decal
def tex_decade_box_front() -> bytes:
    """Precision programmable resistance decade & RTD sensor simulator front panel."""
    w, h = 780, 220
    img = _canvas("RGB", (w, h), (28, 32, 40))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(76, 86, 100), width=3)
    d.rectangle([4, 4, w - 5, 38], fill=(18, 24, 34))
    d.text(
        (18, 10),
        "PRECISION RESISTANCE DECADE  ·  ±0.01%  ·  0.1 Ω – 11.1111 MΩ",
        fill=(222, 234, 246),
        font=_font(16, bold=True),
    )
    # Left OLED verification screen.
    d.rounded_rectangle([18, 48, 336, 152], radius=6, fill=(10, 16, 26), outline=(66, 86, 108), width=2)
    d.text((30, 56), "R SET (4-WIRE KELVIN)", fill=(136, 184, 218), font=_font(13, bold=True))
    d.text((30, 76), "10.0000 kΩ", fill=(86, 234, 158), font=_font(36, bold=True, mono=True))
    d.text(
        (30, 122), "PT100 SIM: +25.00 °C   ·   0.5 W MAX", fill=(246, 204, 72), font=_font(14, bold=True, mono=True)
    )
    # Right decade multiplier headers above the 7 thumbwheel drums.
    decades = ("×1M", "×100k", "×10k", "×1k", "×100", "×10", "×1 Ω")
    for i, lbl in enumerate(decades):
        dx = 374 + i * 58
        _draw_centered_text(d, dx, 54, lbl, fill=(212, 224, 238), font=_font(14, bold=True))
    # Bottom terminal legends.
    d.text((48, 178), "HI        LO       SENSE     GUARD", fill=(224, 214, 198), font=_font(15, bold=True))
    d.text((456, 178), "CALIBRATED ISO/IEC 17025  ·  ZERO 12 mΩ", fill=(148, 186, 210), font=_font(13, bold=True))
    return _to_png(img)


@_decal
def tex_3d_printer_screen() -> bytes:
    """Enclosed engineering CoreXY 3D printer top color touchscreen UI."""
    w, h = 540, 300
    img = _canvas("RGB", (w, h), (14, 18, 26))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, 38], fill=(22, 32, 48))
    d.text((16, 9), "CORE-XY PRO LAB PRINTER  ·  PA12-CF", fill=(224, 236, 248), font=_font(16, bold=True))
    d.rounded_rectangle([430, 7, 526, 31], radius=4, fill=(24, 148, 84))
    _draw_centered_text(d, 478, 11, "PRINTING", fill=(246, 254, 248), font=_font(13, bold=True))
    # Left circular progress ring.
    cx, cy, r = 112, 166, 72
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(40, 56, 76), width=12)
    d.arc([cx - r, cy - r, cx + r, cy + r], -90, 155, fill=(46, 224, 156), width=12)
    _draw_centered_text(d, cx, cy - 22, "68%", fill=(242, 248, 254), font=_font(34, bold=True, mono=True))
    _draw_centered_text(d, cx, cy + 20, "01h 42m", fill=(144, 186, 216), font=_font(15, bold=True, mono=True))
    # Right live thermal & job telemetry tiles.
    tiles = (
        ("NOZZLE", "260 / 260 °C", (255, 128, 68)),
        ("HEATBED", "100 / 100 °C", (252, 206, 68)),
        ("CHAMBER", "52 °C · HEPA ON", (74, 226, 255)),
        ("JOB FILE", "ecu_bracket_v4.3mf", (174, 236, 194)),
    )
    for i, (lbl, val, col) in enumerate(tiles):
        ty = 52 + i * 56
        d.rounded_rectangle([216, ty, 524, ty + 48], radius=6, fill=(18, 26, 38), outline=(52, 68, 88), width=2)
        d.text((228, ty + 6), lbl, fill=(142, 168, 194), font=_font(12, bold=True))
        d.text((228, ty + 23), val, fill=col, font=_font(17, bold=True, mono=True))
    d.rectangle([0, 276, w - 1, h - 1], fill=(22, 32, 48))
    d.text(
        (16, 281),
        "LAYER 142 / 210   ·   AUTO BED LEVEL OK   ·   LAN",
        fill=(168, 196, 220),
        font=_font(12, bold=True, mono=True),
    )
    return _to_png(img)


# --- Batch 2: Analytical, RF/GNSS, EV HV, vibration, PXIe HIL & prototyping lab equipment ------------------


@_decal
def tex_analytical_balance_screen() -> bytes:
    """Mettler Toledo XPR / Sartorius Cubis II style analytical lab balance touchscreen."""
    w, h = 540, 300
    img = _canvas("RGB", (w, h), (14, 20, 30))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, 38], fill=(22, 36, 56))
    d.text((16, 9), "ANALYTICAL BALANCE  ·  0.1 mg · 220 g", fill=(220, 236, 250), font=_font(16, bold=True))
    d.rounded_rectangle([420, 7, 526, 31], radius=4, fill=(24, 146, 84))
    _draw_centered_text(d, 473, 11, "LEVEL OK", fill=(246, 254, 248), font=_font(13, bold=True))
    # Main high-precision gravimetric readout.
    d.rounded_rectangle([16, 50, 524, 196], radius=8, fill=(10, 15, 24), outline=(56, 78, 102), width=2)
    d.text((30, 60), "NET WEIGHT   ·   STABLE", fill=(102, 232, 158), font=_font(15, bold=True))
    d.text((30, 92), "12.4825", fill=(244, 250, 255), font=_font(68, bold=True, mono=True))
    d.text((442, 124), "g", fill=(74, 226, 255), font=_font(38, bold=True))
    # Action bar buttons.
    btns = (("ZERO", (34, 52, 74)), ("TARE", (26, 116, 184)), ("CAL INT", (34, 52, 74)), ("PRINT", (26, 134, 80)))
    for i, (lbl, fill) in enumerate(btns):
        bx = 16 + i * 129
        d.rounded_rectangle([bx, 210, bx + 118, 256], radius=6, fill=fill, outline=(88, 114, 142), width=2)
        _draw_centered_text(d, bx + 59, 224, lbl, fill=(244, 250, 254), font=_font(16, bold=True))
    d.rectangle([0, 270, w - 1, h - 1], fill=(22, 36, 56))
    d.text(
        (16, 277),
        "AUTO INTERNAL CAL OK   ·   22.4 °C   ·   RS232/USB",
        fill=(172, 200, 226),
        font=_font(12, bold=True),
    )
    return _to_png(img)


@_decal
def tex_rf_amp_screen() -> bytes:
    """Broadband 3U RF power amplifier TFT displaying FWD/REV power, VSWR and gain telemetry."""
    w, h = 760, 320
    img = _canvas("RGB", (w, h), (12, 16, 24))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, 38], fill=(22, 32, 48))
    d.text(
        (16, 9),
        "BROADBAND RF POWER AMPLIFIER  ·  10 kHz – 1 GHz · 250 W",
        fill=(220, 234, 248),
        font=_font(15, bold=True),
    )
    d.rounded_rectangle([640, 6, 746, 32], radius=4, fill=(198, 42, 38))
    _draw_centered_text(d, 693, 11, "RF ON", fill=(254, 248, 248), font=_font(15, bold=True))
    # Forward / Reflected power tiles.
    d.rounded_rectangle([16, 50, 372, 178], radius=8, fill=(14, 22, 34), outline=(56, 76, 98), width=2)
    d.text((30, 58), "FORWARD POWER", fill=(138, 184, 220), font=_font(14, bold=True))
    d.text((30, 82), "185.4 W", fill=(252, 212, 68), font=_font(48, bold=True, mono=True))
    d.text((30, 146), "+52.68 dBm   ·   CLASS A LINEAR", fill=(166, 206, 232), font=_font(14, bold=True, mono=True))
    d.rounded_rectangle([388, 50, 744, 178], radius=8, fill=(14, 22, 34), outline=(56, 76, 98), width=2)
    d.text((402, 58), "REFLECTED / VSWR", fill=(138, 184, 220), font=_font(14, bold=True))
    d.text((402, 82), "2.1 W", fill=(74, 226, 255), font=_font(44, bold=True, mono=True))
    d.text((572, 92), "1.24:1", fill=(96, 238, 154), font=_font(36, bold=True, mono=True))
    d.text((402, 146), "GAIN: 53.0 dB   ·   TEMP: 42.6 °C", fill=(166, 206, 232), font=_font(14, bold=True, mono=True))
    # Horizontal forward power bargraph.
    d.rounded_rectangle([16, 192, 744, 266], radius=6, fill=(14, 20, 30), outline=(52, 68, 88), width=2)
    d.text((28, 200), "OUTPUT POWER METER (0 – 250 W)", fill=(166, 192, 216), font=_font(13, bold=True))
    for i in range(28):
        bx = 28 + i * 25
        col = (46, 218, 138) if i < 16 else ((252, 192, 56) if i < 21 else (42, 54, 68))
        d.rectangle([bx, 224, bx + 18, 252], fill=col)
    d.rectangle([0, 280, w - 1, h - 1], fill=(22, 32, 48))
    d.text(
        (16, 290),
        "INTERLOCK CLOSED   ·   ALC OFF   ·   N-TYPE 50 Ω   ·   GPIB / LAN",
        fill=(182, 206, 228),
        font=_font(13, bold=True, mono=True),
    )
    return _to_png(img)


@_decal
def tex_gnss_simulator_screen() -> bytes:
    """Spirent GSS7000 style Multi-Constellation GNSS RF simulator TFT with live polar skyplot."""
    w, h = 800, 380
    img = _canvas("RGB", (w, h), (10, 15, 24))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, 36], fill=(18, 32, 50))
    d.text(
        (16, 8),
        "MULTI-CONSTELLATION GNSS RF SIMULATOR  ·  L1 / L2 / L5",
        fill=(220, 236, 250),
        font=_font(15, bold=True),
    )
    d.rounded_rectangle([656, 6, 786, 30], radius=4, fill=(24, 146, 84))
    _draw_centered_text(d, 721, 9, "SIM RUNNING", fill=(246, 254, 248), font=_font(13, bold=True))
    # Left pane: polar azimuth-elevation satellite skyplot.
    cx, cy, r = 178, 196, 132
    d.rounded_rectangle([14, 46, 344, 340], radius=8, fill=(12, 18, 28), outline=(52, 70, 92), width=2)
    for frac in (0.33, 0.66, 1.0):
        rr = int(r * frac)
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=(42, 62, 84), width=1)
    d.line([(cx - r, cy), (cx + r, cy)], fill=(38, 56, 76), width=1)
    d.line([(cx, cy - r), (cx, cy + r)], fill=(38, 56, 76), width=1)
    d.text((cx - 5, cy - r - 16), "N", fill=(168, 198, 224), font=_font(13, bold=True))
    sats = (
        (-0.55, -0.42, "G07", (74, 226, 255)),
        (0.32, -0.68, "G14", (74, 226, 255)),
        (-0.18, 0.25, "G21", (74, 226, 255)),
        (0.64, 0.18, "E04", (252, 206, 62)),
        (-0.68, 0.34, "E19", (252, 206, 62)),
        (0.14, -0.22, "E27", (252, 206, 62)),
        (0.45, 0.56, "R08", (92, 236, 150)),
        (-0.32, -0.74, "R15", (92, 236, 150)),
        (-0.24, 0.66, "C12", (248, 120, 108)),
    )
    for sx, sy, tag, col in sats:
        px, py = cx + int(sx * r), cy + int(sy * r)
        d.ellipse([px - 10, py - 10, px + 10, py + 10], fill=col)
        _draw_centered_text(d, px, py - 6, tag[0], fill=(12, 16, 24), font=_font(11, bold=True))
    # Right pane: trajectory, constellation & signal power readout.
    d.rounded_rectangle([358, 46, 786, 340], radius=8, fill=(12, 18, 28), outline=(52, 70, 92), width=2)
    d.text((374, 58), "SCENARIO: ADAS HIGHWAY URBAN CANYON", fill=(218, 234, 248), font=_font(16, bold=True))
    d.text((374, 92), "LAT:  37.386142° N", fill=(74, 226, 255), font=_font(22, bold=True, mono=True))
    d.text((374, 122), "LON: 122.083851° W", fill=(74, 226, 255), font=_font(22, bold=True, mono=True))
    d.text((374, 152), "ALT: 48.2 m   ·   VEL: 27.8 m/s", fill=(252, 212, 68), font=_font(18, bold=True, mono=True))
    d.line([(372, 186), (772, 186)], fill=(40, 56, 76), width=2)
    d.text(
        (374, 198), "GPS 6  ·  GAL 5  ·  GLO 4  ·  BDS 3", fill=(104, 238, 160), font=_font(17, bold=True, mono=True)
    )
    d.text(
        (374, 232), "RF LEVEL: -130.0 dBm  ·  HDOP: 0.72", fill=(184, 208, 228), font=_font(16, bold=True, mono=True)
    )
    d.text((374, 264), "1 PPS SYNC LOCKED  ·  10 MHz OCXO", fill=(184, 208, 228), font=_font(15, bold=True, mono=True))
    d.text(
        (374, 298), "SPOOFING / MULTIPATH: OFF  ·  RTK ON", fill=(154, 184, 210), font=_font(14, bold=True, mono=True)
    )
    d.rectangle([0, 350, w - 1, h - 1], fill=(18, 32, 50))
    d.text(
        (16, 358),
        "UTC 2026-12-08 18:24:10.00   ·   GPS WEEK 2448   ·   PTP/LAN",
        fill=(182, 206, 228),
        font=_font(13, bold=True, mono=True),
    )
    return _to_png(img)


@_decal
def tex_can_logger_top() -> bytes:
    """Rugged automotive multi-bus data logger (Vector GL / Intrepid neoVI ION style) top faceplate."""
    w, h = 680, 440
    img = _canvas("RGB", (w, h), (26, 30, 38))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(76, 88, 104), width=3)
    d.rectangle([4, 4, w - 5, 62], fill=(18, 24, 34))
    d.rectangle([4, 62, w - 5, 70], fill=(26, 134, 204))
    d.text((24, 16), "MULTI-BUS AUTOMOTIVE DATA LOGGER", fill=(238, 244, 250), font=_font(24, bold=True))
    d.text(
        (24, 92),
        "4× CAN FD  ·  2× LIN  ·  100BASE-T1  ·  GNSS / 4G LTE",
        fill=(146, 198, 234),
        font=_font(19, bold=True),
    )
    d.text(
        (24, 128),
        "NVMe / CFast 256 GB  ·  9–36 V ISO 7637  ·  WAKE-ON-CAN",
        fill=(182, 196, 212),
        font=_font(16, bold=True),
    )
    # Status LED ring strip across middle.
    leds = (
        ("PWR", (46, 222, 128)),
        ("REC", (246, 68, 68)),
        ("CAN1", (46, 222, 128)),
        ("CAN2", (46, 222, 128)),
        ("ETH", (64, 214, 252)),
        ("GNSS", (246, 192, 46)),
        ("LTE", (64, 214, 252)),
    )
    for i, (lbl, col) in enumerate(leds):
        _draw_led_ring(d, 74 + i * 88, 224, col, lbl, radius=11, label_y_offset=18, font_size=15)
    d.line([(24, 294), (w - 24, 294)], fill=(58, 70, 86), width=2)
    # Port legend strip aligned with front connectors.
    d.text((48, 322), "CAN 1/2", fill=(224, 232, 242), font=_font(18, bold=True))
    d.text((196, 322), "CAN 3/4", fill=(224, 232, 242), font=_font(18, bold=True))
    d.text((346, 322), "ETH T1", fill=(116, 216, 248), font=_font(18, bold=True))
    d.text((476, 322), "GNSS / LTE", fill=(246, 206, 82), font=_font(18, bold=True))
    d.text(
        (24, 386),
        "IP65 ANODIZED CHASSIS   ·   PTP v2 HARDWARE TIMESTAMP   ·   -40..+85 °C",
        fill=(142, 162, 184),
        font=_font(14, bold=True),
    )
    return _to_png(img)


@_decal
def tex_hv_dc_supply_screen() -> bytes:
    """EA-PSB 10000 / Keysight RP7900 style 3U bidirectional 800V/30kW EV HV DC power supply TFT."""
    w, h = 800, 340
    img = _canvas("RGB", (w, h), (10, 14, 22))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, 38], fill=(24, 30, 42))
    d.rectangle([0, 38, w - 1, 44], fill=(238, 128, 24))
    d.text(
        (16, 9), "BIDIRECTIONAL HV DC SUPPLY  ·  1000 V / 30 kW REGEN", fill=(234, 240, 248), font=_font(16, bold=True)
    )
    d.rounded_rectangle([650, 6, 786, 32], radius=4, fill=(214, 86, 18))
    _draw_centered_text(d, 718, 11, "HV OUT ON", fill=(254, 250, 246), font=_font(14, bold=True))
    # Big 3-parameter EV traction bus readout.
    d.rounded_rectangle([16, 56, 494, 286], radius=8, fill=(12, 18, 28), outline=(56, 74, 96), width=2)
    d.text((30, 66), "CV  ·  DC BUS VOLTAGE", fill=(252, 208, 72), font=_font(15, bold=True))
    d.text((30, 88), "800.00 V", fill=(255, 220, 74), font=_font(56, bold=True, mono=True))
    d.line([(28, 162), (480, 162)], fill=(38, 52, 70), width=2)
    d.text((30, 174), "+18.45 A", fill=(74, 228, 255), font=_font(44, bold=True, mono=True))
    d.text((274, 182), "14.76 kW", fill=(94, 238, 152), font=_font(36, bold=True, mono=True))
    d.text(
        (30, 244),
        "SET: 800.0 V  /  ±40.0 A  /  30.0 kW   ·   SOURCE MODE",
        fill=(168, 198, 224),
        font=_font(14, bold=True, mono=True),
    )
    # Right status panel.
    d.rounded_rectangle([510, 56, 784, 286], radius=8, fill=(16, 24, 36), outline=(56, 74, 96), width=2)
    d.text((526, 68), "PROTECTION & REGEN", fill=(238, 152, 54), font=_font(15, bold=True))
    info = (
        ("OVP LIMIT", "850.0 V", (246, 206, 74)),
        ("GRID REGEN", "96.2% EFF", (94, 238, 152)),
        ("HV INTERLOCK", "CLOSED OK", (94, 238, 152)),
        ("CAN / SCPI", "ACTIVE", (74, 226, 255)),
    )
    for i, (lbl, val, col) in enumerate(info):
        iy = 102 + i * 44
        d.text((526, iy), lbl, fill=(144, 168, 192), font=_font(13, bold=True))
        d.text((646, iy - 2), val, fill=col, font=_font(16, bold=True, mono=True))
    d.rectangle([0, 300, w - 1, h - 1], fill=(24, 30, 42))
    d.text(
        (16, 310),
        "DANGER 1000V DC REAR BUSBAR   ·   REMOTE SENSE   ·   3P 400V AC",
        fill=(238, 186, 84),
        font=_font(13, bold=True, mono=True),
    )
    return _to_png(img)


@_decal
def tex_vibration_shaker_panel() -> bytes:
    """Electrodynamic vibration shaker drive telemetry readout on trunnion base."""
    w, h = 480, 200
    img = _canvas("RGB", (w, h), (20, 26, 36))
    d = _draw(img)
    d.rounded_rectangle([5, 5, w - 6, h - 6], radius=8, fill=(22, 28, 38), outline=(72, 88, 108), width=3)
    d.text((18, 14), "ELECTRODYNAMIC SHAKER  ·  200 N", fill=(218, 232, 246), font=_font(18, bold=True))
    d.rounded_rectangle([18, 46, 462, 146], radius=6, fill=(10, 16, 24), outline=(58, 78, 100), width=2)
    d.text((30, 54), "SINE SWEEP   120.0 Hz", fill=(74, 226, 255), font=_font(24, bold=True, mono=True))
    d.text((30, 92), "10.0 g pk   ·   0.34 mm", fill=(252, 208, 68), font=_font(26, bold=True, mono=True))
    d.text(
        (22, 162),
        "ARMATURE TEMP 41 °C   ·   OVER-TRAVEL OK   ·   AIR COOLED",
        fill=(142, 186, 212),
        font=_font(13, bold=True),
    )
    return _to_png(img)


@_decal
def tex_pxie_chassis_header() -> bytes:
    """4U 8-slot PXIe modular HIL test chassis top silkscreen & slot numbering banner."""
    w, h = 960, 100
    img = _canvas("RGB", (w, h), (24, 30, 38))
    d = _draw(img)
    d.rectangle([2, 2, w - 3, h - 3], outline=(74, 86, 102), width=2)
    d.rectangle([2, 2, w - 3, 44], fill=(18, 24, 34))
    d.text(
        (18, 12),
        "HIL-8S  ·  8-SLOT HYBRID HIL CHASSIS  ·  24 GB/s  ·  100 MHz OCXO",
        fill=(224, 236, 248),
        font=_font(17, bold=True),
    )
    d.rounded_rectangle([832, 8, 944, 36], radius=4, fill=(24, 142, 82))
    _draw_centered_text(d, 888, 13, "PSU / FAN OK", fill=(246, 254, 248), font=_font(13, bold=True))
    slots = ("1: CTRL", "2: DIG", "3: SCOPE", "4: RF", "5: CAN", "6: DIO", "7: RELAY", "8: MUX")
    for i, lbl in enumerate(slots):
        sx = 62 + i * 118
        _draw_centered_text(
            d, sx, 58, lbl, fill=(142, 206, 242) if i == 0 else (206, 218, 232), font=_font(16, bold=True)
        )
    return _to_png(img)


@_decal
def tex_pcb_mill_screen() -> bytes:
    """LPKF ProtoMat S104 style benchtop CNC PCB prototyping mill status touchscreen."""
    w, h = 540, 280
    img = _canvas("RGB", (w, h), (12, 16, 24))
    d = _draw(img)
    d.rectangle([0, 0, w - 1, 38], fill=(22, 34, 52))
    d.text((16, 9), "CNC PCB PROTOTYPING MILL  ·  60,000 RPM", fill=(222, 236, 250), font=_font(15, bold=True))
    d.rounded_rectangle([424, 7, 526, 31], radius=4, fill=(24, 146, 84))
    _draw_centered_text(d, 475, 11, "MILLING", fill=(246, 254, 248), font=_font(13, bold=True))
    # Axis coordinate telemetry.
    axes = (
        ("X", "042.150 mm", (74, 226, 255)),
        ("Y", "028.400 mm", (94, 238, 154)),
        ("Z", "-0.045 mm", (252, 208, 68)),
    )
    for i, (ax, val, col) in enumerate(axes):
        ay = 52 + i * 48
        d.rounded_rectangle([16, ay, 294, ay + 40], radius=5, fill=(16, 24, 36), outline=(52, 70, 92), width=2)
        d.text((28, ay + 8), ax, fill=(154, 184, 212), font=_font(22, bold=True))
        d.text((70, ay + 8), val, fill=col, font=_font(24, bold=True, mono=True))
    # Right job & spindle tile.
    d.rounded_rectangle([310, 52, 524, 188], radius=6, fill=(16, 24, 36), outline=(52, 70, 92), width=2)
    d.text((324, 62), "TOOL #03 · 0.2mm", fill=(252, 198, 68), font=_font(15, bold=True))
    d.text((324, 92), "60,000 RPM", fill=(74, 226, 255), font=_font(24, bold=True, mono=True))
    d.text((324, 128), "PROGRESS: 74%", fill=(94, 238, 154), font=_font(18, bold=True, mono=True))
    d.text((324, 158), "VACUUM TABLE ON", fill=(182, 208, 228), font=_font(13, bold=True))
    # Progress bar.
    d.rounded_rectangle([16, 204, 524, 234], radius=5, fill=(22, 32, 46), outline=(58, 76, 98), width=2)
    d.rounded_rectangle([20, 208, 396, 230], radius=4, fill=(38, 198, 134))
    d.rectangle([0, 248, w - 1, h - 1], fill=(22, 34, 52))
    d.text(
        (16, 256),
        "JOB: sensor_v3_top.gbr   ·   INTERLOCK CLOSED   ·   AUTO TOOL",
        fill=(176, 204, 228),
        font=_font(12, bold=True, mono=True),
    )
    return _to_png(img)


@_decal
def tex_usb_pd_analyzer_top() -> bytes:
    """Teledyne LeCroy Voyager / Total Phase Beagle style USB-C PD 3.1 & USB4 protocol analyzer top faceplate."""
    w, h = 640, 420
    img = _canvas("RGB", (w, h), (22, 28, 36))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(68, 92, 114), width=3)
    d.rectangle([4, 4, w - 5, 58], fill=(16, 44, 66))
    d.rectangle([4, 58, w - 5, 65], fill=(42, 186, 224))
    d.text((22, 15), "USB4 / USB-C PD 3.1 PROTOCOL ANALYZER", fill=(238, 246, 254), font=_font(22, bold=True))
    # Embedded live VBUS / IBUS / Power OLED capture readout.
    d.rounded_rectangle([28, 84, w - 28, 234], radius=8, fill=(8, 14, 22), outline=(66, 96, 122), width=2)
    d.text(
        (44, 94),
        "VBUS / IBUS LIVE CAPTURE   ·   EPR 240W   ·   40 Gbps",
        fill=(124, 196, 232),
        font=_font(15, bold=True),
    )
    d.text((44, 124), "20.00 V   4.85 A   97.0 W", fill=(74, 232, 255), font=_font(34, bold=True, mono=True))
    d.text(
        (44, 182),
        "PDO #4 FIXED  ·  CC1 ACTIVE  ·  CRC OK  ·  TRIG ARMED",
        fill=(96, 236, 154),
        font=_font(16, bold=True, mono=True),
    )
    # Status LEDs & port direction graphic.
    leds = (
        ("HOST", (46, 222, 128)),
        ("DEV", (46, 222, 128)),
        ("PD", (252, 198, 54)),
        ("USB4", (64, 218, 252)),
        ("TRIG", (246, 76, 76)),
    )
    for i, (lbl, col) in enumerate(leds):
        _draw_led_ring(d, 84 + i * 116, 294, col, lbl, radius=10, label_y_offset=16, font_size=15)
    d.line([(28, 352), (w - 28, 352)], fill=(54, 72, 92), width=2)
    d.text(
        (44, 368), "USB-C HOST      USB-C DEVICE      TRIG IN / OUT", fill=(214, 228, 240), font=_font(18, bold=True)
    )
    return _to_png(img)


@_decal
def tex_label_printer_screen() -> bytes:
    """Brady BBP37 / Brother PT-P950NW style industrial lab cable & asset QR label printer LCD."""
    w, h = 460, 240
    img = _canvas("RGB", (w, h), (16, 24, 36))
    d = _draw(img)
    d.rounded_rectangle([4, 4, w - 5, h - 5], radius=8, fill=(14, 20, 30), outline=(68, 90, 114), width=3)
    d.rectangle([8, 8, w - 9, 44], fill=(24, 62, 112))
    d.text((20, 14), "LAB CABLE & QR LABEL PRINTER", fill=(238, 246, 254), font=_font(18, bold=True))
    # Simulated yellow heat-shrink wire marker preview.
    d.rounded_rectangle([24, 62, w - 24, 134], radius=6, fill=(236, 194, 24), outline=(188, 148, 12), width=2)
    _draw_centered_text(d, w // 2, 82, "ECU-CAN1-HI  ·  J104", fill=(18, 20, 24), font=_font(28, bold=True, mono=True))
    d.text((24, 152), "MEDIA: 12mm HEAT-SHRINK YELLOW", fill=(246, 212, 82), font=_font(16, bold=True))
    d.text((24, 182), "300 DPI THERMAL  ·  AUTO CUT  ·  LAN", fill=(116, 224, 248), font=_font(15, bold=True))
    d.text((24, 208), "STATUS: READY  ·  RIBBON 86%", fill=(98, 236, 156), font=_font(14, bold=True))
    return _to_png(img)


# --- Studio-grade front/rear silkscreen fascias, compliance nameplates & specialty surface decals ----------


@_decal
def tex_rear_compliance_plate(model_code: str, spec_line: str, rating: str, ports_line: str) -> bytes:
    """High-DPI rear industrial instrument compliance, calibration seal & port legend plate."""
    w, h = 640, 220
    img = _canvas("RGB", (w, h), (26, 30, 38))
    d = _draw(img)
    d.rounded_rectangle([4, 4, w - 5, h - 5], radius=8, fill=(22, 26, 34), outline=(74, 86, 102), width=3)
    d.rectangle([10, 10, w - 10, 48], fill=(32, 42, 56))
    d.text((22, 17), f"{model_code}  ·  {spec_line}", fill=(228, 238, 248), font=_font(17, bold=True))
    # Holographic-style green ISO/IEC 17025 calibration sticker badge.
    d.rounded_rectangle([488, 14, 622, 44], radius=4, fill=(22, 134, 78), outline=(112, 234, 168), width=2)
    _draw_centered_text(d, 555, 20, "CAL OK · 2026", fill=(246, 254, 248), font=_font(14, bold=True))
    # Electrical rating & safety notices.
    d.text((22, 62), f"LINE RATING: {rating}", fill=(238, 206, 86), font=_font(15, bold=True, mono=True))
    d.text((22, 88), f"REAR I/O: {ports_line}", fill=(142, 204, 238), font=_font(14, bold=True))
    d.text(
        (22, 114),
        "CAUTION: NO USER SERVICEABLE PARTS INSIDE  ·  CLASS I EARTH",
        fill=(182, 194, 208),
        font=_font(13, bold=True),
    )
    # Serial barcode.
    d.text(
        (22, 182),
        "S/N: LM-2026-048291   ·   ISO/IEC 17025 TRACEABLE",
        fill=(144, 164, 184),
        font=_font(12, bold=True, mono=True),
    )
    # Deterministic barcode block on lower right.
    d.rectangle([430, 144, 618, 198], fill=(240, 244, 248))
    bars = (3, 1, 2, 1, 4, 2, 1, 3, 1, 2, 3, 1, 1, 4, 2, 1, 3, 2, 1, 2, 4, 1, 2, 1, 3, 2, 2, 1, 3)
    bx = 440
    for idx, bw in enumerate(bars):
        if idx % 2 == 0:
            d.rectangle([bx, 150, bx + bw * 2, 190], fill=(16, 18, 24))
        bx += bw * 2 + 2
        if bx > 606:
            break
    return _to_png(img)


@_decal
def tex_lcr_front_fascia() -> bytes:
    """Full front bezel silkscreen framing the Keysight E4980A-style LCR meter operator deck."""
    w, h = 920, 350
    img = _canvas("RGB", (w, h), (22, 26, 33))
    d = _draw(img)
    d.rounded_rectangle([4, 4, w - 5, h - 5], radius=12, fill=(24, 28, 36), outline=(62, 72, 86), width=3)
    d.rectangle([16, 12, w - 16, 40], fill=(18, 22, 28))
    d.rectangle([16, 40, w - 16, 44], fill=(42, 144, 214))
    d.text(
        (26, 16),
        "LCR-2M   ·   PRECISION LCR METER   20 Hz – 2 MHz",
        fill=(224, 234, 246),
        font=_font(16, bold=True),
    )
    # Right keypad / encoder framed section borders.
    d.rounded_rectangle([624, 54, 900, 248], radius=8, outline=(66, 78, 94), width=2)
    d.text((640, 62), "ENTRY / FREQUENCY", fill=(168, 192, 218), font=_font(13, bold=True))
    d.text((806, 62), "ROTARY", fill=(168, 192, 218), font=_font(13, bold=True))
    d.rounded_rectangle([624, 258, 900, 334], radius=8, outline=(66, 78, 94), width=2)
    d.text((640, 266), "LOCAL / TRIGGER / USB HOST", fill=(154, 178, 202), font=_font(12, bold=True))
    d.text((28, 316), "POWER", fill=(166, 184, 204), font=_font(13, bold=True))
    return _to_png(img)


@_decal
def tex_power_analyzer_front_fascia() -> bytes:
    """Full Yokogawa WT1800E-style front bezel silkscreen framing TFT, Element 1..4 & analysis keys."""
    w, h = 960, 380
    img = _canvas("RGB", (w, h), (22, 26, 34))
    d = _draw(img)
    d.rounded_rectangle([4, 4, w - 5, h - 5], radius=12, fill=(24, 28, 36), outline=(64, 76, 92), width=3)
    d.rectangle([16, 12, w - 16, 42], fill=(18, 24, 34))
    d.rectangle([16, 42, w - 16, 46], fill=(38, 162, 218))
    d.text(
        (26, 17),
        "PA-4E   ·   PRECISION POWER ANALYZER   ·   4-ELEMENT  5 MS/s",
        fill=(226, 236, 248),
        font=_font(16, bold=True),
    )
    # Element 1..4 button legends along lower-left strip.
    for i in range(4):
        ex = 112 + i * 126
        _draw_centered_text(
            d, ex, 316, f"EL {i + 1}", fill=(166, 214, 244) if i < 3 else (246, 194, 72), font=_font(14, bold=True)
        )
    # Right analysis control bay frames.
    d.rounded_rectangle([656, 56, 942, 348], radius=8, outline=(68, 80, 96), width=2)
    d.text((670, 64), "CURSOR / RANGE", fill=(168, 192, 218), font=_font(13, bold=True))
    d.text((838, 64), "INTEG / HOLD", fill=(142, 224, 172), font=_font(12, bold=True))
    d.text((670, 214), "NUMERIC  ·  WAVE  ·  HARM  ·  STORE", fill=(156, 182, 208), font=_font(12, bold=True))
    d.text((776, 326), "USB LOG", fill=(162, 188, 212), font=_font(13, bold=True))
    d.text((24, 336), "PWR", fill=(162, 184, 206), font=_font(13, bold=True))
    return _to_png(img)


@_decal
def tex_power_analyzer_rear_plate() -> bytes:
    """Rear 4-element high-current input bulkhead silkscreen for precision power analyzer."""
    w, h = 920, 320
    img = _canvas("RGB", (w, h), (26, 30, 38))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(76, 86, 100), width=3)
    d.rectangle([4, 4, w - 5, 38], fill=(18, 24, 34))
    d.text(
        (18, 11),
        "4-ELEMENT PRECISION INPUT BAYS   ·   1000 Vrms CAT III   ·   30 A MAX",
        fill=(236, 208, 92),
        font=_font(16, bold=True),
    )
    for i in range(4):
        cx = 114 + i * 150
        d.rounded_rectangle([cx - 66, 46, cx + 66, 304], radius=6, outline=(88, 100, 116), width=2)
        _draw_centered_text(d, cx, 54, f"ELEMENT {i + 1}", fill=(224, 236, 248), font=_font(15, bold=True))
        _draw_centered_text(d, cx, 136, "U+        U-", fill=(242, 174, 162), font=_font(14, bold=True))
        _draw_centered_text(d, cx, 266, "I+   30A   I-", fill=(142, 214, 246), font=_font(14, bold=True))
    d.text((714, 54), "FAN / LAN / AC", fill=(182, 202, 222), font=_font(14, bold=True))
    d.text((714, 276), "100-240V~ 50/60Hz", fill=(228, 198, 86), font=_font(13, bold=True))
    return _to_png(img)


@_decal
def tex_daq_front_fascia() -> bytes:
    """Half-rack 2U Keysight DAQ970A-style front bezel silkscreen."""
    w, h = 760, 290
    img = _canvas("RGB", (w, h), (22, 26, 34))
    d = _draw(img)
    d.rounded_rectangle([4, 4, w - 5, h - 5], radius=10, fill=(24, 28, 36), outline=(66, 78, 94), width=3)
    d.rectangle([14, 10, w - 14, 38], fill=(18, 24, 34))
    d.rectangle([14, 38, w - 14, 42], fill=(42, 178, 224))
    d.text((24, 14), "DAQ-3S   ·   DATA ACQUISITION / SWITCH UNIT", fill=(224, 236, 248), font=_font(16, bold=True))
    d.rounded_rectangle([556, 52, 742, 272], radius=8, outline=(66, 78, 94), width=2)
    _draw_centered_text(d, 649, 60, "CHANNEL / NAV", fill=(166, 194, 220), font=_font(13, bold=True))
    _draw_centered_text(d, 604, 192, "SCAN", fill=(94, 234, 152), font=_font(13, bold=True))
    _draw_centered_text(d, 694, 192, "MON", fill=(74, 224, 255), font=_font(13, bold=True))
    _draw_centered_text(d, 649, 252, "USB LOG", fill=(176, 198, 218), font=_font(12, bold=True))
    d.text((22, 256), "PWR", fill=(164, 184, 206), font=_font(12, bold=True))
    return _to_png(img)


@_decal
def tex_daq_rear_slots() -> bytes:
    """Rear 3-slot multiplexer / matrix bulkhead silkscreen for DAQ mainframe."""
    w, h = 720, 280
    img = _canvas("RGB", (w, h), (26, 30, 38))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(76, 86, 100), width=3)
    d.text((20, 12), "DAQ MODULAR SWITCH BAYS  ·  CAT II 300V MAX", fill=(224, 236, 248), font=_font(15, bold=True))
    for idx, lbl in enumerate(("SLOT 300 · 4×8 MATRIX (DB37)", "SLOT 200 · 20-CH MUX", "SLOT 100 · 20-CH MUX")):
        ry = 44 + idx * 74
        d.text((22, ry), lbl, fill=(144, 210, 242), font=_font(13, bold=True))
    d.text((544, 14), "LAN / AC", fill=(238, 206, 86), font=_font(14, bold=True))
    d.text((544, 246), "100-240V~", fill=(186, 204, 222), font=_font(13, bold=True))
    return _to_png(img)


@_decal
def tex_rf_siggen_front_fascia() -> bytes:
    """Full Rohde & Schwarz SMBV100B-style front bezel silkscreen framing touchscreen & RF ports."""
    w, h = 920, 380
    img = _canvas("RGB", (w, h), (22, 26, 34))
    d = _draw(img)
    d.rounded_rectangle([4, 4, w - 5, h - 5], radius=12, fill=(24, 28, 36), outline=(66, 78, 94), width=3)
    d.rectangle([16, 12, w - 16, 42], fill=(18, 24, 34))
    d.rectangle([16, 42, w - 16, 46], fill=(38, 178, 232))
    d.text(
        (26, 17),
        "VSG-6G   ·   RF VECTOR SIGNAL GENERATOR   8 kHz – 6 GHz",
        fill=(224, 236, 248),
        font=_font(16, bold=True),
    )
    # Lower-left I/Q baseband silkscreen legends.
    d.text((88, 348), "I OUT          Q OUT       USB", fill=(164, 210, 238), font=_font(14, bold=True))
    # Right precision RF control deck frame.
    d.rounded_rectangle([618, 56, 902, 362], radius=8, outline=(66, 78, 94), width=2)
    d.text((634, 64), "FREQ / LEVEL", fill=(166, 196, 224), font=_font(13, bold=True))
    d.text((772, 64), "KEYPAD", fill=(166, 196, 224), font=_font(13, bold=True))
    d.text((634, 272), "RF ON   MOD ON", fill=(116, 234, 174), font=_font(13, bold=True))
    d.text((786, 262), "RF OUT 50Ω", fill=(246, 206, 72), font=_font(13, bold=True))
    d.text((786, 342), "+25 dBm MAX", fill=(238, 134, 118), font=_font(11, bold=True))
    return _to_png(img)


@_decal
def tex_rf_amp_front_fascia() -> bytes:
    """Full 3U broadband RF power amplifier front bezel silkscreen."""
    w, h = 960, 290
    img = _canvas("RGB", (w, h), (22, 26, 34))
    d = _draw(img)
    d.rounded_rectangle([4, 4, w - 5, h - 5], radius=10, fill=(24, 28, 36), outline=(66, 78, 94), width=3)
    d.rectangle([12, 10, w - 12, 38], fill=(18, 22, 30))
    d.rectangle([12, 38, w - 12, 42], fill=(214, 52, 46))
    d.text(
        (22, 14),
        "RFA-250   ·   BROADBAND RF POWER AMPLIFIER   ·   CLASS A",
        fill=(232, 238, 246),
        font=_font(16, bold=True),
    )
    # Right RF stage bulkhead markings.
    d.rounded_rectangle([684, 48, 946, 276], radius=8, outline=(72, 84, 100), width=2)
    _draw_centered_text(d, 748, 56, "RF IN (0dBm)", fill=(154, 212, 244), font=_font(13, bold=True))
    _draw_centered_text(d, 876, 56, "RF OUT 250W", fill=(248, 168, 72), font=_font(13, bold=True))
    _draw_centered_text(d, 748, 248, "GAIN", fill=(182, 202, 222), font=_font(13, bold=True))
    _draw_centered_text(d, 864, 248, "RF ON / STBY", fill=(246, 124, 114), font=_font(13, bold=True))
    return _to_png(img)


@_decal
def tex_gnss_front_fascia() -> bytes:
    """Full 3U Spirent GSS7000-style GNSS RF simulator front bezel silkscreen."""
    w, h = 960, 290
    img = _canvas("RGB", (w, h), (22, 26, 34))
    d = _draw(img)
    d.rounded_rectangle([4, 4, w - 5, h - 5], radius=10, fill=(24, 28, 36), outline=(66, 78, 94), width=3)
    d.rectangle([12, 10, w - 12, 38], fill=(18, 24, 34))
    d.rectangle([12, 38, w - 12, 42], fill=(42, 194, 152))
    d.text(
        (22, 14),
        "GNSS-SIM   ·   MULTI-CONSTELLATION GNSS RF SIMULATOR",
        fill=(226, 238, 248),
        font=_font(16, bold=True),
    )
    d.rounded_rectangle([656, 48, 944, 276], radius=8, outline=(68, 82, 98), width=2)
    _draw_centered_text(d, 738, 56, "RF OUT L1/L2/L5", fill=(246, 206, 72), font=_font(13, bold=True))
    _draw_centered_text(d, 874, 56, "1 PPS / 10MHz", fill=(104, 220, 248), font=_font(13, bold=True))
    _draw_centered_text(d, 738, 248, "ATTEN / NAV", fill=(176, 198, 220), font=_font(13, bold=True))
    _draw_centered_text(d, 870, 248, "SCENARIO RUN", fill=(94, 236, 154), font=_font(13, bold=True))
    return _to_png(img)


@_decal
def tex_hv_dc_front_fascia() -> bytes:
    """Full 3U EA-PSB 10000 style EV bidirectional HV DC supply front bezel silkscreen."""
    w, h = 960, 290
    img = _canvas("RGB", (w, h), (22, 26, 34))
    d = _draw(img)
    d.rounded_rectangle([4, 4, w - 5, h - 5], radius=10, fill=(24, 28, 36), outline=(66, 78, 94), width=3)
    d.rectangle([12, 10, w - 12, 38], fill=(18, 22, 30))
    d.text(
        (22, 14),
        "HVDC-30K   ·   BIDIRECTIONAL EV HV DC POWER SYSTEM",
        fill=(238, 242, 248),
        font=_font(16, bold=True),
    )
    d.rounded_rectangle([684, 48, 944, 276], radius=8, outline=(218, 122, 34), width=2)
    _draw_centered_text(d, 752, 56, "VOLTAGE", fill=(252, 212, 74), font=_font(13, bold=True))
    _draw_centered_text(d, 872, 56, "CURRENT", fill=(74, 226, 255), font=_font(13, bold=True))
    _draw_centered_text(d, 752, 218, "HV OUT ON", fill=(248, 156, 56), font=_font(13, bold=True))
    _draw_centered_text(d, 872, 218, "INTERLOCK", fill=(224, 232, 242), font=_font(13, bold=True))
    _draw_centered_text(d, 752, 254, "USB", fill=(166, 188, 210), font=_font(12, bold=True))
    return _to_png(img)


@_decal
def tex_hv_dc_rear_warning() -> bytes:
    """High-contrast rear EV 1000V DC busbar safety & pinout warning plate."""
    w, h = 420, 240
    img = _canvas("RGB", (w, h), (24, 28, 36))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(232, 124, 24), width=4)
    d.rectangle([8, 8, w - 9, 54], fill=(232, 124, 24))
    _draw_centered_text(d, w // 2, 18, "DANGER · 1000 V DC BUSBAR", fill=(18, 18, 22), font=_font(20, bold=True))
    d.text((22, 68), "+DC (RED)    /    -DC (BLK)", fill=(246, 212, 82), font=_font(18, bold=True))
    d.text((22, 102), "MAX 30 kW BIDIRECTIONAL REGEN", fill=(224, 234, 246), font=_font(15, bold=True))
    d.text((22, 134), "TORQUE M8 BUS BOLTS: 12 Nm", fill=(154, 206, 238), font=_font(14, bold=True))
    d.text((22, 166), "CLOSE POLYCARBONATE GUARD", fill=(246, 124, 102), font=_font(14, bold=True))
    d.text((22, 198), "3P 400V AC  ·  CAN  ·  HVIL", fill=(166, 188, 210), font=_font(14, bold=True, mono=True))
    return _to_png(img)


@_decal
def tex_pxie_blades_fascia() -> bytes:
    """Composite 8-blade vertical silkscreen fascia for the 4U PXIe-1085 modular HIL chassis."""
    w, h = 1024, 340
    img = _canvas("RGB", (w, h), (186, 192, 200))
    d = _draw(img)
    blades = (
        ("SLOT 1", "CPU CTRL", (56, 86, 128), ("LAN1", "LAN2", "USB", "DP")),
        ("SLOT 2", "8-CH DIG", (36, 98, 132), ("CH0", "CH1", "CH2", "CH3")),
        ("SLOT 3", "5 GS/s", (36, 98, 132), ("CH0", "CH1", "CH2", "CH3")),
        ("SLOT 4", "RF VST", (142, 48, 56), ("RF IN", "RF OUT", "LO IN", "LO OUT")),
        ("SLOT 5", "CAN FD", (166, 92, 22), ("PORT 1", "", "PORT 2", "")),
        ("SLOT 6", "DIG I/O", (42, 114, 78), ("BANK A", "32-CH", "PPMU", "CLK")),
        ("SLOT 7", "FIU RELAY", (66, 78, 96), ("FAULT", "BUS", "ECU", "LOAD")),
        ("SLOT 8", "64-CH MUX", (66, 78, 96), ("BANK 1", "MUX", "BANK 2", "TRIG")),
    )
    bw = w // 8
    for i, (code, sub, accent, labels) in enumerate(blades):
        x0 = i * bw
        bg = (158, 166, 178) if i == 0 else (194, 200, 208)
        d.rectangle([x0 + 2, 2, x0 + bw - 3, h - 3], fill=bg, outline=(96, 104, 116), width=2)
        d.rectangle([x0 + 4, 4, x0 + bw - 5, 48], fill=accent)
        _draw_centered_text(d, x0 + bw // 2, 10, code, fill=(246, 250, 254), font=_font(15, bold=True))
        _draw_centered_text(d, x0 + bw // 2, 28, sub, fill=(214, 232, 246), font=_font(12, bold=True))
        for k, plbl in enumerate(labels):
            if plbl:
                _draw_centered_text(d, x0 + bw // 2, 68 + k * 56, plbl, fill=(32, 38, 46), font=_font(12, bold=True))
        d.rectangle([x0 + 6, h - 34, x0 + bw - 7, h - 6], fill=(34, 40, 50))
        _draw_centered_text(d, x0 + bw // 2, h - 27, f"SLOT {i + 1}", fill=(214, 224, 236), font=_font(12, bold=True))
    return _to_png(img)


@_decal
def tex_decade_digits_strip() -> bytes:
    """Crisp 7-window recessed numeric thumbwheel digit readout (`0 0 1 0 0 0 0` = 10.0000 kOhm)."""
    w, h = 560, 76
    img = _canvas("RGB", (w, h), (18, 22, 28))
    d = _draw(img)
    digits = ("0", "0", "1", "0", "0", "0", "0")
    step = w // 7
    for i, dig in enumerate(digits):
        cx = i * step + step // 2
        d.rounded_rectangle(
            [cx - 24, 8, cx + 24, h - 8], radius=6, fill=(244, 246, 248), outline=(92, 102, 116), width=3
        )
        col = (196, 28, 34) if i == 2 else (18, 22, 28)
        _draw_centered_text(d, cx, 14, dig, fill=col, font=_font(44, bold=True, mono=True))
    return _to_png(img)


@_decal
def tex_pei_buildplate() -> bytes:
    """Textured golden PEI engineering build plate with 20 mm calibration grid & orientation arrows."""
    w, h = 512, 512
    img = _canvas("RGB", (w, h), (192, 146, 52))
    d = _draw(img)
    d.rectangle([6, 6, w - 7, h - 7], outline=(112, 82, 24), width=4)
    # 10x10 precision calibration grid.
    for i in range(1, 10):
        pos = 26 + i * 46
        col = (152, 114, 38) if i % 2 else (126, 92, 28)
        d.line([(pos, 26), (pos, h - 48)], fill=col, width=2 if i == 5 else 1)
        d.line([(26, pos), (w - 26, pos)], fill=col, width=2 if i == 5 else 1)
    d.rectangle([26, 26, w - 26, h - 48], outline=(98, 70, 20), width=3)
    d.text(
        (34, h - 38),
        "CORE-XY PRO   ·   TEXTURED PEI 256×256 mm   ·   MAX 120°C",
        fill=(54, 38, 12),
        font=_font(13, bold=True),
    )
    return _to_png(img)


@_decal
def tex_cable_label_tag() -> bytes:
    """Freshly printed yellow heat-shrink automotive wire tag with text and crisp miniature QR matrix."""
    w, h = 320, 130
    img = _canvas("RGB", (w, h), (238, 196, 24))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(176, 138, 12), width=3)
    d.text((18, 18), "ECU-CAN1-HI", fill=(18, 20, 24), font=_font(28, bold=True, mono=True))
    d.text((18, 56), "J104 · PIN 06 · 500k", fill=(32, 34, 40), font=_font(17, bold=True, mono=True))
    d.text((18, 88), "LAB-MANGO · ASSET #402", fill=(48, 50, 56), font=_font(13, bold=True))
    # Crisp deterministic 9x9 QR code matrix on right edge.
    qx0, qy0, cell = 228, 22, 8
    d.rectangle([qx0 - 4, qy0 - 4, qx0 + 9 * cell + 4, qy0 + 9 * cell + 4], fill=(248, 248, 246))
    pattern = (
        "111010111",
        "101101101",
        "111011111",
        "010100010",
        "101110101",
        "010011010",
        "111010101",
        "101101010",
        "111011101",
    )
    for r, row in enumerate(pattern):
        for c, ch in enumerate(row):
            if ch == "1":
                d.rectangle(
                    [qx0 + c * cell, qy0 + r * cell, qx0 + (c + 1) * cell - 1, qy0 + (r + 1) * cell - 1],
                    fill=(16, 18, 22),
                )
    return _to_png(img)


@_decal
def tex_can_logger_front() -> bytes:
    """Brushed-aluminum front port silkscreen strip for automotive multi-bus data logger."""
    w, h = 640, 140
    img = _canvas("RGB", (w, h), (186, 192, 200))
    d = _draw(img)
    d.rectangle([3, 3, w - 4, h - 4], outline=(112, 120, 130), width=3)
    f = _font(18, bold=True)
    _draw_centered_text(d, 108, 12, "CAN 1/2", fill=(24, 28, 34), font=f)
    _draw_centered_text(d, 266, 12, "CAN 3/4", fill=(24, 28, 34), font=f)
    _draw_centered_text(d, 404, 12, "ETH T1", fill=(18, 86, 146), font=f)
    _draw_centered_text(d, 512, 12, "GNSS", fill=(146, 86, 12), font=f)
    _draw_centered_text(d, 580, 12, "4G LTE", fill=(146, 86, 12), font=f)
    return _to_png(img)


@_decal
def tex_usb_pd_front() -> bytes:
    """Charcoal front silkscreen strip for USB-C PD 3.1 & USB4 protocol analyzer."""
    w, h = 640, 130
    img = _canvas("RGB", (w, h), (22, 26, 34))
    d = _draw(img)
    d.rectangle([3, 3, w - 4, h - 4], outline=(62, 78, 96), width=3)
    f = _font(17, bold=True)
    _draw_centered_text(d, 132, 10, "USB-C HOST", fill=(94, 232, 154), font=f)
    _draw_centered_text(d, 286, 10, "USB-C DEV", fill=(74, 224, 255), font=f)
    _draw_centered_text(d, 434, 10, "TRIG IN", fill=(246, 204, 72), font=f)
    _draw_centered_text(d, 536, 10, "TRIG OUT", fill=(246, 204, 72), font=f)
    return _to_png(img)


@_decal
def tex_rack_perforated_door() -> bytes:
    """Industrial grey rear door panel with top/bottom 4x5 louvers and dual circular perforation matrices."""
    w, h = 360, 960
    # sRGB (114, 117, 119) matches linear embedded_rack_grey (0.17, 0.18, 0.185) seamlessly.
    img = _canvas("RGB", (w, h), (114, 117, 119))
    d = _draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(86, 89, 92), width=2)

    # Top and bottom 4x5 stamped louver banks.
    for y_start in (72, 838):
        for col in range(4):
            lx0 = 56 + col * 64
            lx1 = lx0 + 52
            for row in range(5):
                ly = y_start + row * 17
                d.rounded_rectangle([lx0, ly, lx1, ly + 8], radius=2, fill=(134, 138, 140), outline=(78, 81, 84))
                d.rectangle([lx0 + 2, ly + 8, lx1 - 2, ly + 11], fill=(20, 22, 26))

    # Upper & lower dense circular perforation windows (matching IMG_8803 / IMG_8802).
    for y0, rows in ((192, 22), (558, 17)):
        for r in range(rows):
            cy = y0 + r * 15
            for c in range(18):
                cx = 52 + c * 15
                d.ellipse([cx - 4, cy - 4, cx + 4, cy + 4], fill=(16, 18, 22), outline=(80, 83, 86), width=1)
    return _to_png(img)


@_decal
def rack_vent_strip(holes: int) -> bytes:
    """Punched 3 mm apertures on 6 mm centres in a 4 mm door crossbar."""
    img = _canvas("RGB", (holes * 12, 8), "#384550")
    draw = _draw(img)
    for x in range(6, holes * 12, 12):
        draw.ellipse((x - 3, 1, x + 3, 7), fill="#93a1aa")
        draw.ellipse((x - 3, 0.5, x + 3, 6.5), fill="#060a10")
    return _to_png(img)


@_decal
def rack_scale(units: int) -> bytes:
    """Three cage nut holes and a pitch mark per numbered rack unit."""
    img = _canvas("RGB", (22, 42 * units), "#788896")
    draw = _draw(img)
    for i in range(units):
        y = 42 * i
        draw.line((0, y, 21, y), fill="#dde3eb")
        for offset in (6, 21, 36):
            draw.rectangle((2, y + offset - 4, 9, y + offset + 4), "#111927", "#495969")
        draw.text((15, y + 21), str(units - i), font=_font(9, mono=True), anchor="mm", fill="white")
    return _to_png(img)


def _slots(draw: ImageDraw.ImageDraw, bounds: tuple[int, int, int, int], pitch: int, *, silver: bool = False) -> None:
    """Rows of stamped cooling slots with a narrow specular lip."""
    left, top, right, bottom = bounds
    for y in range(top, bottom - pitch + 1, pitch):
        for x in range(left, right - pitch * 3 + 1, pitch * 3):
            draw.rounded_rectangle(
                (x, y, x + pitch * 2.5, y + pitch * 0.7), pitch * 0.3, "#e1e9ef" if silver else "#566371"
            )
            draw.rounded_rectangle(
                (x, y, x + pitch * 2.5, y + pitch * 0.58), pitch * 0.28, "#394554" if silver else "#080e16"
            )


@_decal
def service_panel(kind: str) -> bytes:
    """Vented sheet metal with captive fasteners and recessed service handles."""
    silver = kind == "chassis"
    img = _canvas("RGB", (1024, 2048), "#b3c1ce" if silver else "#293647")
    draw = _draw(img)
    for y in (22, 2026):
        for x in (24, 512, 1000):
            draw.ellipse((x - 10, y - 10, x + 10, y + 10), "#697583", "#d2ddea", 2)
            draw.line((x - 6, y, x + 6, y), fill="#18212b", width=3)
            draw.line((x, y - 6, x, y + 6), fill="#18212b", width=3)
    if kind == "side":
        for y in (40, 1028):
            draw.rounded_rectangle((18, y, 1006, y + 980), 12, "#263344", "#111927", 5)
            draw.rounded_rectangle((360, y + 86, 664, y + 145), 12, "#0a1119", "#586678", 4)
            draw.rectangle((380, y + 94, 644, y + 109), "#465565")
            _slots(draw, (60, y + 746, 964, y + 943), 16)
    elif silver:
        for x in (68, 552):
            _slots(draw, (x, 156, x + 405, 730), 14, silver=True)
        draw.rectangle((65, 1720, 450, 1960), "#ebeef0", "#627485", 3)
        draw.text((88, 1740), "FIELD SERVICE", font=_font(32, bold=True), fill="#192536")
        for i in range(73):
            draw.rectangle((88 + i * 4, 1810, 89 + i * 4 + i % 3, 1888), "#101a21")
        draw.text((88, 1896), "01   /   SYSTEM ENCLOSURE", font=_font(20, mono=True), fill="#192536")
        draw.polygon([(885, 1800), (820, 1920), (950, 1920)], "#ffd338", "#13191e", 5)
        draw.text((885, 1880), "!", font=_font(68, bold=True), anchor="mm", fill="#111827")
    else:
        for y in (74, 726, 1378):
            draw.rounded_rectangle((38, y, 986, y + 598), 14, "#354455", "#647484", 4)
            _slots(draw, (68, y + 25, 966, y + 580), 14)
    return _to_png(img)


@_decal
def equipment_face(key: str, units: int, style: str) -> bytes:
    """2K face artwork. Keep legends clear of the modeled bezels and controls."""
    h = units * 210 - 50
    img = _canvas("RGB", (2048, h), "#1c2734")
    draw = _draw(img)
    color = {
        "gpu-server": "#b3ed47",
        "rack-battery": "#ef9652",
        "dwdm-shelf": "#b899ff",
        "blade-chassis": "#fa8668",
        "nvme-shelf": "#62ebca",
        "fiber-patch-panel": "#f7c743",
    }.get(key, "#57c8f2")
    draw.rectangle((0, 0, 2047, 58), "#101925")
    draw.rectangle((24, 12, 40, 46), color)
    draw.text((66, 29), key.replace("-", " ").upper(), font=_font(31, bold=True), anchor="lm", fill="#ebf3fa")
    draw.text((1660, 29), "SYS     LINK     ID", font=_font(20, mono=True), fill="#aabeca", anchor="rm")
    for i, c in enumerate(("#53efad", "#8fcaff", "#ffc566")):
        draw.ellipse((1700 + i * 46, 18, 1722 + i * 46, 40), c)
    draw.line((0, 58, 2047, 58), color, 3)
    if style == "header":
        _slots(draw, (36, 76, 2016, 153), 15)
    elif style == "ports":
        copper = key == "copper-patch-panel"
        fiber = key == "fiber-patch-panel"
        cols = 24 if copper or fiber else 16
        for row in range(units):
            for i in range(cols):
                x = round(64 + (i + 0.5) * 1920 / cols)
                y = round(60 + (row + 0.5) * (h - 60) / units)
                width = 32 if cols == 24 else 48
                draw.rounded_rectangle((x - width, y - 35, x + width, y + 13), 4, "#060b13", "#9daebd", 4)
                if copper:
                    for j in range(8):
                        draw.rectangle((x - 23 + j * 6, y - 29, x - 21 + j * 6, y - 13), "#ffca62")
                    draw.rectangle((x - 12, y + 6, x + 12, y + 16), "#080e15")
                else:
                    for sign in (-1, 1):
                        xx = x + sign * (width // 2)
                        draw.rectangle((xx - 12, y - 29, xx + 12, y + 7), "#237fee" if fiber else "#556479")
                        draw.ellipse((xx - 8, y - 19, xx + 8, y - 3), "#080d16", "#b1bbc4")
                draw.text(
                    (x, y + 30), f"{row * cols + i + 1:02}", font=_font(19, mono=True), anchor="mm", fill="#c5d3df"
                )
                draw.rectangle((x - width, y + 25, x - width + 8, y + 33), color if i % 3 else "#66ff98")
    elif style == "bays":
        cols, rows = bay_layout(key)
        for row in range(rows):
            for col in range(cols):
                x0, x1 = round(56 + 1936 * col / cols) + 5, round(56 + 1936 * (col + 1) / cols) - 5
                y0, y1 = round(68 + (h - 80) * row / rows) + 4, round(68 + (h - 80) * (row + 1) / rows) - 4
                draw.rounded_rectangle((x0, y0, x1, y1), 9, "#0a101a", "#748599", 3)
                draw.rounded_rectangle((x0 + 7, y0 + 7, x1 - 7, y1 - 7), 6, "#354152")
                draw.text((x0 + 14, y0 + 12), f"{1 + row * cols + col:02}", font=_font(20, mono=True), fill="#e3edf6")
                _slots(draw, (x0 + 13, y0 + 42, x1 - 10, y1 - 24), 10)
                draw.rectangle((x1 - 38, y0 + 18, x1 - 17, y0 + 26), color)
                draw.rectangle((x1 - 66, y0 + 18, x1 - 48, y0 + 26), "#59ed9f")
                draw.rectangle((x0 + 12, y1 - 22, x1 - 12, y1 - 12), "#101820")
    elif style == "instrument":
        draw.text((1300, 112), "VERTICAL     TIMEBASE", font=_font(34, bold=True), fill="white")
        for i in range(4):
            draw.text((334 + i * 300, h - 99), f"CH {i + 1}", font=_font(30, mono=True), fill=color)
    else:
        for i in range(4):
            x = 66 + i * 484
            draw.rounded_rectangle((x, 85, x + 466, h - 24), 16, "#263343", "#546779", 4)
            _slots(draw, (x + 16, 104, x + 452, h - 76), 14)
            draw.rectangle((x + 18, h - 64, x + 45, h - 48), color)
            draw.text(
                (x + 63, h - 57), f"{i + 1:02}    /    ONLINE", font=_font(20, mono=True), anchor="lm", fill="#d9e7f1"
            )
    return _to_png(img)


def bay_layout(key: str) -> tuple[int, int]:
    """Shared columns and rows for the printed legends and raised eject levers."""
    return {
        "blade-chassis": (10, 1),
        "multi-node-chassis": (4, 2),
        "tape-library": (2, 2),
        "nvme-shelf": (12, 2),
        "disk-enclosure": (8, 4),
        "rack-server": (8, 2),
    }[key]


@_decal
def telemetry(label: str) -> bytes:
    """Instrument screen with original scope traces and channel readouts."""
    img = _canvas("RGB", (1024, 544), "#081725")
    draw = _draw(img)
    draw.rectangle((0, 0, 1023, 66), "#1c374b")
    draw.text((35, 33), label.upper(), font=_font(32, bold=True), anchor="lm", fill="#eef6ff")
    draw.text((982, 33), "●  RUN", font=_font(26, bold=True), anchor="rm", fill="#63f3be")
    for x in range(36, 800, 48):
        draw.line((x, 96, x, 480), "#203e50", 2)
    for y in range(96, 481, 48):
        draw.line((36, y, 804, y), "#203e50", 2)
    for i, (c, value) in enumerate((("#ffc45a", "24.08 V"), ("#45deed", "1.24 A"))):
        draw.line(
            [
                (36 + x, 195 + i * 180 + round(68 * math.sin(x * 0.026 + i) * math.cos(x * 0.006 + i)))
                for x in range(769)
            ],
            c,
            5,
        )
        draw.text((835, 145 + i * 180), f"CH {i + 1}", font=_font(23, mono=True), fill=c)
        draw.text((835, 195 + i * 180), value, font=_font(34, mono=True), fill=c)
    draw.text(
        (36, 495),
        "AC     5.00 V/div           1.00 ms/div            100 kSa/s",
        font=_font(22, mono=True),
        fill="#b4cde0",
    )
    return _to_png(img)


@_decal
def board_silkscreen(key: str) -> bytes:
    """Solder mask, routed traces, vias and reference designators in board coordinates."""
    mask, trace, label = {
        "fpga-development-kit": ("#562d85", "#9958c2", "FPGA   /   LOGIC"),
        "motor-control-development-board": ("#a52b42", "#d85564", "MOTOR   /   CTRL"),
        "sensor-development-kit": ("#125ba4", "#3887d3", "IMU   /   SENSOR"),
    }[key]
    img = _canvas("RGB", (2048, 1408), mask)
    draw = _draw(img)
    for side in (-1, 1):
        for sign in (-1, 1):
            for n in range(22):
                x = 1024 + sign * (n * 11 + 8)
                y = 704 + side * (228 + n * 6)
                end = x + sign * (100 + n * 21)
                draw.line([(x, 704), (x, y), (end, y + side * 116), (end, 704 + side * 614)], trace, 4)
                draw.ellipse((end - 6, y + side * 116 - 6, end + 6, y + side * 116 + 6), "#253448", "#d9c486", 2)
                draw.line(
                    [
                        (1024, 704 + side * n * 10),
                        (1390 if sign > 0 else 658, 704 + side * n * 10),
                        (1024 + sign * 550, 704 + side * (80 + n * 14)),
                        (1024 + sign * 887, 704 + side * (80 + n * 14)),
                    ],
                    trace,
                    4,
                )
    draw.rectangle((741, 420, 1307, 988), outline="white", width=5)
    for i in range(28):
        for y in (53, 1355):
            x = round(1024 + (i - 13.5) * 2048 / 32)
            draw.rectangle((x - 22, y - 21, x + 22, y + 21), "#ddb755")
    for i in range(10):
        draw.text((1700, 215 + i * 98), f"R{i + 1}", font=_font(23, mono=True), fill="white")
    draw.text((140, 137), label, font=_font(48, bold=True), fill="white")
    draw.text((1530, 138), "J2   /   GPIO", font=_font(35, mono=True), fill="white")
    draw.text((170, 1200), "REV  01    3V3   GND   CLK", font=_font(32, mono=True), fill="white")
    draw.text((1340, 974), "U1", font=_font(32, mono=True), fill="white")
    return _to_png(img)


@_decal
def desktop_display() -> bytes:
    """Layered contour wallpaper and a small desktop dock for the open notebooks."""
    img = _canvas("RGB", (2048, 1280), "#11203d")
    draw = _draw(img)
    for i, color in enumerate(
        ("#233677", "#3446a7", "#3c67d4", "#4f9ff0", "#55dce0", "#118bae", "#10385b", "#0a213b")
    ):
        ridge = [
            (x, round(420 + i * 99 + 245 * math.sin(x / 450 + i * 0.35) + 90 * math.cos(x / 240 - i * 0.6)))
            for x in range(0, 2050, 2)
        ]
        draw.polygon([*ridge, (2048, 1280), (0, 1280)], color)
        draw.line(ridge, fill="#94dbff", width=2)
    draw.rounded_rectangle((660, 1158, 1388, 1256), 35, "#162945", "#617c9a", 3)
    for i, color in enumerate(
        ("#42aeeb", "#12baab", "#ff9263", "#7496fc", "#c784ec", "#ffc264", "#3a9aff", "#657a98")
    ):
        x = 687 + i * 87
        draw.rounded_rectangle((x, 1175, x + 64, 1239), 15, color)
        draw.ellipse((x + 15, 1190, x + 49, 1224), outline="white", width=6)
    return _to_png(img)


@_decal
def station_plate(legend: str) -> bytes:
    """Engraved silver equipment tag with a ground symbol and contrasting name strip."""
    img = _canvas("RGB", (540, 108), (216, 221, 224))
    draw = _draw(img)
    draw.rectangle((5, 5, 534, 102), outline=(56, 62, 68), width=3)
    draw.rectangle((14, 14, 94, 94), fill=(27, 63, 49))
    draw.line([(54, 24), (54, 54)], fill="white", width=4)
    for row in range(3):
        offset = 24 - row * 7
        draw.line([(54 - offset, 54 + row * 10), (54 + offset, 54 + row * 10)], fill="white", width=4)
    draw.text((312, 54), legend, font=_font(35, bold=True), fill=(32, 39, 44), anchor="mm")
    return _to_png(img)


@_decal
def notebook_keys() -> bytes:
    """Keyboard with staggered rows, key legends and a full space bar."""
    img = _canvas("RGB", (2048, 748), "#0c1118")
    draw = _draw(img)
    rows = [
        "ESC F1 F2 F3 F4 F5 F6 F7 F8 F9 F10 F11 F12",
        "1 2 3 4 5 6 7 8 9 0 - = DEL",
        "TAB Q W E R T Y U I O P [ ]",
        "CAPS A S D F G H J K L ; ENTER",
        "SHIFT Z X C V B N M , . / SHIFT",
        "CTRL FN ALT SPACE ALT ← ↑ ↓ →",
    ]
    for row, keys in enumerate(rows):
        labels = keys.split()
        weights = [5.5 if s == "SPACE" else 1.55 if len(s) > 3 else 1 for s in labels]
        x = 10.0
        for label, weight in zip(labels, weights, strict=True):
            end = x + 2028 * weight / sum(weights)
            y = 10 + row * 122
            draw.rounded_rectangle((x, y, end - 8, y + 110), 16, "#252e3a", "#566473", 3)
            if label != "SPACE":
                draw.text(((x + end) / 2 - 4, y + 55), label, font=_font(33, mono=True), anchor="mm", fill="#f4f8fa")
            x = end
    return _to_png(img)


@_decal
def chip_marking(key: str) -> bytes:
    """Laser-etched part number on the controller package."""
    img = _canvas("RGB", (320, 176), "#1b2028")
    draw = _draw(img)
    code = {
        "fpga-development-kit": "FPGA  78K",
        "sensor-development-kit": "IMU  6AX",
        "motor-control-development-board": "MC  M4F",
    }
    draw.text((20, 29), code[key], font=_font(42, mono=True), fill="#cad1d5")
    draw.text((22, 99), "LM    0248    A1", font=_font(25, mono=True), fill="#8f9ba7")
    return _to_png(img)


@_decal
def fan_rotor() -> bytes:
    """Seven impeller blades under concentric wire finger guards."""
    img = _canvas("RGB", (512, 512), "#222d3c")
    draw = _draw(img)
    for radius, c in ((255, "#627286"), (249, "#131a25"), (236, "#080e17")):
        draw.ellipse((256 - radius, 256 - radius, 256 + radius, 256 + radius), c)
    for i in range(7):
        angle = 2 * math.pi * i / 7
        points = [
            (256 + r * math.cos(angle + a), 256 + r * math.sin(angle + a))
            for r, a in ((55, 0), (117, 0.1), (206, 0.37), (230, 0.54), (228, 0.9), (161, 0.8), (60, 0.56))
        ]
        draw.polygon(points, "#53647a", "#8b9baa", 2)
    for r in range(72, 234, 23):
        draw.ellipse((256 - r, 256 - r, 256 + r, 256 + r), outline="#8895a3", width=4)
    for x in (25, 487):
        for y in (25, 487):
            draw.ellipse((x - 9, y - 9, x + 9, y + 9), "#738397", "#b5c1ce", 2)
    return _to_png(img)


@_decal
def facility_door(key: str) -> bytes:
    """Printed metering strip and powder-coated louver panels on a hinged door."""
    power = key == "power-distribution-cabinet"
    img = _canvas("RGB", (820, 2048), "#d2dae1" if power else "#263445")
    draw = _draw(img)
    draw.rounded_rectangle((56, 88, 764, 454), 18, "#121c29", "#768296", 6)
    draw.text((94, 125), "DISTRIBUTION" if power else "BATTERY SYSTEM", fill="#e2e8ef", font=_font(44, bold=True))
    for i, name in enumerate(("L1", "L2", "L3") if power else ("A", "B", "C")):
        x = 96 + i * 218
        draw.rectangle((x, 225, x + 184, 376), "#27364a")
        draw.text((x + 18, 244), name, font=_font(22, mono=True), fill="#a1b4c6")
        draw.text((x + 18, 299), "230 V" if power else "100 %", font=_font(44, mono=True), fill="#6ffff1")
    for y in (528, 1492):
        _slots(draw, (72, y, 748, y + 397), 25, silver=power)
    draw.polygon([(410, 1060), (315, 1224), (505, 1224)], "#ffca31", "#101720", 7)
    draw.polygon(
        [(410, 1097), (384, 1157), (411, 1157), (395, 1200), (445, 1140), (416, 1140), (436, 1097)], "#0d121a"
    )
    return _to_png(img)


# --- Embedded lab devices and stations (original artwork, no vendor marks) --------------------------------


def legend_x(index: int, count: int) -> float:
    """Centre of legend ``index`` of ``count`` as a fraction of the panel width, from -0.5 to 0.5.

    ``lab_panel`` prints its labels here, so the builders place the matching ports at the same spots.
    """
    return 0.08 + 0.84 * (index + 0.5) / count - 0.5


@_decal
def lab_panel(
    title: str,
    subtitle: str,
    labels: tuple[str, ...],
    accent: str,
    *,
    light: bool = False,
    aspect: float = 4.0,
) -> bytes:
    """2K front or top panel: title band, accent stripe, fine graduations and one label per port.

    ``aspect`` is the panel's width over its height, so the artwork is not stretched on the model.
    """
    width = 2048
    height = max(256, round(width / aspect))
    bg, fg, muted, line = (
        ("#d6dce2", "#17212c", "#3c4a58", "#9aa7b4") if light else ("#18212c", "#e9f0f6", "#9fb1c2", "#324253")
    )
    img = _canvas("RGB", (width, height), bg)
    draw = _draw(img)
    band = max(48, height // 7)
    draw.rectangle((0, 0, width - 1, band), "#0f1720" if not light else "#c3cbd3")
    draw.rectangle((0, band, width - 1, band + 6), accent)
    draw.rectangle((28, band // 4, 44, band - band // 4), accent)
    draw.text((70, band // 2), title.upper(), font=_font(max(22, band // 2), bold=True), anchor="lm", fill=fg)
    draw.text((width - 40, band // 2), subtitle, font=_font(max(16, band // 3)), anchor="rm", fill=muted)
    # Fine sheet-metal graduations along the lower edge.
    for x in range(40, width - 40, 32):
        draw.line((x, height - 18, x, height - (30 if x % 160 == 40 else 24)), fill=line, width=2)
    label_font = _font(max(16, height // 14), bold=True)
    for i, label in enumerate(labels):
        cx = round((legend_x(i, len(labels)) + 0.5) * width)
        draw.text((cx, height - 52), label, font=label_font, anchor="mm", fill=muted)
        draw.rectangle((cx - 40, height - 74 - height // 40, cx + 40, height - 72 - height // 40), fill=accent)
    draw.rectangle((0, 0, width - 1, height - 1), outline=line, width=4)
    return _to_png(img)


@_decal
def lab_screen(title: str, rows: tuple[str, ...], accent: str) -> bytes:
    """1K display: header, readout rows and a deterministic trace."""
    w, h = 1024, 576
    img = _canvas("RGB", (w, h), "#06121c")
    draw = _draw(img)
    draw.rectangle((0, 0, w - 1, 62), "#10283a")
    draw.text((28, 31), title.upper(), font=_font(30, bold=True), anchor="lm", fill="#eaf4fb")
    draw.text((w - 28, 31), "● LIVE", font=_font(24, bold=True), anchor="rm", fill="#5ff0b2")
    for i, row in enumerate(rows):
        y = 96 + i * 62
        draw.text((32, y), row, font=_font(34, mono=True), fill=accent if i == 0 else "#c9dbe8")
    top = 96 + len(rows) * 62 + 12
    for x in range(32, w - 32, 48):
        draw.line((x, top, x, h - 24), "#14303f", 1)
    for y in range(top, h - 23, 40):
        draw.line((32, y, w - 32, y), "#14303f", 1)
    mid = (top + h - 24) / 2
    amp = (h - 24 - top) * 0.32
    points = [(x, mid - amp * math.sin(x / 47.0) * (0.6 + 0.4 * math.cos(x / 151.0))) for x in range(32, w - 32, 4)]
    draw.line(points, fill=accent, width=4)
    return _to_png(img)


@_decal
def lab_pcb(label: str, mask: str) -> bytes:
    """2K circuit board top: solder mask, routed traces, vias and an original silkscreen label."""
    w, h = 2048, 1280
    img = _canvas("RGB", (w, h), mask)
    draw = _draw(img)
    trace = "#c9a64a"
    for i in range(18):
        y = 120 + i * 58
        x0 = 90 + (i * 137) % 600
        x1 = x0 + 500 + (i * 211) % 700
        draw.line((x0, y, x1, y, x1 + 60, y + 60), fill=trace, width=6)
        draw.ellipse((x1 + 52, y + 52, x1 + 70, y + 70), fill="#e8d48a", outline="#5a4a1a", width=2)
    for i in range(40):
        x = 120 + (i * 389) % (w - 240)
        y = 140 + (i * 263) % (h - 280)
        draw.ellipse((x - 9, y - 9, x + 9, y + 9), fill="#e8d48a")
    draw.rectangle((40, 40, w - 41, h - 41), outline="#f4f4f0", width=5)
    draw.text((80, h - 110), label.upper(), font=_font(54, bold=True), fill="#f4f4f0")
    return _to_png(img)


# --- Embedded test rack control boxes -------------------------------------------------------------------------

_CONTROL_BOX_PX_PER_MM = 8
# sRGB of the linear "safety_orange" material, so the printed face and the moulded box match.
_SAFETY_ORANGE = (231, 108, 13)


def _arc_text(img: Image.Image, text: str, centre: tuple[float, float], radius: float, *, top: bool, size: int) -> None:
    """Letters along a circle, reading left to right: over the top (``top``) or along the bottom."""
    font = _font(size, bold=True)
    scale = _DECAL_SCALE.get()
    widths = [font.getlength(ch) / scale for ch in text]
    spread = sum(widths) / radius  # radians the text spans
    angle = -spread / 2
    for ch, width in zip(text, widths, strict=True):
        mid = angle + width / (2 * radius)
        glyph = _canvas("LA", (size * 2, size * 2), (0, 0))
        _draw(glyph).text((size, size), ch, fill=(0, 255), font=font, anchor="mm")
        # Over the top letters lean with the circle; along the bottom they stay upright, read from outside.
        theta = mid if top else -mid
        glyph = glyph.rotate(-math.degrees(theta), resample=Image.Resampling.BICUBIC)
        cx = centre[0] + radius * math.sin(mid)
        cy = centre[1] - radius * math.cos(mid) if top else centre[1] + radius * math.cos(mid)
        img.paste(glyph.convert("RGBA"), (round((cx - size) * scale), round((cy - size) * scale)), glyph)
        angle += width / radius


@_decal
def tex_control_box_face(width_mm: int, height_mm: int, parts: tuple[tuple[str, float], ...]) -> bytes:
    """High-resolution printed front of an orange control box (8 px per mm).

    ``parts`` are (kind, x in mm from the box centre): "estop" prints the yellow EMERGENCY STOP legend disc,
    "timer" the 0-30 minute scale ring, "start" the START label. The lid seam and screw recesses are printed too.
    """
    k = _CONTROL_BOX_PX_PER_MM
    w, h = width_mm * k, height_mm * k
    img = _canvas("RGBA", (w, h), (*_SAFETY_ORANGE, 255))
    d = _draw(img)
    # Lid seam 6 mm under the top edge, and a soft moulded edge.
    d.line([(6 * k, 6 * k), (w - 6 * k, 6 * k)], fill=(70, 32, 6, 255), width=max(2, k // 3))
    d.rectangle([0, 0, w - 1, h - 1], outline=(196, 88, 10, 255), width=k)
    for sx in (1, w - 1):
        for sy in (1, h - 1):
            x = 10 * k if sx == 1 else w - 10 * k
            y = 9 * k if sy == 1 else h - 9 * k
            d.ellipse([x - 4 * k, y - 4 * k, x + 4 * k, y + 4 * k], fill=(205, 94, 11, 255))
    cy = h / 2
    for kind, x_mm in parts:
        cx = w / 2 + x_mm * k
        if kind == "estop":
            r = 25 * k
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(250, 204, 21, 255), outline=(40, 34, 6, 255), width=k // 2)
            _arc_text(img, "EMERGENCY", (cx, cy), 22.6 * k, top=True, size=round(3.3 * k))
            _arc_text(img, "STOP", (cx, cy), 22.6 * k, top=False, size=round(3.3 * k))
        elif kind == "timer":
            outer, inner = 26 * k, 19.5 * k
            d.ellipse([cx - outer, cy - outer, cx + outer, cy + outer], fill=(28, 30, 34, 255))
            d.ellipse([cx - inner, cy - inner, cx + inner, cy + inner], fill=(18, 19, 22, 255))
            for minute in range(31):
                ang = math.radians(-135 + minute * 9)
                long_tick = minute % 5 == 0
                r0, r1 = (outer - 1.2 * k, outer - (3.4 if long_tick else 2.2) * k)
                d.line(
                    [(cx + r0 * math.sin(ang), cy - r0 * math.cos(ang)), (cx + r1 * math.sin(ang), cy - r1 * math.cos(ang))],
                    fill=(236, 238, 240, 255),
                    width=max(2, k // (3 if long_tick else 5)),
                )
                if long_tick:
                    rt = outer - 5.6 * k
                    d.text(
                        (cx + rt * math.sin(ang), cy - rt * math.cos(ang)),
                        str(minute),
                        fill=(236, 238, 240, 255),
                        font=_font(round(2.4 * k), bold=True),
                        anchor="mm",
                    )
        elif kind == "start":
            d.text((cx, cy + 22.5 * k), "START", fill=(28, 22, 16, 255), font=_font(round(4 * k), bold=True), anchor="mm")
    return _to_png(img.convert("RGB"))


# --- Rack accessories ---------------------------------------------------------------------------------------


@_decal
def rack_accessory_strip(title: str, rating: str) -> bytes:
    """Narrow legends for 19-inch accessories, with an asset tag field and alignment marks."""
    img = _canvas("RGB", (1024, 64), "#20252b")
    draw = _draw(img)
    draw.rectangle((10, 10, 18, 54), fill="#ffc553")
    draw.text((34, 32), title, font=_font(29, bold=True), anchor="lm", fill="#eff3f7")
    draw.text((745, 32), rating, font=_font(22, mono=True), anchor="rm", fill="#c2cbd5")
    draw.rounded_rectangle((780, 8, 1014, 56), radius=3, fill="#dfe4e8")
    draw.text((790, 32), "ID", font=_font(18, bold=True), anchor="lm", fill="#343a42")
    draw.line((825, 43, 999, 43), fill="#7f8994", width=2)
    return _to_png(img)


@_decal
def relay_rack_scale(units: int, holes_left: bool) -> bytes:
    """12-24 tapped holes on EIA pitch, read upward from the lowest unit."""
    img = _canvas("RGB", (34, 44 * units), "#353d46")
    draw = _draw(img)
    for n in range(units):
        y = n * 44
        draw.line((0, y, 33, y), fill="#aab5bf")
        draw.text(
            (23 if holes_left else 11, y + 22), str(units - n), font=_font(12, mono=True), anchor="mm", fill="white"
        )
        for offset in (6, 22, 38):
            x = 8 if holes_left else 26
            draw.ellipse((x - 3, y + offset - 3, x + 3, y + offset + 3), fill="#080b0f")
    return _to_png(img)


# Batch 4 — desk peripherals and power.


@_decal
def keycap_legends(labels: tuple[str, ...]) -> bytes:
    """One 16-column texture atlas for every key, sampled independently on its raised cap."""
    img = _canvas("RGB", (1024, 448), "#343840")
    d = _draw(img)
    for i, label in enumerate(labels):
        x, y = 64 * (i % 16) + 32, 64 * (i // 16) + 32
        if label in {"Esc", "Enter"}:
            d.rectangle((x - 31, y - 31, x + 31, y + 31), fill="#943648")
        d.text((x, y), label, anchor="mm", fill="#f6f7f9", font=_font(min(32, 77 // len(label)), bold=True))
    return _to_png(img)


@_decal
def peripheral_strip(labels: tuple[str, ...]) -> bytes:
    """One legend above each of the equally spaced jacks or selector keys."""
    img = _canvas("RGB", (1024, 64), "#222831")
    d = _draw(img)
    for i, label in enumerate(labels):
        x = (i + 0.5) * 1024 / len(labels)
        d.text((x, 30), label, anchor="mm", fill="#f7f8fa", font=_font(29, bold=True))
        d.line((x - 10, 55, x + 10, 55), fill="#e39752", width=4)
    return _to_png(img)


@_decal
def badge_reader_target() -> bytes:
    img = _canvas("RGB", (768, 512), "#222832")
    d = _draw(img)
    d.rounded_rectangle((16, 16, 752, 496), radius=40, outline="#596675", width=4)
    for r in (60, 100, 140, 180):
        d.arc((320 - r, 205 - r, 320 + r, 205 + r), start=-45, end=45, fill="#b3e1cd", width=16)
    d.text((384, 382), "TAP BADGE", font=_font(44, bold=True), anchor="mm", fill="#ecf2f6")
    d.text((384, 443), "13.56 MHz", font=_font(26), anchor="mm", fill="#a1b6cd")
    return _to_png(img)


@_decal
def power_rating(title: str, output: str, note: str) -> bytes:
    """High contrast data plate and serial stripe."""
    img = _canvas("RGB", (768, 330), "#222831")
    d = _draw(img)
    d.rectangle((20, 22, 29, 76), fill="#e9a35d")
    d.text((52, 25), title, font=_font(42, bold=True), fill="#f3f6f8")
    d.line((24, 98, 744, 98), fill="#939ca8", width=3)
    d.text((25, 115), output, font=_font(35, bold=True), fill="#f3f6f8")
    d.text((25, 176), note, font=_font(29), fill="#b6c8dc")
    for i in range(50):
        x = 25 + i * 6
        d.rectangle((x, 255, x + 1 + (i * 7 % 4), 303), fill="#ced8e1")
    d.text((740, 278), "INDOOR USE", font=_font(26, bold=True), fill="#e9a35d", anchor="rm")
    return _to_png(img)
