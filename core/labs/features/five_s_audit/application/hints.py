"""Auto hints (spec "Auto hints"): Lab Mango facts shown next to a check. A hint never sets the score.

Computed at audit start (and for scheduled audits at creation) for ``calibration``, ``previous_fixes`` and ``trend``;
``schedule`` is computed at submit. ``placement`` hints are not computed yet (see the feature architecture doc).
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from django.db.models import Count, F

from core.labs.features.equipment.public import count_calibration_overdue_at
from core.labs.models.auditing.five_s import (
    SCORED_AUDIT_STATUSES,
    FiveSAnswer,
    FiveSAudit,
    FiveSAutoSource,
    FiveSFix,
    FiveSTargetKind,
)

logger = logging.getLogger(__name__)
MAX_SCORE = 5


def _calibration(audit: FiveSAudit) -> tuple[str, int | None]:
    places: dict[str, dict[str, int | None]] = {
        FiveSTargetKind.ROOM: {"room_id": audit.target_room_id},
        FiveSTargetKind.STATION: {"station_id": audit.target_station_id},
        FiveSTargetKind.BENCH: {"bench_id": audit.target_bench_id},
    }
    place = places[audit.target_kind]
    overdue = count_calibration_overdue_at(**place)
    if overdue == 0:
        return "No equipment here is past its calibration date.", MAX_SCORE
    unit = "unit" if overdue == 1 else "units"
    return f"{overdue} {unit} here {'is' if overdue == 1 else 'are'} past the calibration date.", max(
        0, MAX_SCORE - overdue
    )


def _previous_fixes(audit: FiveSAudit) -> tuple[str, int | None]:
    if audit.previous_audit_id is None:
        return "No earlier audit of this place.", None
    counts = dict(
        FiveSFix.objects.filter(audit_id=audit.previous_audit_id).values_list("status").annotate(n=Count("id"))
    )
    if not counts:
        return "The last audit raised no fixes.", None
    reopened = FiveSFix.objects.filter(audit_id=audit.previous_audit_id, reopened_count__gt=0).count()
    parts = [
        f"{counts[key]} {label}"
        for key, label in (("open", "open"), ("done", "done"), ("verified", "verified"))
        if counts.get(key)
    ]
    if reopened:
        parts.append(f"{reopened} reopened")
    return "Fixes from the last audit: " + ", ".join(parts) + ".", None


def _trend(audit: FiveSAudit) -> tuple[str, int | None]:
    totals = list(
        FiveSAudit.objects.filter(
            **{f"target_{audit.target_kind}_id": audit.target_id}, status__in=SCORED_AUDIT_STATUSES
        )
        .exclude(pk=audit.pk)
        .order_by(F("conducted_date").desc(nulls_last=True), F("submitted_at").desc(nulls_last=True), "-id")
        .values_list("total_pct", flat=True)[:3]
    )
    if not totals:
        return "No earlier scores for this place.", None
    return "Last scores, newest first: " + ", ".join(f"{total}%" for total in totals) + ".", None


_START_HINTS: dict[str, Callable[[FiveSAudit], tuple[str, int | None]]] = {
    FiveSAutoSource.CALIBRATION: _calibration,
    FiveSAutoSource.PREVIOUS_FIXES: _previous_fixes,
    FiveSAutoSource.TREND: _trend,
}


def compute_start_hints(audit: FiveSAudit) -> None:
    """Fill ``hint`` and ``hint_score`` on answers whose check has a start-time source. A failure only logs."""
    answers = list(
        FiveSAnswer.objects.filter(audit=audit, template_check__auto_source__in=list(_START_HINTS)).select_related(
            "template_check"
        )
    )
    if not answers:
        return
    results: dict[str, tuple[str, int | None]] = {}
    changed = []
    for answer in answers:
        source = answer.template_check.auto_source
        if source not in results:
            try:
                results[source] = _START_HINTS[source](audit)
            except Exception:  # noqa: BLE001 - a hint is a convenience; it never blocks starting an audit
                logger.exception("five_s.hint.failed", extra={"audit_uid": str(audit.uid), "source": source})
                results[source] = ("", None)
        answer.hint, answer.hint_score = results[source][0][:255], results[source][1]
        changed.append(answer)
    FiveSAnswer.objects.bulk_update(changed, ["hint", "hint_score"])


def schedule_hint(audit: FiveSAudit) -> str:
    if audit.due_date is None or audit.conducted_date is None:
        return "Not on a schedule."
    late = (audit.conducted_date - audit.due_date).days
    if late <= 0:
        return f"Walked on time (due {audit.due_date:%d %b %Y})."
    return f"Walked {late} {'day' if late == 1 else 'days'} late (due {audit.due_date:%d %b %Y})."


def compute_submit_hints(audit: FiveSAudit) -> None:
    """The schedule hint, from the walk date against the due date (call with the audit locked)."""
    FiveSAnswer.objects.filter(audit=audit, template_check__auto_source=FiveSAutoSource.SCHEDULE).update(
        hint=schedule_hint(audit)[:255], hint_score=None
    )


__all__ = ["compute_start_hints", "compute_submit_hints", "schedule_hint"]
