"""Decode an uploaded photo, read its capture time, and re-encode it to a metadata-free JPEG.

Uses Pillow, with ``pillow-heif`` for iPhone HEIC/HEIF photos (spec question Q4, approved 2026-12-22). HEIC can be
switched off with ``FIVE_S_ACCEPT_HEIF = False``; such files are then refused with a hint to set the iPhone camera
to "Most Compatible".
"""

from __future__ import annotations

import hashlib
import io
import struct
import warnings
import zlib
from dataclasses import dataclass
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from typing import IO
from zoneinfo import ZoneInfo

from PIL import Image, ImageOps, UnidentifiedImageError

from core.labs.features.five_s_audit.exceptions import (
    InvalidPhotoError,
    PhotoTooLargeError,
    UnsupportedPhotoTypeError,
)

MAX_PIXELS = 64_000_000
LONG_EDGE_PX = 2560
JPEG_QUALITY = 85
MIN_CAPTURE_YEAR = 1990
_FORMATS = {"JPEG": "jpeg", "MPO": "jpeg", "PNG": "png", "WEBP": "webp", "HEIF": "heif"}
_HEIF_BRANDS = (b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"avif")
_EXIF_IFD = 0x8769
_DATETIME_ORIGINAL = 36867
_OFFSET_TIME_ORIGINAL = 36881
HEIF_HINT = (
    "HEIC photos are not accepted here. On the iPhone, set Settings > Camera > Formats to Most Compatible, "
    "or export the photos as JPEG."
)
_heif_registered = False


def _register_heif() -> None:
    """Teach Pillow to open HEIC/HEIF (once per process)."""
    global _heif_registered
    if not _heif_registered:
        from pillow_heif import register_heif_opener

        register_heif_opener()
        _heif_registered = True


@dataclass(frozen=True, slots=True)
class ProcessedPhoto:
    content: bytes
    width: int
    height: int
    original_format: str
    original_sha256: str
    sha256: str
    exif_taken_at: datetime | None


def _looks_like_heif(head: bytes) -> bool:
    return len(head) >= 12 and head[4:8] == b"ftyp" and head[8:12] in _HEIF_BRANDS


def _parse_offset(raw: object) -> dt_timezone | None:
    text = str(raw or "").strip()
    if len(text) != 6 or text[0] not in "+-" or text[3] != ":":
        return None
    try:
        hours, minutes = int(text[1:3]), int(text[4:6])
    except ValueError:
        return None
    delta = timedelta(hours=hours, minutes=minutes)
    return dt_timezone(delta if text[0] == "+" else -delta)


def read_exif_taken_at(image: Image.Image, *, default_tz: str) -> datetime | None:
    """``DateTimeOriginal`` with ``OffsetTimeOriginal`` when present, else in the lab's time zone."""
    try:
        exif_ifd = image.getexif().get_ifd(_EXIF_IFD)
    except KeyError, ValueError, TypeError, OSError, SyntaxError:
        return None  # a damaged EXIF block only loses the capture time
    raw = exif_ifd.get(_DATETIME_ORIGINAL)
    if not raw:
        return None
    try:
        naive = datetime.strptime(str(raw).strip("\x00 ").strip(), "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None
    if naive.year < MIN_CAPTURE_YEAR:
        return None  # a camera clock that was never set
    tz = _parse_offset(exif_ifd.get(_OFFSET_TIME_ORIGINAL)) or ZoneInfo(default_tz)
    return naive.replace(tzinfo=tz)


def process_photo(upload: IO[bytes], *, max_bytes: int, default_tz: str, accept_heif: bool = True) -> ProcessedPhoto:
    """Validate type and size, then return a re-encoded JPEG (orientation applied, metadata and GPS dropped)."""
    raw = upload.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise PhotoTooLargeError(f"The photo is larger than {max_bytes // (1024 * 1024)} MB.")
    if _looks_like_heif(raw[:16]):
        if not accept_heif:
            raise UnsupportedPhotoTypeError(HEIF_HINT)
        _register_heif()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image: Image.Image = Image.open(io.BytesIO(raw))
            if image.format not in _FORMATS:
                raise UnsupportedPhotoTypeError()
            if image.width * image.height > MAX_PIXELS:
                raise InvalidPhotoError("The photo has too many pixels (more than 64 megapixels).")
            original_format = _FORMATS[image.format]
            image.load()  # before the EXIF, which decodes a PNG itself and would hide its damage
            taken_at = read_exif_taken_at(image, default_tz=default_tz)
    except UnidentifiedImageError as exc:
        raise UnsupportedPhotoTypeError() from exc
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise InvalidPhotoError("The photo has too many pixels.") from exc
    except (OSError, SyntaxError, ValueError, struct.error, zlib.error) as exc:
        raise InvalidPhotoError() from exc  # what Pillow raises for a damaged file depends on the format
    image = ImageOps.exif_transpose(image) or image
    if image.mode.startswith("I"):
        # 16-bit greyscale: scale to 8 bits, since converting clips everything above 255 to white.
        image = image.convert("I").point(lambda value: value / 257).convert("L")
    if image.mode not in ("RGB", "L"):
        background = Image.new("RGB", image.size, (255, 255, 255))
        rgba = image.convert("RGBA")
        background.paste(rgba, mask=rgba.getchannel("A"))
        image = background
    elif image.mode == "L":
        image = image.convert("RGB")
    image.thumbnail((LONG_EDGE_PX, LONG_EDGE_PX), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    content = buffer.getvalue()
    return ProcessedPhoto(
        content=content,
        width=image.width,
        height=image.height,
        original_format=original_format,
        original_sha256=hashlib.sha256(raw).hexdigest(),
        sha256=hashlib.sha256(content).hexdigest(),
        exif_taken_at=taken_at,
    )


__all__ = ["HEIF_HINT", "ProcessedPhoto", "process_photo", "read_exif_taken_at"]
