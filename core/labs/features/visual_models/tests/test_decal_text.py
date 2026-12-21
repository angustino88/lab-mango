"""Decals are original designs: no vendor, brand or product names are printed on them."""

import ast
import re
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parent.parent

# Vendors, brands, trade names and product codes that once appeared on decals, plus their neighbours in the
# same classes of lab equipment. Matched as whole words, case-insensitively.
BRAND_WORDS = (
    "Vector", "Lauterbach", "Segger", "Keysight", "Saleae", "Fluke", "Rigol", "Toellner", "Weller",
    "Tektronix", "Rohde", "Schwarz", "Yokogawa", "Spirent", "dSPACE", "SCALEXIO", "ControlDesk", "CANoe",
    "TRACE32", "PowerDebug", "J-Link", "ST-LINK", "Nucleo", "STM32", "STMicro", "Raspberry", "APC",
    "Smart-UPS", "Chroma", "Hioki", "ITECH", "Mettler", "Toledo", "Sartorius", "PROFACT", "Brady", "Brother",
    "LPKF", "ProtoMat", "ESPEC", "Weiss", "Teledyne", "LeCroy", "Intrepid", "neoVI", "Dell", "Lenovo",
    "ThinkStation", "Cisco", "Catalyst", "Netgear", "Ubuntu", "Xeon", "Intel", "NXP", "AURIX", "Bosch",
    "Broadcom", "BroadR-Reach", "Trueform", "Truevolt", "National Instruments", "Elma", "Speakon", "Neutrik",
    "Agilent", "Anritsu", "Siglent", "Hameg", "Kikusui", "Chauvet", "Black Box", "Vertiv", "Eaton",
    "Schneider", "Rittal", "Panduit", "Raritan",
)  # fmt: skip
BRAND_PATTERN = re.compile(r"(?<![A-Za-z])(" + "|".join(re.escape(w) for w in BRAND_WORDS) + r")(?![A-Za-z])", re.I)
# Product codes of the instruments the older models were drawn after (VN1630A, VT6051A, PXIe-1085, ...).
PRODUCT_CODE_PATTERN = re.compile(r"\b(VN\d{4}|VT\d{4}|PXIe-\d{4}|DAQ-?970|E4980|WT\d{4}|GSS\d{4}|SMBV|DP8\d\d)")
# Generic terms that contain a brand word.
ALLOWED_PHRASES = re.compile(r"vector (signal|network)", re.I)


def _docstrings(tree: ast.Module) -> set[int]:
    nodes: list[ast.Module | ast.FunctionDef | ast.ClassDef] = [
        tree,
        *(n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef))),
    ]
    return {
        id(n.body[0].value)
        for n in nodes
        if n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)
    }


def _strings(node: ast.AST, skip: set[int]) -> list[str]:
    found = []
    for item in ast.walk(node):
        if id(item) in skip:
            continue
        if isinstance(item, ast.Constant) and isinstance(item.value, str):
            found.append(item.value)
    return found


def _decal_text() -> list[tuple[str, str]]:
    """Every string that can be printed on a decal: textures.py's literals (not its docstrings), and the
    strings that the reference_models package passes to texture functions."""
    textures = ast.parse((PACKAGE / "textures.py").read_text(encoding="utf-8"))
    text = [("textures.py", s) for s in _strings(textures, _docstrings(textures))]
    for path in sorted((PACKAGE / "reference_models").glob("*.py")):
        models = ast.parse(path.read_text(encoding="utf-8"))
        for call in ast.walk(models):
            func = getattr(call, "func", None)
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "textures":
                text += [(f"reference_models/{path.name}: textures.{func.attr}", s) for s in _strings(call, set())]
    return text


def test_the_scan_finds_the_decal_text():
    text = [s for _where, s in _decal_text()]
    assert "EMERGENCY" in text and "Bus interface" in text  # one literal from each file


@pytest.mark.parametrize("word", ["Vector", "VECTOR >", "Keysight 34461A", "neoVI", "VN1630A", "PXIe-1085"])
def test_the_scan_catches_brand_words(word):
    assert BRAND_PATTERN.search(word) or PRODUCT_CODE_PATTERN.search(word)


def test_no_vendor_or_product_names_on_decals():
    offenders = []
    for where, text in _decal_text():
        cleaned = ALLOWED_PHRASES.sub("", text)
        match = BRAND_PATTERN.search(cleaned) or PRODUCT_CODE_PATTERN.search(cleaned)
        if match:
            offenders.append(f"{where}: {match.group(0)!r} in {text!r}")
    assert offenders == []


# --- Library finishes (brief section 7) -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "srgb", "metallic", "roughness"),
    [
        ("powder_graphite", "#2b2f36", 0.3, 0.55),
        ("powder_light_grey", "#c9ccd0", 0.2, 0.6),
        ("powder_white", "#e6e8ea", 0.15, 0.6),
        ("plastic_matte_black", "#1b1d21", 0.0, 0.65),
        ("plastic_matte_grey", "#5a5f66", 0.0, 0.65),
    ],
)
def test_library_finishes_match_the_section_7_palette(name, srgb, metallic, roughness):
    from core.labs.features.visual_models import surface_maps
    from core.labs.features.visual_models.reference_models import MATERIALS

    colour, mat_metallic, mat_roughness, emissive = MATERIALS[name]
    for linear, hex_pair in zip(colour[:3], (srgb[1:3], srgb[3:5], srgb[5:7]), strict=True):
        c = int(hex_pair, 16) / 255
        assert linear == pytest.approx(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4, abs=0.001)
    assert (colour[3], mat_metallic, mat_roughness, emissive) == (1, metallic, roughness, (0, 0, 0))
    assert name in surface_maps.SURFACE_OF_MATERIAL  # the close-up gives it a surface finish


@pytest.mark.parametrize("level", ["room", "detail"])
def test_interface_decals_keep_original_accent_colours(level):
    from io import BytesIO

    from PIL import Image

    from core.labs.features.visual_models import textures

    decals = (
        textures.tex_vn1630a_top,
        textures.tex_vn1640a_top,
        textures.tex_vn4610_top,
        textures.tex_vn5610a_top,
        textures.tex_vn5620_top,
        textures.tex_vn5650_top,
        textures.tex_vn7640_top,
        textures.tex_vn8914_top,
        textures.tex_vn8914_front,
        textures.tex_vt_system_front,
        textures.tex_segger_jlink_top,
    )
    with textures.decal_level(level):
        for decal in decals:
            with Image.open(BytesIO(decal())) as image:
                palette = image.getcolors(maxcolors=65536)
                assert palette is not None, decal.__name__
                colors = {rgb for _, rgb in palette}
                expected = (14, 138, 68) if decal is textures.tex_segger_jlink_top else (196, 16, 46)
                assert expected in colors, decal.__name__
                assert (0, 99, 111) not in colors, decal.__name__
