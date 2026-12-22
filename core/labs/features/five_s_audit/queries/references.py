"""Reference photo reads: the current photo of a target (operators, the owner, and anyone auditing it)."""

from __future__ import annotations

from typing import Any

from django.db.models import Q

from core.labs.features.five_s_audit.exceptions import FiveSPermissionDeniedError
from core.labs.features.five_s_audit.queries.audits import can_conduct
from core.labs.features.five_s_audit.queries.targets import get_target
from core.labs.models.auditing.five_s import OPEN_AUDIT_STATUSES, FiveSAudit, FiveSReferencePhoto


def current_reference_photo(target_kind: str, target_id: int | None) -> FiveSReferencePhoto | None:
    if target_id is None:
        return None
    return (
        FiveSReferencePhoto.objects.select_related("uploaded_by")
        .filter(**{f"target_{target_kind}_id": target_id}, replaced_at__isnull=True)
        .first()
    )


def reference_photo_for(audit: FiveSAudit) -> FiveSReferencePhoto | None:
    """What the auditor compares with: the current photo, or for a submitted audit the one current at submit."""
    if audit.submitted_at is None or audit.target_id is None:
        return current_reference_photo(audit.target_kind, audit.target_id)
    return (
        FiveSReferencePhoto.objects.select_related("uploaded_by")
        .filter(
            Q(replaced_at__isnull=True) | Q(replaced_at__gt=audit.submitted_at),
            **{f"target_{audit.target_kind}_id": audit.target_id},
            created__lte=audit.submitted_at,
        )
        .order_by("-created", "-id")
        .first()
    )


def get_reference_photo(*, actor: Any, target_kind: str, target_id: int) -> FiveSReferencePhoto | None:
    target = get_target(target_kind, target_id)
    auditing = FiveSAudit.objects.filter(
        **{f"target_{target_kind}_id": target.pk}, auditor_id=actor.pk, status__in=OPEN_AUDIT_STATUSES
    ).exists()
    if not (can_conduct(actor) or getattr(target, "owner_id", None) == actor.pk or auditing):
        raise FiveSPermissionDeniedError("Only lab operators, the place's owner and its auditor see this photo.")
    return current_reference_photo(target_kind, target.pk)


__all__ = ["current_reference_photo", "get_reference_photo", "reference_photo_for"]
