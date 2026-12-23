"""Read a storey number from the free text of ``Room.floor``, so a building's floors can be stacked in order.

``Room.floor`` is typed by people and imported from workbooks ("3", "3F", "Level 3", "B1", "Ground"). The number is
derived, never stored: 0 is the ground floor, basements are negative. Text that names no storey ("Annex") has no
number and is shown under its own name. Kept free of Django so queries and tests share it.
"""

from __future__ import annotations

import re

_GROUND = frozenset({"g", "gf", "ground", "ground floor", "ground level"})
_BASEMENT = re.compile(r"(?:b|basement)(?: ?level)?[ -]?(\d{1,2})? ?(?:floor|fl|f)?")
_NUMBERED = re.compile(r"(?:floor|level|storey|story|fl|l|f)? ?(-?\d{1,3}) ?(?:st|nd|rd|th)? ?(?:floor|level|fl|f)?")


def floor_number(text: str) -> int | None:
    """The storey ``text`` names, or None when it names none."""
    value = " ".join(re.sub(r"[._]", " ", text.casefold()).split())
    if value in _GROUND:
        return 0
    if match := _BASEMENT.fullmatch(value):
        return -int(match[1] or 1)
    if match := _NUMBERED.fullmatch(value):
        return int(match[1])
    return None


def floor_name(text: str) -> str:
    """One display name per storey: "3", "3F" and "Level 3" are all "Level 3"."""
    number = floor_number(text)
    if number is None:
        return " ".join(text.split()) or "Floor not recorded"
    if number == 0:
        return "Ground floor"
    return f"Level {number}" if number > 0 else f"Basement {-number}"


__all__ = ["floor_name", "floor_number"]
