"""Types other features may use from the 5S audit (no ORM, no settings)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True, slots=True)
class FiveSTargetScore:
    """The latest scored 5S audit of a room, station or bench."""

    target_kind: str
    target_id: int
    audit_id: int
    conducted_date: date
    total_pct: int
    band: str


__all__ = ["FiveSTargetScore"]
