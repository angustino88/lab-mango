"""Deterministic procedural PNG faceplate & LCD textures for Lab Mango 3D reference models.

All textures are rendered in-memory via Pillow (a core backend dependency) and embedded directly
into self-contained GLB v2 binary chunks with zero external URLs or runtime assets.
"""

from __future__ import annotations

import functools
import io
import math
from pathlib import Path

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
def _font(size: int, *, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = _FONT_CANDIDATES_MONO if mono else (_FONT_CANDIDATES_BOLD if bold else _FONT_CANDIDATES_REG)
    for path in candidates:
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def _to_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _draw_vector_logo(
    draw: ImageDraw.ImageDraw, x: int, y: int, scale: float = 1.0, *, text_fill: tuple[int, int, int] = (35, 38, 44)
) -> None:
    """Crisp VECTOR wordmark with signature crimson chevron arrow."""
    f = _font(int(36 * scale), bold=True)
    draw.text((x, y), "VECTOR", fill=text_fill, font=f)
    cx = x + int(172 * scale)
    cy = y + int(20 * scale)
    r = int(20 * scale)
    pts_outer = [
        (cx, cy - r),
        (cx + int(34 * scale), cy),
        (cx, cy + r),
        (cx, cy + int(11 * scale)),
        (cx + int(19 * scale), cy),
        (cx, cy - int(11 * scale)),
    ]
    draw.polygon(pts_outer, fill=(196, 16, 46))


# --- Vector & Lauterbach automotive interfaces -------------------------------------------------------------


@functools.lru_cache(maxsize=32)
def tex_vn1630a_top() -> bytes:
    """Vector VN1630A white top faceplate with grey/crimson bands and 5 labeled LEDs."""
    w, h = 640, 500
    img = Image.new("RGB", (w, h), (242, 244, 246))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(205, 210, 216), width=4)
    _draw_vector_logo(d, 56, 44, scale=1.05)
    d.rectangle([48, 134, w - 48, 236], fill=(122, 126, 132))
    d.text((70, 152), "VN1630A", fill=(250, 251, 252), font=_font(62, bold=True))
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


@functools.lru_cache(maxsize=32)
def tex_vn1630a_front() -> bytes:
    """Vector VN1630A matte-black front plate with crisp CH2/4, CH1/3, Sync labels."""
    w, h = 640, 192
    img = Image.new("RGB", (w, h), (22, 25, 30))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(26, bold=True)
    d.text((132, 20), "CH2/4", fill=(232, 236, 240), font=f)
    d.text((332, 20), "CH1/3", fill=(232, 236, 240), font=f)
    d.text((506, 20), "Sync", fill=(232, 236, 240), font=f)
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_vn5620_top() -> bytes:
    """Vector VN5620 white top faceplate with bold crimson banner, BroadR-Reach specs & ETH/CAN legend."""
    w, h = 640, 620
    img = Image.new("RGB", (w, h), (242, 244, 246))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(205, 210, 216), width=4)
    _draw_vector_logo(d, 58, 42, scale=1.08)
    d.rectangle([42, 134, w - 42, 314], fill=(196, 16, 46))
    d.text((76, 162), "VN5620", fill=(252, 252, 253), font=_font(64, bold=True))
    d.text((76, 246), "Ethernet/CAN Interface", fill=(246, 238, 240), font=_font(30, bold=False))
    specs = ("BroadR-Reach\u00ae", "100BASE-T1", "1000BASE-T1", "100BASE-TX", "1000BASE-T")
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


