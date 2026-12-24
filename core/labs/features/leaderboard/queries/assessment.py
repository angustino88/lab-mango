"""KPI assessment of one member or one bench: scorecard against targets, rating, strengths, development areas.

Read-only and derived from the leaderboard rows (``selectors``) and the shared scorecard (``scorecard``), so
the assessment score is the score on the board. The previous period is the equal-length window just before
the requested one.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from django.contrib.auth import get_user_model
from django.db import models

from core.labs.models import Bench

from ..exceptions import LeaderboardValidationError, ResourceNotFoundError
from .scorecard import (
    BENCH_KPIS,
    MEMBER_KPIS,
    AssessmentKpi,
    KpiDefinition,
    KpiStatus,
    has_bench_evidence,
    has_member_evidence,
    score,
)
from .selectors import compute_leaderboard_lab, compute_leaderboard_persona


class AssessmentRating(models.TextChoices):
    EXCEEDS = "exceeds", "Exceeds expectations"
    MEETS = "meets", "Meets expectations"
    PARTIALLY_MEETS = "partially_meets", "Partially meets expectations"
    BELOW = "below", "Below expectations"
    INSUFFICIENT_DATA = "insufficient_data", "Insufficient data"


K = AssessmentKpi


def _pct(value: float) -> str:
    return f"{round(value * 100)}%"


def _h(value: float | None) -> str:
    return f"{round(value or 0, 1):g} h"


def _hours(minutes: float | None) -> str:
    return _h((minutes or 0) / 60)


# What a met KPI says about the subject, and what a missed one says plus the recommended action.
def _strength(kpi: str, v: float, row: dict[str, Any]) -> str:
    return {
        K.BOOKING_ATTENDANCE: f"Reliable attendance: {row.get('attended_bookings', 0)} of "
        f"{row.get('resolved_bookings', 0)} finished bookings used ({_pct(v)}).",
        K.BOOKING_UTILIZATION_RATE: f"Books the right length: sessions covered {_pct(v)} of booked time.",
        K.RELEASE_RATE: f"Releases the bench when done: {_h(row.get('released_hours'))} released early ({_pct(v)}).",
        K.SESSION_HOURS: f"Regular lab use: {_h(v)} of sessions against a target of {_h(row.get('session_hours_target'))}.",
        K.AVAILABILITY: f"Dependable: in service {_pct(v)} of the period.",
        K.BENCH_UTILIZATION_RATE: f"Well used: sessions ran {_pct(v)} of available working hours.",
        K.BOOKING_OCCUPANCY_RATE: f"In demand: bookings held {_pct(v)} of available hours.",
        K.RESERVED_UNUSED_RATE: f"Little blocked time: {_hours(row.get('reserved_unused_minutes'))} booked but unused "
        f"({_pct(v)} of held time).",
    }[kpi]


def _development(kpi: str, v: float, row: dict[str, Any]) -> tuple[str, str]:
    return {
        K.BOOKING_ATTENDANCE: (
            f"Booking Attendance is {_pct(v)}: {row.get('attended_bookings', 0)} of "
            f"{row.get('resolved_bookings', 0)} finished bookings were used.",
            "Cancel bookings that will not be used, so the bench is released for others.",
        ),
        K.BOOKING_UTILIZATION_RATE: (
            f"Sessions covered only {_pct(v)} of booked time.",
            "Book slots that match the planned work; past use suggests a shorter slot.",
        ),
        K.RELEASE_RATE: (
            f"Only {_pct(v)} of unused booked time was released: {_hours(row.get('idle_reserved_minutes'))} stayed "
            "reserved after the last session ended.",
            "Complete the booking as soon as the work is finished, so the bench is released for others.",
        ),
        K.SESSION_HOURS: (
            f"Low lab use: {_h(v)} of sessions against a target of {_h(row.get('session_hours_target'))}.",
            "Check access or workload, and confirm the lab seat is still needed.",
        ),
        K.AVAILABILITY: (
            f"In service only {_pct(v)} of the period: {_hours(row.get('downtime_minutes'))} of recorded downtime.",
            "Raise maintenance and investigate repeat outages.",
        ),
        K.BENCH_UTILIZATION_RATE: (
            f"Low utilization: sessions ran {_pct(v)} of available working hours.",
            "Promote the bench to teams waiting for capacity, or consider pooling or reassigning it.",
        ),
        K.BOOKING_OCCUPANCY_RATE: (
            f"Low demand: bookings held only {_pct(v)} of available hours.",
            "Make the bench visible to more teams, or consolidate its workload with a similar bench.",
        ),
        K.RESERVED_UNUSED_RATE: (
            f"{_hours(row.get('reserved_unused_minutes'))} booked but unused ({_pct(v)} of held time), "
            "from no-shows and unreleased bookings.",
            "Follow up with the members behind the largest unused bookings.",
        ),
    }[kpi]


def _rating(score: int | None, enough: bool) -> str:
    if not enough or score is None:
        return AssessmentRating.INSUFFICIENT_DATA
    if score >= 85:
        return AssessmentRating.EXCEEDS
    if score >= 70:
        return AssessmentRating.MEETS
    if score >= 50:
        return AssessmentRating.PARTIALLY_MEETS
    return AssessmentRating.BELOW


def _summary(rating: str, score: int | None, previous: int | None, row: dict[str, Any], strengths, areas) -> str:
    evidence = f"{row.get('total_sessions', 0)} sessions and {row.get('total_bookings', 0)} bookings"
    if rating == AssessmentRating.INSUFFICIENT_DATA:
        return f"Not enough activity for a rating ({evidence} in the period)."
    # Rating, score and evidence are fields of their own; the summary is the narrative around them.
    parts = []
    if previous is None:
        parts.append("No previous period to compare.")
    else:
        delta = score - previous
        parts.append(
            "Unchanged from the previous period."
            if delta == 0
            else f"{'Up' if delta > 0 else 'Down'} {abs(delta)} points on the previous period ({previous}/100)."
        )
    if strengths:
        parts.append(f"Key strength: {AssessmentKpi(strengths[0]['kpi']).label.lower()}.")
    if areas:
        parts.append(f"Main focus: {AssessmentKpi(areas[0]['kpi']).label.lower()}.")
    return " ".join(parts)


def _assess(
    definitions: tuple[KpiDefinition, ...],
    row: dict[str, Any],
    previous_row: dict[str, Any] | None,
    window_start: datetime,
    window_end: datetime,
    previous_start: datetime,
    has_evidence,
) -> dict[str, Any]:
    kpis, strengths, areas = [], [], []
    for definition in definitions:
        value = row.get(definition.source)
        target = definition.target_for(row)
        previous = previous_row.get(definition.source) if previous_row else None
        status = definition.status(value, target)
        kpis.append(
            {
                "kpi": definition.kpi.value,
                "unit": definition.unit,
                "value": value,
                "previous_value": previous,
                "target": target,
                "attainment": definition.attainment(value, target),
                "is_higher_better": definition.is_higher_better,
                "weight": 1,
                "status": status,
            }
        )
        if status == KpiStatus.MET:
            strengths.append({"kpi": definition.kpi.value, "text": _strength(definition.kpi, value, row)})
        elif status in (KpiStatus.NEAR, KpiStatus.BELOW):
            finding, recommendation = _development(definition.kpi, value, row)
            areas.append(
                {
                    "kpi": definition.kpi.value,
                    "severity": status,
                    "text": finding,
                    "recommendation": recommendation,
                }
            )
    # Most serious first: below target before near target (stable in scorecard order).
    areas.sort(key=lambda area: area["severity"] != KpiStatus.BELOW)

    enough = has_evidence(row)
    current_score = score(definitions, row) if enough else None
    rating = _rating(current_score, enough)
    previous_score = score(definitions, previous_row) if previous_row and has_evidence(previous_row) else None
    return {
        "period": {"starts_at": window_start, "ends_at": window_end},
        "previous_period": {"starts_at": previous_start, "ends_at": window_start},
        "rating": rating,
        "score": current_score,
        "previous_score": previous_score,
        "summary": _summary(rating, current_score, previous_score, row, strengths, areas),
        "total_sessions": row.get("total_sessions", 0),
        "total_bookings": row.get("total_bookings", 0),
        "kpis": kpis,
        "strengths": strengths,
        "development_areas": areas,
    }


def _previous_window(window_start: datetime, window_end: datetime) -> datetime:
    try:
        previous_start = window_start - (window_end - window_start)
        previous_start.astimezone(UTC)  # the database compares in UTC
    except OverflowError as error:
        message = "Too early: there is no earlier period of this length to compare with."
        raise LeaderboardValidationError("Invalid date window.", details={"date_gte": message}) from error
    return previous_start


def get_user_assessment(
    pk: int, window_start: datetime, window_end: datetime, *, with_previous: bool = True
) -> dict[str, Any]:
    """KPI assessment of one active user for the window, with the previous window for the trend unless left out."""
    if not get_user_model().objects.filter(pk=pk, is_active=True).exists():
        raise ResourceNotFoundError(f"User {pk} not found")
    previous_start = _previous_window(window_start, window_end)
    current = next(iter(compute_leaderboard_persona(window_start, window_end, user_id=pk)), None)
    previous = None
    if with_previous:
        previous = next(iter(compute_leaderboard_persona(previous_start, window_start, user_id=pk)), None)
    row = current or {"total_sessions": 0, "total_bookings": 0}
    return _assess(MEMBER_KPIS, row, previous, window_start, window_end, previous_start, has_member_evidence)


def get_bench_assessment(
    pk: int, window_start: datetime, window_end: datetime, *, with_previous: bool = True
) -> dict[str, Any]:
    """KPI assessment of one bench for the window, with the previous window for the trend unless left out."""
    if not Bench.objects.filter(pk=pk, deleted_at__isnull=True).exists():
        raise ResourceNotFoundError(f"Bench {pk} not found")
    previous_start = _previous_window(window_start, window_end)
    current = next(iter(compute_leaderboard_lab(window_start, window_end, bench_id=pk)), None)
    previous = None
    if with_previous:
        previous = next(iter(compute_leaderboard_lab(previous_start, window_start, bench_id=pk)), None)
    row = current or {"total_sessions": 0, "total_bookings": 0}
    return _assess(BENCH_KPIS, row, previous, window_start, window_end, previous_start, has_bench_evidence)


__all__ = [
    "AssessmentKpi",
    "AssessmentRating",
    "KpiStatus",
    "get_bench_assessment",
    "get_user_assessment",
]
