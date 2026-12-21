"""Latest score per target, as a DTO for other features (for example a resource's 5S tab)."""

from __future__ import annotations

from django.db.models import F

from core.labs.features.five_s_audit.contracts import FiveSTargetScore
from core.labs.models.auditing.five_s import SCORED_AUDIT_STATUSES, FiveSAudit, FiveSTargetKind


def latest_score_for_target(target_kind: str, target_id: int) -> FiveSTargetScore | None:
    if target_kind not in FiveSTargetKind.values:
        return None
    row = (
        FiveSAudit.objects.filter(**{f"target_{target_kind}_id": target_id}, status__in=SCORED_AUDIT_STATUSES)
        .order_by(F("conducted_date").desc(nulls_last=True), F("submitted_at").desc(nulls_last=True), "-id")
        .values("id", "conducted_date", "total_pct", "band")
        .first()
    )
    if row is None or row["conducted_date"] is None or row["total_pct"] is None:
        return None
    return FiveSTargetScore(
        target_kind=target_kind,
        target_id=target_id,
        audit_id=row["id"],
        conducted_date=row["conducted_date"],
        total_pct=row["total_pct"],
        band=row["band"],
    )


__all__ = ["latest_score_for_target"]