@functools.lru_cache(maxsize=32)
def tex_vn5620_front() -> bytes:
    """Vector VN5620 matte-black front bezel with ETH 1..4 and CAN 5/6 silkscreen."""
    w, h = 640, 180
    img = Image.new("RGB", (w, h), (22, 25, 30))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(21, bold=True)
    for i in range(4):
        d.text((66 + i * 94, 18), f"ETH {i + 1}", fill=(228, 232, 238), font=f)
    d.text((488, 18), "CAN 5/6", fill=(228, 232, 238), font=f)
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_vt_system_front() -> bytes:
    """Vector VT System VT8012A 3U modular HIL chassis faceplate with 8 labeled VT blades."""
    w, h = 960, 290
    img = Image.new("RGB", (w, h), (28, 32, 38))
    d = ImageDraw.Draw(img)
    # Top Vector header bar with crimson accent stripe.
    d.rectangle([0, 0, w, 46], fill=(22, 26, 32))
    d.rectangle([0, 46, w, 54], fill=(196, 16, 46))
    _draw_vector_logo(d, 20, 8, scale=0.72, text_fill=(238, 242, 246))
    d.text(
        (220, 13), "VT SYSTEM  ·  VT8012A Modular HIL Test Chassis", fill=(208, 216, 226), font=_font(18, bold=True)
    )
    d.text((826, 15), "CANoe RT", fill=(240, 190, 60), font=_font(16, bold=True))
    # 8 individual brushed-aluminum VT modular card blades.
    blades = (
        ("VT6051A", "RT PC", (45, 215, 115)),
        ("VT1004A", "LOAD", (45, 215, 115)),
        ("VT2004A", "STIM", (45, 215, 115)),
        ("VT2516A", "DIG I/O", (245, 180, 40)),
        ("VT2848", "GP I/O", (45, 215, 115)),
        ("VT6104B", "CAN-FD", (55, 205, 245)),
        ("VT6306B", "ETH T1", (55, 205, 245)),
        ("VT7001A", "POWER", (235, 75, 75)),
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


@functools.lru_cache(maxsize=32)
def tex_lauterbach_top() -> bytes:
    """Lauterbach TRACE32 PowerDebug pearl-white top deck with crisp LED legends, wordmark & port silkscreen."""
    w, h = 480, 920
    img = Image.new("RGB", (w, h), (234, 236, 239))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([12, 12, w - 12, h - 12], radius=16, outline=(202, 206, 212), width=3)
    f_sm = _font(20, bold=True)
    f_xs = _font(17, bold=True)
    d.text((394, 42), "CE", fill=(72, 78, 86), font=f_sm)
    d.text((84, 72), "A", fill=(52, 58, 66), font=f_sm)
    d.text((84, 168), "B", fill=(52, 58, 66), font=f_sm)
    d.text((126, 122), "TRACE32  DEBUG / TRACE", fill=(62, 68, 76), font=f_xs)
    d.rectangle([62, 286, w - 62, 620], fill=(208, 212, 218), outline=(172, 178, 186), width=2)
    d.text((136, 642), "LAUTERBACH", fill=(32, 36, 42), font=_font(30, bold=True))
    d.text((140, 678), "POWERDEBUG  USB 3.0", fill=(68, 74, 84), font=_font(17, bold=True))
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


@functools.lru_cache(maxsize=32)
def tex_saleae_logic_top() -> bytes:
    """Saleae Logic Pro 16 sleek anodized charcoal aluminum pod top silkscreen."""
    w, h = 640, 480
    img = Image.new("RGB", (w, h), (34, 38, 44))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([12, 12, w - 12, h - 12], radius=24, fill=(38, 42, 50), outline=(66, 74, 86), width=3)
    # Subtle brushed diagonal highlight stripe.
    d.line([36, 98, w - 36, 98], fill=(64, 72, 84), width=2)
    d.text((48, 40), "SALEAE", fill=(238, 244, 250), font=_font(38, bold=True))
    d.text((246, 48), "LOGIC PRO 16", fill=(95, 198, 245), font=_font(28, bold=True))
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


@functools.lru_cache(maxsize=32)
def tex_segger_jlink_top() -> bytes:
    """SEGGER J-Link PRO iconic emerald-green & white top label on matte-black debugger."""
    w, h = 640, 420
    img = Image.new("RGB", (w, h), (22, 25, 30))
    d = ImageDraw.Draw(img)
    # White & SEGGER emerald-green rounded decal inlay.
    d.rounded_rectangle([24, 24, w - 24, h - 24], radius=24, fill=(244, 247, 249), outline=(42, 48, 56), width=4)
    # Signature diagonal green upper banner.
    d.rectangle([28, 28, w - 28, 178], fill=(14, 138, 68))
    d.text((56, 52), "SEGGER", fill=(252, 254, 253), font=_font(54, bold=True))
    d.text((58, 120), "It simply works!", fill=(208, 244, 222), font=_font(22, bold=True))
    # Main J-Link PRO designation.
    d.text((56, 206), "J-Link PRO", fill=(24, 30, 38), font=_font(52, bold=True))
    d.text((58, 274), "JTAG / SWD  ·  USB & 100M Ethernet Debug Probe", fill=(72, 80, 92), font=_font(20, bold=True))
    # Bottom status LED legends & URL.
    d.line([54, 326, w - 54, 326], fill=(195, 204, 212), width=2)
    d.ellipse([60, 344, 80, 364], fill=(42, 215, 110), outline=(72, 80, 88), width=2)
    d.text((92, 344), "TARGET / LINK", fill=(58, 66, 76), font=_font(17, bold=True))
    d.text((394, 344), "www.segger.com", fill=(14, 138, 68), font=_font(19, bold=True))
    return _to_png(img)


# --- Power supplies, Electronic Load, DMM, Oscilloscope, AWG, RF Spectrum Analyzer -------------------------


@functools.lru_cache(maxsize=32)
def tex_keysight_psu_front() -> bytes:
    """Keysight E36312A triple-output programmable DC power supply front bezel & 4.3-inch TFT."""
    w, h = 840, 460
    img = Image.new("RGB", (w, h), (38, 42, 48))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([8, 8, w - 8, h - 8], radius=16, fill=(46, 51, 59), outline=(92, 98, 110), width=4)
    # Keysight signature top header with subtle crimson accent pulse bar.
    d.rectangle([28, 22, 168, 28], fill=(214, 28, 48))
    d.text((28, 34), "KEYSIGHT", fill=(238, 242, 248), font=_font(24, bold=True))
    d.text(
        (178, 36), "E36312A   Triple Output Programmable DC Supply", fill=(184, 194, 208), font=_font(18, bold=True)
    )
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


@functools.lru_cache(maxsize=32)
def tex_rigol_dp831_front() -> bytes:
    """Rigol DP831A/DP831 triple-output programmable DC power supply front bezel & color TFT."""
    w, h = 800, 460
    img = Image.new("RGB", (w, h), (42, 46, 54))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([8, 8, w - 8, h - 8], radius=18, fill=(52, 57, 66), outline=(88, 95, 108), width=4)
    d.text((34, 22), "RIGOL", fill=(235, 240, 248), font=_font(30, bold=True))
    d.text((152, 28), "DP831", fill=(245, 195, 45), font=_font(24, bold=True))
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


@functools.lru_cache(maxsize=32)
def tex_toellner_8952_front() -> bytes:
    """Toellner TOE 8952 low-profile German laboratory DC power supply front panel."""
    w, h = 960, 310
    img = Image.new("RGB", (w, h), (222, 224, 226))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([6, 6, w - 6, h - 6], radius=10, fill=(216, 219, 222), outline=(145, 150, 158), width=4)
    d.rectangle([18, 16, w - 18, 56], fill=(38, 44, 54))
    d.text((34, 24), "TOELLNER", fill=(245, 248, 252), font=_font(24, bold=True))
    d.text((206, 26), "TOE 8952", fill=(248, 195, 45), font=_font(22, bold=True))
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


@functools.lru_cache(maxsize=32)
def tex_dc_load_front() -> bytes:
    """ITECH IT8511A+ / Rigol DL3021 Programmable DC Electronic Load front panel."""
    w, h = 840, 420
    img = Image.new("RGB", (w, h), (34, 38, 44))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([8, 8, w - 8, h - 8], radius=14, fill=(40, 45, 52), outline=(84, 92, 104), width=4)
    d.text((30, 22), "ITECH", fill=(242, 246, 250), font=_font(26, bold=True))
    d.text(
        (132, 25),
        "IT8512A+   Programmable DC Electronic Load   150V / 30A / 300W",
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


@functools.lru_cache(maxsize=32)
def tex_awg_front() -> bytes:
    """Keysight 33500B / Rigol DG4000 dual-channel arbitrary waveform generator front panel."""
    w, h = 840, 400
    img = Image.new("RGB", (w, h), (38, 43, 50))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([8, 8, w - 8, h - 8], radius=16, fill=(46, 52, 60), outline=(92, 100, 114), width=4)
    d.rectangle([28, 20, 152, 25], fill=(214, 28, 48))
    d.text((28, 30), "KEYSIGHT", fill=(240, 244, 250), font=_font(22, bold=True))
    d.text((168, 32), "33522B   30 MHz Trueform Waveform Generator", fill=(186, 196, 210), font=_font(17, bold=True))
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


@functools.lru_cache(maxsize=32)
def tex_dmm_front() -> bytes:
    """Keysight 34461A / Fluke 8846A 6.5-Digit Benchtop Digital Multimeter front panel."""
    w, h = 860, 340
    img = Image.new("RGB", (w, h), (40, 45, 52))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([8, 8, w - 8, h - 8], radius=14, fill=(46, 52, 60), outline=(92, 100, 114), width=4)
    d.rectangle([28, 18, 146, 23], fill=(214, 28, 48))
    d.text((28, 28), "KEYSIGHT", fill=(240, 244, 250), font=_font(21, bold=True))
    d.text(
        (156, 30),
        "34461A   6\u00bd Digit Truevolt Digital Multimeter",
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


@functools.lru_cache(maxsize=32)
def tex_fluke_dmm_front() -> bytes:
    """Fluke 87V industrial handheld True-RMS multimeter front face (LCD, keys, rotary dial & jacks)."""
    w, h = 420, 860
    img = Image.new("RGB", (w, h), (52, 56, 62))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([14, 14, w - 14, h - 14], radius=28, fill=(58, 62, 70), outline=(36, 40, 46), width=4)
    # Iconic Fluke yellow brand badge top-left.
    d.rectangle([38, 38, 180, 74], fill=(245, 192, 18))
    d.text((48, 42), "FLUKE", fill=(22, 25, 28), font=_font(28, bold=True))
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


@functools.lru_cache(maxsize=32)
def tex_oscilloscope_screen() -> bytes:
    """4-channel mixed-signal oscilloscope display with graticule, real waveforms & CAN/SPI trigger bar."""
    w, h = 768, 480
    img = Image.new("RGB", (w, h), (7, 13, 24))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_rf_spectrum_screen() -> bytes:
    """Rohde & Schwarz FSVA / Keysight EXA RF spectrum analyzer screen with carrier peak & markers."""
    w, h = 768, 480
    img = Image.new("RGB", (w, h), (7, 12, 22))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_raspberry_pi_pcb() -> bytes:
    """Raspberry Pi 5/4B high-density green PCB top surface with copper traces, GPIO labels & silkscreen."""
    w, h = 640, 420
    img = Image.new("RGB", (w, h), (22, 118, 56))
    d = ImageDraw.Draw(img)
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
    d.text((70, 276), "Raspberry Pi 5", fill=(242, 250, 244), font=_font(24, bold=True))
    d.text((70, 306), "8GB  LPDDR4X   PCIe 2.0", fill=(208, 234, 218), font=_font(15, bold=True))
    d.text((84, 382), "PWR IN 5V   HDMI0   HDMI1   CAM/DISP", fill=(228, 244, 234), font=_font(14, bold=True))
    for px in range(120, 420, 34):
        d.ellipse([px, 344, px + 10, 354], fill=(224, 186, 72))
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_stm32_nucleo_pcb() -> bytes:
    """STM32 Nucleo-144 crisp white solder-mask evaluation board silkscreen & trace pattern."""
    w, h = 480, 760
    img = Image.new("RGB", (w, h), (238, 241, 244))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([8, 8, w - 8, h - 8], radius=16, outline=(188, 194, 202), width=3)
    # Subtle light-grey PCB trace routing under white solder mask.
    for i in range(14):
        d.line([62 + i * 26, 210, 62 + i * 26, 680], fill=(222, 226, 232), width=2)
    # Snap-off ST-LINK/V3E upper section with perforation line.
    d.line([16, 202, w - 16, 202], fill=(135, 142, 152), width=3)
    for px in range(32, w - 24, 24):
        d.ellipse([px, 197, px + 10, 207], fill=(170, 176, 184))
    d.rectangle([28, 28, 108, 72], fill=(16, 68, 152))
    d.text((40, 36), "ST", fill=(248, 250, 252), font=_font(28, bold=True))
    d.text((126, 36), "ST-LINK/V3E", fill=(32, 42, 56), font=_font(24, bold=True))
    d.text((126, 68), "MB1364  SWD / VCP", fill=(95, 104, 118), font=_font(15, bold=True))
    # Main MCU section silkscreen (centered cleanly in open white PCB zone between Morpho headers).
    d.text((132, 218), "NUCLEO-H743ZI2", fill=(22, 54, 128), font=_font(22, bold=True))
    d.text((146, 246), "STM32H7  ·  480MHz", fill=(82, 92, 106), font=_font(15, bold=True))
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


@functools.lru_cache(maxsize=32)
def tex_eval_board_pcb() -> bytes:
    """Automotive SoC / ECU evaluation board (NXP S32G / AURIX style) green multi-layer PCB texture."""
    w, h = 640, 480
    img = Image.new("RGB", (w, h), (16, 98, 52))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_eval_board_oled() -> bytes:
    """High-contrast diagnostic OLED screen for embedded dev kit."""
    w, h = 320, 200
    img = Image.new("RGB", (w, h), (6, 12, 22))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w, 34], fill=(18, 52, 86))
    d.text((14, 8), "SOC-EVB  AUTOSAR OS", fill=(115, 228, 250), font=_font(16, bold=True))
    d.text((14, 48), "CPU: 400 MHz  38.4C", fill=(72, 238, 145), font=_font(18, bold=True, mono=True))
    d.text((14, 84), "CAN0: 5Mbps   OK", fill=(250, 208, 65), font=_font(18, bold=True, mono=True))
    d.text((14, 120), "ETH0: 1000T1  UP", fill=(78, 218, 248), font=_font(18, bold=True, mono=True))
    d.text((14, 156), "VDD: 3.30V   1.12A", fill=(215, 230, 242), font=_font(17, bold=True, mono=True))
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_ecu_dut_top() -> bytes:
    """Die-cast automotive ECU / ADAS domain controller top nameplate & data-matrix label."""
    w, h = 640, 420
    img = Image.new("RGB", (w, h), (168, 174, 182))
    d = ImageDraw.Draw(img)
    # Brushed cast-aluminum subtle texture lines.
    for y in range(0, h, 6):
        d.line([0, y, w, y], fill=(160, 166, 174), width=2)
    # Industrial white/dark asset nameplate sticker centered on lid.
    d.rounded_rectangle([54, 46, w - 54, h - 46], radius=14, fill=(242, 244, 246), outline=(56, 62, 72), width=4)
    d.rectangle([58, 50, w - 58, 114], fill=(28, 42, 64))
    d.text((80, 66), "AUTOMOTIVE ECU  ·  ADAS DOMAIN CTRL", fill=(245, 248, 252), font=_font(22, bold=True))
    d.text((80, 134), "P/N: 0 261 S20 842   ·   HW Rev 3.2", fill=(32, 38, 46), font=_font(20, bold=True, mono=True))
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


@functools.lru_cache(maxsize=32)
def tex_switch_front() -> bytes:
    """Cisco Catalyst / Netgear 1U 24-Port Managed Ethernet + 4xSFP+ Switch faceplate."""
    w, h = 960, 108
    img = Image.new("RGB", (w, h), (96, 106, 118))
    d = ImageDraw.Draw(img)
    d.rectangle([3, 3, w - 4, h - 4], outline=(142, 152, 166), width=3)
    d.rectangle([10, 10, 134, 96], fill=(18, 30, 48), outline=(56, 98, 146), width=2)
    d.text((18, 18), "CATALYST", fill=(92, 212, 252), font=_font(18, bold=True))
    d.text((18, 44), "9200L · 24G", fill=(230, 238, 246), font=_font(13, bold=True))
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


@functools.lru_cache(maxsize=32)
def tex_soldering_front() -> bytes:
    """Weller WT / Quick ESD digital dual soldering & hot-air rework station faceplate."""
    w, h = 640, 400
    img = Image.new("RGB", (w, h), (26, 52, 74))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([8, 8, w - 8, h - 8], radius=16, fill=(22, 46, 68), outline=(72, 108, 138), width=4)
    d.text((34, 22), "Weller", fill=(242, 248, 252), font=_font(30, bold=True))
    d.text((168, 30), "WT2M  ESD Digital Rework Station", fill=(168, 206, 232), font=_font(18, bold=True))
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


@functools.lru_cache(maxsize=32)
def tex_hil_screen() -> bytes:
    """dSPACE SCALEXIO / NI HIL real-time simulator live telemetry monitor screen."""
    w, h = 768, 420
    img = Image.new("RGB", (w, h), (10, 18, 30))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w, 34], fill=(20, 40, 66))
    d.text(
        (16, 8),
        "HIL REAL-TIME SIMULATOR  ·  SCALEXIO ControlDesk  ·  1.0 kHz",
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


@functools.lru_cache(maxsize=32)
def tex_hil_patch_panel() -> bytes:
    """HIL Fault-Injection Unit (FIU) & ECU Breakout Patch Panel silkscreen."""
    w, h = 768, 320
    img = Image.new("RGB", (w, h), (22, 42, 68))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_thermal_controller() -> bytes:
    """ESPEC / Weiss Technik environmental chamber PID touchscreen controller."""
    w, h = 480, 280
    img = Image.new("RGB", (w, h), (14, 22, 34))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_ups_lcd() -> bytes:
    """APC Smart-UPS 3000VA backlit blue LCD telemetry screen."""
    w, h = 420, 240
    img = Image.new("RGB", (w, h), (16, 62, 118))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(112, 186, 242), width=3)
    d.rectangle([8, 8, w - 8, 48], fill=(12, 46, 92))
    d.text((18, 16), "ONLINE  ·  Smart-UPS 3000VA", fill=(224, 242, 255), font=_font(19, bold=True))
    d.text((20, 62), "OUT: 230V  50.0Hz", fill=(238, 248, 255), font=_font(24, bold=True, mono=True))
    d.text((20, 102), "LOAD: 48%  1.44kW", fill=(135, 246, 185), font=_font(24, bold=True, mono=True))
    d.text((20, 142), "BATT: 100%  42min", fill=(252, 226, 95), font=_font(24, bold=True, mono=True))
    # Load bar graph.
    d.rectangle([20, 186, w - 20, 214], fill=(10, 38, 76), outline=(118, 188, 242), width=2)
    for i in range(6):
        d.rectangle([26 + i * 32, 192, 52 + i * 32, 208], fill=(92, 240, 162))
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_safety_placard() -> bytes:
    """Flammable Safety Cabinet red-and-white industrial hazard warning placard."""
    w, h = 512, 220
    img = Image.new("RGB", (w, h), (242, 244, 246))
    d = ImageDraw.Draw(img)
    d.rectangle([8, 8, w - 8, h - 8], fill=(246, 246, 246), outline=(196, 20, 28), width=10)
    d.rectangle([20, 20, w - 20, 118], fill=(196, 20, 28))
    d.text((88, 36), "FLAMMABLE", fill=(252, 252, 252), font=_font(54, bold=True))
    d.text((76, 138), "KEEP FIRE AWAY", fill=(196, 20, 28), font=_font(40, bold=True))
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_fume_hood_monitor() -> bytes:
    """Laboratory fume hood digital face-velocity airflow safety monitor."""
    w, h = 420, 160
    img = Image.new("RGB", (w, h), (24, 30, 38))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([6, 6, w - 6, h - 6], radius=10, fill=(28, 36, 46), outline=(74, 88, 104), width=3)
    d.text((22, 18), "AIRFLOW MONITOR · SASH OK", fill=(176, 202, 226), font=_font(17, bold=True))
    d.rounded_rectangle([22, 52, 258, 136], radius=6, fill=(10, 18, 26), outline=(48, 72, 92), width=2)
    d.text((34, 68), "0.52 m/s", fill=(62, 236, 134), font=_font(40, bold=True, mono=True))
    d.ellipse([292, 60, 344, 112], fill=(42, 218, 112), outline=(140, 245, 180), width=3)
    d.text((294, 118), "SAFE", fill=(92, 236, 148), font=_font(16, bold=True))
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_monitor_screen() -> bytes:
    """Realistic dark automotive embedded IDE & CANoe/telemetry dashboard screen for lab monitors."""
    w, h = 768, 440
    img = Image.new("RGB", (w, h), (13, 20, 32))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w, 28], fill=(20, 32, 50))
    d.text(
        (14, 6),
        "TRACE32 / CANoe  ·  ECU Bench Telemetry  ·  1000BASE-T1",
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


@functools.lru_cache(maxsize=32)
def tex_workstation_front() -> bytes:
    """Modern Dell Precision / Lenovo ThinkStation style honeycomb-mesh front bezel."""
    w, h = 256, 512
    img = Image.new("RGB", (w, h), (22, 25, 30))
    d = ImageDraw.Draw(img)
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


def tex_embedded_badge(title: str, subtitle: str) -> bytes:
    """Unbranded panel legend with a bundled Pillow font for deterministic builds."""
    badge = Image.new("RGB", (360, 132), (21, 32, 42))
    draw = ImageDraw.Draw(badge)
    draw.rectangle((0, 0, 12, 131), fill=(72, 203, 203))
    draw.text((27, 23), title, font=ImageFont.load_default(size=29), fill=(235, 243, 249))
    draw.text((28, 79), subtitle, font=ImageFont.load_default(size=20), fill=(164, 199, 211))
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


@functools.lru_cache(maxsize=32)
def tex_thermal_preview() -> bytes:
    """High-DPI illustrative ironbow thermal PCB heatmap with hotspot crosshair and scale bar."""
    w, h = 320, 240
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
    d = ImageDraw.Draw(image)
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


@functools.lru_cache(maxsize=32)
def tex_vn1640a_top() -> bytes:
    """Vector VN1640A white top faceplate matching VN1630A design language with 5 labeled LEDs."""
    w, h = 640, 560
    img = Image.new("RGB", (w, h), (242, 244, 246))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(205, 210, 216), width=4)
    _draw_vector_logo(d, 56, 40, scale=1.05)
    d.rectangle([48, 128, w - 48, 228], fill=(122, 126, 132))
    d.text((70, 145), "VN1640A", fill=(250, 251, 252), font=_font(60, bold=True))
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


