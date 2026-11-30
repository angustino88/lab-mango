"""Headline KPI scorecards of members and benches: targets, status, attainment and the 0-100 score.

One definition serves the leaderboard ranking (``selectors``) and the assessment (``assessment``), so the
score on the board and the score in the assessment are always the same number. Catalogue and rationale:
docs/proposed-kpi-catalogue.md.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from functools import lru_cache
from statistics import median
from typing import Any

from django.conf import settings
from django.db import models


class KpiStatus(models.TextChoices):
    MET = "met", "On target"
    NEAR = "near", "Near target"
    BELOW = "below", "Below target"
    NOT_APPLICABLE = "not_applicable", "Not applicable"


class KpiUnit(models.TextChoices):
    RATIO = "ratio", "Ratio 0-1"
    HOURS = "hours", "Hours"


class AssessmentKpi(models.TextChoices):
    """Headline KPIs of the member and bench scorecards."""

    BOOKING_ATTENDANCE = "booking_attendance", "Booking Attendance"
    BOOKING_UTILIZATION_RATE = "booking_utilization_rate", "Booking Utilization"
    RELEASE_RATE = "release_rate", "Release Rate"
    SESSION_HOURS = "session_hours", "Session Hours"
    AVAILABILITY = "availability", "Availability"
    BENCH_UTILIZATION_RATE = "bench_utilization_rate", "Utilization"
    BOOKING_OCCUPANCY_RATE = "booking_occupancy_rate", "Booking Occupancy"
    RESERVED_UNUSED_RATE = "reserved_unused_rate", "Unused Booking Rate"


class AccessLocation(models.TextChoices):
    OFFICE = "office", "Office"
    HOME = "home", "Home"
    UNKNOWN = "unknown", "Unknown"


# Near target: within 15 points of a ratio target, or at least 85 % of an hours target.
NEAR_MARGIN = 0.15
NEAR_HOURS_SHARE = 0.85
# No score below this evidence in the period ("Insufficient data").
MIN_MEMBER_BOOKINGS = 5
MIN_BENCH_AVAILABLE_HOURS = 20


@dataclass(frozen=True)
class KpiDefinition:
    kpi: AssessmentKpi
    source: str  # key in the leaderboard row
    target: float | None  # None: the target is read from the row (``target_source``)
    is_higher_better: bool = True
    unit: str = KpiUnit.RATIO
    target_source: str | None = None

    def target_for(self, row: dict[str, Any]) -> float | None:
        if self.target is not None:
            return self.target
        value = row.get(self.target_source or "")
        return float(value) if value else None

    def attainment(self, value: float | None, target: float | None) -> float | None:
        """0..1: how far the value goes towards the target (capped at the target)."""
        if value is None or target is None:
            return None
        if self.is_higher_better:
            return min(1.0, value / target) if target else 1.0
        if value <= target:
            return 1.0
        return max(0.0, 1.0 - (value - target) / (1.0 - target))

    def status(self, value: float | None, target: float | None) -> str:
        if value is None or target is None:
            return KpiStatus.NOT_APPLICABLE
        if self.is_higher_better:
            near = target * NEAR_HOURS_SHARE if self.unit == KpiUnit.HOURS else target - NEAR_MARGIN
            return KpiStatus.MET if value >= target else KpiStatus.NEAR if value >= near else KpiStatus.BELOW
        return (
            KpiStatus.MET if value <= target else KpiStatus.NEAR if value <= target + NEAR_MARGIN else KpiStatus.BELOW
        )


K = AssessmentKpi
MEMBER_KPIS = (
    KpiDefinition(K.BOOKING_ATTENDANCE, "booking_attendance", target=0.90),
    KpiDefinition(K.BOOKING_UTILIZATION_RATE, "booking_utilization", target=0.75),
    KpiDefinition(K.RELEASE_RATE, "early_release_rate", target=0.80),
    KpiDefinition(
        K.SESSION_HOURS, "session_hours", target=None, unit=KpiUnit.HOURS, target_source="session_hours_target"
    ),
)
BENCH_KPIS = (
    KpiDefinition(K.AVAILABILITY, "availability", target=0.95),
    KpiDefinition(K.BENCH_UTILIZATION_RATE, "utilization_rate", target=0.60),
    KpiDefinition(K.BOOKING_OCCUPANCY_RATE, "booking_fill", target=0.50),
    KpiDefinition(K.RESERVED_UNUSED_RATE, "reserved_unused_rate", target=0.10, is_higher_better=False),
    KpiDefinition(
        K.SESSION_HOURS, "session_hours", target=None, unit=KpiUnit.HOURS, target_source="session_hours_target"
    ),
)


def has_member_evidence(row: dict[str, Any]) -> bool:
    return (row.get("resolved_bookings") or 0) >= MIN_MEMBER_BOOKINGS


def has_bench_evidence(row: dict[str, Any]) -> bool:
    return (row.get("available_minutes") or 0) >= MIN_BENCH_AVAILABLE_HOURS * 60


def score(definitions: tuple[KpiDefinition, ...], row: dict[str, Any]) -> int | None:
    """Unweighted average attainment of the applicable headline KPIs, 0-100; None when none applies."""
    attained = [
        a for d in definitions if (a := d.attainment(_number(row.get(d.source)), d.target_for(row))) is not None
    ]
    return round(100 * sum(attained) / len(attained)) if attained else None


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) else None


def session_hours_target(values: list[float], *, setting: str, window_days: float) -> float | None:
    """The lab target for the period: the configured hours per 30 days, scaled; else the median."""
    per_30_days = getattr(settings, setting, None)
    if per_30_days:
        return round(float(per_30_days) * window_days / 30, 2)
    used = [v for v in values if v > 0]
    return round(median(used), 2) if used else None


def apply_scores(
    rows: list[dict[str, Any]],
    definitions: tuple[KpiDefinition, ...],
    *,
    target: float | None,
    has_evidence,
) -> None:
    """Set the target, score and rank of every row; rows without a score rank last, by session hours."""
    for row in rows:
        row["session_hours_target"] = target
        row["score"] = score(definitions, row) if has_evidence(row) else None
        row["points"] = row["score"] or 0  # deprecated alias of ``score`` kept for older clients
    rows.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0), -(r["session_hours"] or 0)))


@lru_cache(maxsize=4)
def _networks(names: tuple[str, ...]) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    return tuple(ipaddress.ip_network(name.strip(), strict=False) for name in names if name.strip())


def access_location(host: str | None, ip: str | None = None) -> str:
    """Where a remote session came from (Remote from Office or Remote from Home).

    First by the client computer name the agent reported (``remote_host``), as the lab has always done: a
    name that did not resolve arrives as its VPN address, so a host starting with one of
    ``LEADERBOARD_HOME_HOST_PREFIXES`` (default ``10.``) is home and any other name is office. Without a
    host name, the client IP decides when networks are configured: an address in
    ``LEADERBOARD_OFFICE_NETWORKS`` is office; one in ``LEADERBOARD_VPN_NETWORKS``, or a public address
    outside the office networks, is home. Anything else is unknown.
    """
    name = (host or "").strip()
    if name:
        prefixes = tuple(p for p in (getattr(settings, "LEADERBOARD_HOME_HOST_PREFIXES", ()) or ()) if p)
        return AccessLocation.HOME if prefixes and name.startswith(prefixes) else AccessLocation.OFFICE
    office = _networks(tuple(getattr(settings, "LEADERBOARD_OFFICE_NETWORKS", ()) or ()))
    if not ip or not office:
        return AccessLocation.UNKNOWN
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return AccessLocation.UNKNOWN
    if any(address in network for network in office):
        return AccessLocation.OFFICE
    vpn = _networks(tuple(getattr(settings, "LEADERBOARD_VPN_NETWORKS", ()) or ()))
    if any(address in network for network in vpn):
        return AccessLocation.HOME
    return AccessLocation.HOME if address.is_global else AccessLocation.UNKNOWN


__all__ = [
    "BENCH_KPIS",
    "MEMBER_KPIS",
    "AccessLocation",
    "AssessmentKpi",
    "KpiDefinition",
    "KpiStatus",
    "KpiUnit",
    "access_location",
    "apply_scores",
    "has_bench_evidence",
    "has_member_evidence",
    "score",
    "session_hours_target",
]
