"""Guess a station type's kind and rack height from its name.

Used for new station types that do not state a kind, and (as a frozen copy) by migration 0002 to fill
existing rows. The words match the dashboard's older name-based guess, so both agree.
"""

import re

from core.labs.models.resource.location.station import StationKind

KIND_WORDS: tuple[tuple[str, frozenset[str]], ...] = (
    (StationKind.RACK, frozenset({"rack", "racks", "hil", "simulator", "testbench"})),
    (
        StationKind.TABLE,
        frozenset({"table", "desk", "bench", "workbench", "workstation", "fume", "hood", "cart", "trolley", "gantry"}),
    ),
    (
        StationKind.CABINET,
        frozenset({"cabinet", "enclosure", "locker", "flammable", "safety", "drawer", "drawers"}),
    ),
    (StationKind.SHELF, frozenset({"shelf", "shelves", "shelving"})),
)
UNITS_PATTERN = re.compile(r"(\d{1,2})\s*u\b")


def classify_station_type(name: str) -> tuple[str, int | None]:
    """Return ``(kind, default_rack_units)``. Units are read only for racks, e.g. "42U Test Rack" -> 42."""
    label = name.lower()
    tokens = set(re.split(r"[^a-z0-9]+", label))
    kind = next((kind for kind, words in KIND_WORDS if tokens & words), StationKind.GENERIC)
    if kind != StationKind.RACK:
        return str(kind), None
    match = UNITS_PATTERN.search(label)
    units = int(match.group(1)) if match else None
    return str(kind), units if units is not None and 1 <= units <= 60 else None