@functools.lru_cache(maxsize=32)
def tex_vn1640a_front() -> bytes:
    """Vector VN1640A matte-black front plate labeling the 4 single-channel DB9 connectors."""
    w, h = 640, 240
    img = Image.new("RGB", (w, h), (22, 25, 30))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(22, bold=True)
    _draw_centered_text(d, 192, 10, "CH1", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 448, 10, "CH2", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 192, 206, "CH3", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 448, 206, "CH4", fill=(232, 236, 240), font=f)
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_vn1640a_rear() -> bytes:
    """Vector VN1640A matte-black rear plate labeling USB host and Sync port."""
    w, h = 640, 240
    img = Image.new("RGB", (w, h), (22, 25, 30))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(24, bold=True)
    _draw_centered_text(d, 195, 22, "USB", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 445, 22, "Sync", fill=(232, 236, 240), font=f)
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_vn5610a_top() -> bytes:
    """Vector VN5610A white top faceplate matching the VN5000 Ethernet family aesthetic."""
    w, h = 640, 580
    img = Image.new("RGB", (w, h), (242, 244, 246))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(205, 210, 216), width=4)
    _draw_vector_logo(d, 56, 38, scale=1.05)
    d.rectangle([44, 126, w - 44, 294], fill=(196, 16, 46))
    d.text((74, 150), "VN5610A", fill=(252, 252, 253), font=_font(62, bold=True))
    d.text((74, 232), "Ethernet/CAN Interface", fill=(246, 238, 240), font=_font(30, bold=False))
    specs = ("100BASE-T1 (BroadR-Reach\u00ae)", "100BASE-TX  ·  1000BASE-T", "2 x CAN / CAN FD  ·  DoIP IO")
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


