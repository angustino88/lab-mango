"""The real size of one unit, as every equipment write stores it."""

from typing import Any

from django.core.exceptions import ValidationError

DIMENSION_KEYS = ("length_mm", "width_mm", "height_mm")
MIN_DIMENSION_MM = 1
MAX_DIMENSION_MM = 20_000


def clean_dimensions(value: Any) -> dict[str, float]:
    """Known keys with a size in range; empty values are left out, so ``{}`` clears the size.

    ``length_mm`` is the depth, front to back. Whole numbers are stored as integers.
    """
    if value in (None, ""):
        return {}
    if not isinstance(value, dict):
        raise ValidationError({"dimensions": "Give an object with length_mm, width_mm and height_mm."})
    unknown = sorted(set(value) - set(DIMENSION_KEYS))
    if unknown:
        raise ValidationError({"dimensions": f"Unknown size: {', '.join(map(str, unknown))}."})
    cleaned: dict[str, float] = {}
    for key in DIMENSION_KEYS:
        size = value.get(key)
        if size is None:
            continue
        if isinstance(size, bool) or not isinstance(size, (int, float)):
            raise ValidationError({"dimensions": f"{key} must be a number."})
        if not MIN_DIMENSION_MM <= size <= MAX_DIMENSION_MM:
            raise ValidationError(
                {"dimensions": f"{key} must be between {MIN_DIMENSION_MM} and {MAX_DIMENSION_MM} mm."}
            )
        cleaned[key] = int(size) if float(size).is_integer() else size
    return cleaned


__all__ = ("DIMENSION_KEYS", "MAX_DIMENSION_MM", "MIN_DIMENSION_MM", "clean_dimensions")
