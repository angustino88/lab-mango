"""Pure 5S scoring (spec "Scoring", decision D3): no ORM, computed once at submit and stored."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

MAX_SCORE = 5
CRITICAL_CAP_SCORE = 2


@dataclass(frozen=True, slots=True)
class ScoredAnswer:
    pillar: str
    score: int | None
    not_applicable: bool
    weight: int
    is_critical: bool


@dataclass(frozen=True, slots=True)
class AuditScore:
    pillar_pct: dict[str, int | None]
    total_pct: int
    band: str
    capped_by_critical: bool


def round_half_up(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def pillar_percent(answers: Iterable[ScoredAnswer]) -> int | None:
    """``round(100 x sum(score x weight) / sum(5 x weight))`` over applicable answers; ``None`` if none apply."""
    applicable = [a for a in answers if not a.not_applicable and a.score is not None]
    denominator = sum(MAX_SCORE * a.weight for a in applicable)
    if denominator == 0:
        return None
    numerator = sum(int(a.score or 0) * a.weight for a in applicable)
    return round_half_up(Decimal(100 * numerator) / Decimal(denominator))


def band_for(total_pct: int, *, good_from: int, poor_below: int) -> str:
    if total_pct >= good_from:
        return "good"
    if total_pct >= poor_below:
        return "needs_work"
    return "poor"


def score_audit(
    answers: Iterable[ScoredAnswer], *, pillars: tuple[str, ...], good_from: int, poor_below: int
) -> AuditScore:
    """Pillars weigh equally; a critical check scored at or below 2 caps the band at ``needs_work``."""
    rows = list(answers)
    pillar_pct = {pillar: pillar_percent(a for a in rows if a.pillar == pillar) for pillar in pillars}
    present = [value for value in pillar_pct.values() if value is not None]
    total_pct = round_half_up(Decimal(sum(present)) / Decimal(len(present))) if present else 0
    band = band_for(total_pct, good_from=good_from, poor_below=poor_below)
    capped = any(
        a.is_critical and not a.not_applicable and a.score is not None and a.score <= CRITICAL_CAP_SCORE for a in rows
    )
    capped_by_critical = capped and band == "good"
    if capped_by_critical:
        band = "needs_work"
    return AuditScore(pillar_pct=pillar_pct, total_pct=total_pct, band=band, capped_by_critical=capped_by_critical)


__all__ = ["AuditScore", "ScoredAnswer", "band_for", "pillar_percent", "round_half_up", "score_audit"]