@functools.lru_cache(maxsize=32)
def tex_vn5610a_front() -> bytes:
    """Vector VN5610A matte-black Ethernet front plate (ETH 1, 100BASE-T1 DB9, ETH 2)."""
    w, h = 640, 210
    img = Image.new("RGB", (w, h), (22, 25, 30))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(22, bold=True)
    _draw_centered_text(d, 128, 18, "ETH 1", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 320, 18, "100BASE-T1", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 512, 18, "ETH 2", fill=(232, 236, 240), font=f)
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_vn5610a_rear() -> bytes:
    """Vector VN5610A matte-black rear plate (USB, CAN 1/2, Sync/Pwr)."""
    w, h = 640, 210
    img = Image.new("RGB", (w, h), (22, 25, 30))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(22, bold=True)
    _draw_centered_text(d, 132, 18, "USB", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 320, 18, "CAN 1/2", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 508, 18, "Sync/Pwr", fill=(232, 236, 240), font=f)
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_vn7640_top() -> bytes:
    """Vector VN7640 white top faceplate for FlexRay / CAN FD / LIN multi-bus interface."""
    w, h = 640, 560
    img = Image.new("RGB", (w, h), (242, 244, 246))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(205, 210, 216), width=4)
    _draw_vector_logo(d, 56, 38, scale=1.05)
    d.rectangle([48, 126, w - 48, 224], fill=(122, 126, 132))
    d.text((70, 142), "VN7640", fill=(250, 251, 252), font=_font(60, bold=True))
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


@functools.lru_cache(maxsize=32)
def tex_vn7640_front() -> bytes:
    """Vector VN7640 matte-black bus-side front plate labeling CH1..CH4."""
    w, h = 640, 240
    img = Image.new("RGB", (w, h), (22, 25, 30))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(21, bold=True)
    _draw_centered_text(d, 198, 10, "CH1 / FR", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 442, 10, "CH2", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 198, 206, "CH3", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 442, 206, "CH4", fill=(232, 236, 240), font=f)
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_vn7640_rear() -> bytes:
    """Vector VN7640 matte-black rear plate labeling CH5 DAIO, USB, ETH, Sync and 12V Power."""
    w, h = 640, 240
    img = Image.new("RGB", (w, h), (22, 25, 30))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(19, bold=True)
    _draw_centered_text(d, 152, 12, "USB", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 152, 206, "CH5 DAIO", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 354, 18, "ETH Host", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 524, 12, "Sync", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 524, 206, "12V Pwr", fill=(232, 236, 240), font=f)
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_vn4610_top() -> bytes:
    """Vector VN4610 white top faceplate for 802.11p V2X / GNSS / CAN FD interface."""
    w, h = 640, 680
    img = Image.new("RGB", (w, h), (242, 244, 246))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(205, 210, 216), width=4)
    _draw_vector_logo(d, 56, 44, scale=1.08)
    d.rectangle([48, 138, w - 48, 242], fill=(122, 126, 132))
    d.text((70, 156), "VN4610", fill=(250, 251, 252), font=_font(62, bold=True))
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


@functools.lru_cache(maxsize=32)
def tex_vn4610_front() -> bytes:
    """Vector VN4610 matte-black front plate labeling RF1, RF2, GNSS SMA jacks & CAN 1/2."""
    w, h = 640, 240
    img = Image.new("RGB", (w, h), (22, 25, 30))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(20, bold=True)
    _draw_centered_text(d, 110, 28, "RF 1", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 212, 28, "RF 2", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 314, 28, "GNSS", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 488, 10, "CAN 1", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 488, 206, "CAN 2", fill=(232, 236, 240), font=f)
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_vn4610_rear() -> bytes:
    """Vector VN4610 matte-black rear plate labeling DAIO, USB, ETH and Sync/Pwr."""
    w, h = 640, 240
    img = Image.new("RGB", (w, h), (22, 25, 30))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(19, bold=True)
    _draw_centered_text(d, 152, 12, "USB", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 152, 206, "DAIO", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 362, 18, "ETH", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 524, 18, "Sync/Pwr", fill=(232, 236, 240), font=f)
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_vn8914_top() -> bytes:
    """Vector VN8914 white top faceplate seated forward of the extruded heatsink fins."""
    w, h = 720, 340
    img = Image.new("RGB", (w, h), (242, 244, 246))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(205, 210, 216), width=4)
    _draw_vector_logo(d, 44, 24, scale=0.96)
    d.text((430, 34), "RT MODULAR BASE", fill=(102, 108, 118), font=_font(20, bold=True))
    d.rectangle([40, 96, 310, 178], fill=(122, 126, 132))
    d.text((62, 110), "VN8914", fill=(250, 251, 252), font=_font(48, bold=True))
    d.rectangle([310, 96, w - 40, 178], fill=(196, 16, 46))
    d.text((330, 114), "VN8970 Plug-In", fill=(252, 252, 253), font=_font(32, bold=True))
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


@functools.lru_cache(maxsize=32)
def tex_vn8914_front() -> bytes:
    """Vector VN8914 two-zone front plate: upper brushed VN8970 plug-in blade + lower operator keypad."""
    w, h = 760, 260
    img = Image.new("RGB", (w, h), (22, 25, 30))
    d = ImageDraw.Draw(img)
    # Upper brushed aluminum plug-in module fascia
    d.rectangle([8, 8, w - 9, 160], fill=(196, 202, 210), outline=(92, 98, 108), width=3)
    d.rectangle([10, 10, w - 11, 22], fill=(196, 16, 46))
    f_ch = _font(19, bold=True)
    for i, lbl in enumerate(("CH1", "CH2", "CH3", "CH4", "CH5")):
        _draw_centered_text(d, 112 + i * 134, 28, lbl, fill=(32, 36, 44), font=f_ch)
    d.text((22, 134), "VN8970 PLUG-IN MODULE", fill=(52, 58, 68), font=_font(14, bold=True))
    # Lower matte-black operator keypad & status LED legends
    d.rectangle([8, 168, w - 9, h - 9], fill=(24, 28, 34), outline=(50, 56, 66), width=2)
    f_btn = _font(14, bold=True)
    for i, lbl in enumerate(("START", "STOP", "TRIG", "F1")):
        _draw_centered_text(d, 108 + i * 96, 228, lbl, fill=(210, 216, 224), font=f_btn)
    for i, lbl in enumerate(("PWR", "RUN", "LOG", "SYNC")):
        _draw_centered_text(d, 512 + i * 58, 228, lbl, fill=(195, 202, 212), font=f_btn)
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_vn8914_rear() -> bytes:
    """Vector VN8914 matte-black rear host/power plate."""
    w, h = 760, 260
    img = Image.new("RGB", (w, h), (22, 25, 30))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(18, bold=True)
    _draw_centered_text(d, 118, 24, "ETH 1", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 220, 24, "ETH 2", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 412, 24, "USB DEV", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 412, 218, "USB HOST 1-3", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 594, 24, "SYNC", fill=(232, 236, 240), font=f)
    _draw_centered_text(d, 676, 24, "12V PWR", fill=(232, 236, 240), font=f)
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_vn5650_top() -> bytes:
    """Vector VN5650 flagship multi-channel Automotive Ethernet white top faceplate."""
    w, h = 840, 680
    img = Image.new("RGB", (w, h), (242, 244, 246))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(205, 210, 216), width=5)
    _draw_vector_logo(d, 60, 40, scale=1.22)
    d.rectangle([48, 136, w - 48, 308], fill=(196, 16, 46))
    d.text((80, 158), "VN5650", fill=(252, 252, 253), font=_font(68, bold=True))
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


@functools.lru_cache(maxsize=32)
def tex_vn5650_front() -> bytes:
    """Vector VN5650 matte-black front plate labeling 12 Ethernet channels + 2 CAN FD ports."""
    w, h = 840, 160
    img = Image.new("RGB", (w, h), (22, 25, 30))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(42, 46, 54), width=3)
    f = _font(17, bold=True)
    for i in range(6):
        _draw_centered_text(d, 96 + i * 94, 12, f"ETH {i + 1}", fill=(228, 232, 238), font=f)
        _draw_centered_text(d, 96 + i * 94, 130, f"ETH {i + 7}", fill=(228, 232, 238), font=f)
    _draw_centered_text(d, 718, 12, "CAN 1", fill=(228, 232, 238), font=f)
    _draw_centered_text(d, 718, 130, "CAN 2", fill=(228, 232, 238), font=f)
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_vn5650_rear() -> bytes:
    """Vector VN5650 matte-black rear host plate labeling 10G Host, SFP+, USB-C, Sync & 12V Power."""
    w, h = 840, 160
    img = Image.new("RGB", (w, h), (22, 25, 30))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_smu_front() -> bytes:
    """Keithley 2450-style SourceMeter SMU front panel with live touchscreen readouts & I-V sweep."""
    w, h = 760, 310
    img = Image.new("RGB", (w, h), (32, 36, 44))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_rf_shield_box_front() -> bytes:
    """Industrial Rohde & Schwarz style RF shielded fixture nameplate."""
    w, h = 520, 180
    img = Image.new("RGB", (w, h), (28, 34, 42))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(112, 124, 140), width=3)
    d.rectangle([4, 4, 20, h - 5], fill=(38, 148, 214))
    d.text((38, 22), "RF SHIELDED TEST BOX", fill=(240, 245, 250), font=_font(30, bold=True))
    d.text((38, 66), "100 MHz – 12 GHz   ·   > 85 dB ISOLATION", fill=(120, 205, 245), font=_font(19, bold=True))
    d.line([(38, 104), (w - 28, 104)], fill=(70, 80, 94), width=2)
    d.text((38, 118), "50 OHM RF FEEDTHROUGH  ·  ESD SAFE CHAMBER", fill=(185, 196, 210), font=_font(15, bold=True))
    d.text((38, 144), "CLOSE DRAWER & ENGAGE CAM LOCK BEFORE TX", fill=(242, 188, 68), font=_font(13, bold=True))
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_rf_shield_box_rear() -> bytes:
    """Rear bulkhead feedthrough silkscreen for RF shielded test box."""
    w, h = 640, 240
    img = Image.new("RGB", (w, h), (26, 30, 36))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_dry_cabinet_controller() -> bytes:
    """Glowing digital RH% / temperature controller display for ESD dry cabinet."""
    w, h = 480, 140
    img = Image.new("RGB", (w, h), (14, 18, 24))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_usb_can_fd_top() -> bytes:
    """Compact metallic-blue & silver top faceplate for USB-to-CAN FD bus interface."""
    w, h = 480, 280
    img = Image.new("RGB", (w, h), (24, 52, 92))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([6, 6, w - 7, h - 7], radius=14, fill=(24, 52, 92), outline=(140, 178, 224), width=3)
    d.rectangle([16, 18, w - 16, 112], fill=(235, 240, 246))
    d.text((32, 26), "USB-CAN FD", fill=(18, 42, 78), font=_font(42, bold=True))
    d.text((32, 80), "ISO 11898-2  ·  UP TO 12 Mbit/s", fill=(64, 86, 116), font=_font(18, bold=True))
    d.text((30, 134), "GALVANICALLY ISOLATED BUS INTERFACE", fill=(185, 218, 248), font=_font(16, bold=True))
    d.text((30, 166), "DB9:  2=CAN-L   7=CAN-H   3=GND", fill=(150, 188, 222), font=_font(15, bold=True, mono=True))
    for lx, lbl, col in ((120, "PWR", (48, 225, 120)), (240, "CAN", (48, 225, 120)), (360, "ERR", (245, 175, 40))):
        _draw_led_ring(d, lx, 220, col, lbl, radius=9, label_y_offset=14, font_size=15, label_fill=(220, 232, 246))
    return _to_png(img)


@functools.lru_cache(maxsize=32)
def tex_ble_devkit_pcb() -> bytes:
    """High-DPI royal-blue PCB silkscreen for Bluetooth LE radio evaluation kit."""
    w, h = 560, 360
    img = Image.new("RGB", (w, h), (16, 54, 118))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_current_profiler_pcb() -> bytes:
    """High-DPI dark-emerald PCB silkscreen for embedded current profiler (PPK2-style)."""
    w, h = 520, 340
    img = Image.new("RGB", (w, h), (14, 78, 42))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_industrial_usb_hub_top() -> bytes:
    """Crisp matte-anodized industrial top plate for 7-port metal USB hub."""
    w, h = 640, 260
    img = Image.new("RGB", (w, h), (24, 28, 34))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_differential_probe_top() -> bytes:
    """Active high-voltage differential probe top silkscreen with polarity & range markings."""
    w, h = 360, 440
    img = Image.new("RGB", (w, h), (26, 30, 36))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_pcb_holder_board() -> bytes:
    """High-DPI populated DUT PCB silkscreen mounted inside the PCB assembly holder."""
    w, h = 560, 320
    img = Image.new("RGB", (w, h), (16, 94, 44))
    d = ImageDraw.Draw(img)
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
    d.text((208, 76), "U1 ARM-M7", fill=(236, 244, 238), font=_font(15, bold=True))
    for i in range(6):
        tx = 82 + i * 74
        d.ellipse([tx - 6, 268, tx + 6, 280], fill=(218, 182, 68), outline=(140, 112, 34), width=1)
        d.text((tx - 12, 284), f"TP{i + 1}", fill=(230, 240, 232), font=_font(12, bold=True))
    d.text((356, 30), "DUT BOARD REV 2.4", fill=(236, 244, 238), font=_font(16, bold=True))
    d.text((356, 54), "CAN / SPI / JTAG", fill=(176, 228, 188), font=_font(14, bold=True))
    return _to_png(img)


# --- New lab hardware, instrument & IT 3D model textures ---------------------------------------------------


@functools.lru_cache(maxsize=32)
def tex_breakout_box_top() -> bytes:
    """Brushed-aluminum 32-channel automotive ECU harness breakout box panel."""
    w, h = 760, 420
    img = Image.new("RGB", (w, h), (212, 218, 226))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_ac_source_front() -> bytes:
    """4U programmable AC/DC power source front panel with OLED telemetry and output legends."""
    w, h = 840, 340
    img = Image.new("RGB", (w, h), (26, 30, 38))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_vna_screen() -> bytes:
    """High-DPI RF Vector Network Analyzer dual display: Smith Chart + S11/S21 log magnitude."""
    w, h = 680, 420
    img = Image.new("RGB", (w, h), (10, 14, 22))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_hot_air_front() -> bytes:
    """Digital hot-air SMD rework station front panel with temp & airflow readouts."""
    w, h = 520, 220
    img = Image.new("RGB", (w, h), (24, 28, 36))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_bms_simulator_front() -> bytes:
    """2U 12-channel EV/BMS battery cell simulator front panel with cell-stack OLED bargraph."""
    w, h = 900, 200
    img = Image.new("RGB", (w, h), (26, 30, 38))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_fume_extractor_panel() -> bytes:
    """Control panel display for benchtop ESD solder fume extractor."""
    w, h = 360, 180
    img = Image.new("RGB", (w, h), (22, 32, 42))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_kvm_screen() -> bytes:
    """17-inch rackmount KVM console dark Linux terminal display."""
    w, h = 640, 420
    img = Image.new("RGB", (w, h), (14, 18, 24))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w - 1, 32], fill=(28, 38, 54))
    d.text(
        (14, 7),
        "KVM CONSOLE  ·  PORT 03: lab-hil-node-01  (1920x1080)",
        fill=(214, 228, 246),
        font=_font(14, bold=True),
    )
    f_term = _font(15, bold=False, mono=True)
    lines = (
        ("Ubuntu 24.04.2 LTS lab-hil-node-01 tty1", (210, 222, 236)),
        ("", (0, 0, 0)),
        ("[  OK  ] Started LabMango Telemetry Agent.", (72, 232, 138)),
        ("[  OK  ] Mounted /srv/hil-captures (NVMe RAID-1).", (72, 232, 138)),
        ("[  OK  ] Reached target CANoe Real-Time Bridge.", (72, 232, 138)),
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


@functools.lru_cache(maxsize=32)
def tex_edge_gateway_front() -> bytes:
    """Fanless rugged industrial edge PC & DIN gateway front silkscreen."""
    w, h = 680, 200
    img = Image.new("RGB", (w, h), (22, 26, 32))
    d = ImageDraw.Draw(img)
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


@functools.lru_cache(maxsize=32)
def tex_lidar_radar_label() -> bytes:
    """ADAS LiDAR & 77 GHz mmWave radar sensor DUT calibration baseplate label."""
    w, h = 420, 220
    img = Image.new("RGB", (w, h), (26, 30, 38))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, w - 5, h - 5], outline=(84, 96, 112), width=3)
    d.rectangle([4, 4, w - 5, 42], fill=(20, 96, 152))
    d.text((18, 11), "ADAS SENSOR DUT RIG", fill=(242, 248, 254), font=_font(20, bold=True))
    d.text((18, 60), "LiDAR: 128-CH · 905 nm CLASS 1", fill=(86, 226, 252), font=_font(16, bold=True))
    d.text((18, 92), "RADAR: 77 GHz 4D mmWave", fill=(246, 204, 72), font=_font(16, bold=True))
    d.line([(18, 128), (w - 18, 128)], fill=(66, 76, 90), width=2)
    d.text((18, 142), "1000BASE-T1  ·  FAKRA  ·  PTP SYNC", fill=(192, 204, 218), font=_font(15, bold=True))
    d.text((18, 176), "BORESIGHT CALIBRATED  ±0.05°", fill=(118, 232, 152), font=_font(14, bold=True))
    return _to_png(img)
