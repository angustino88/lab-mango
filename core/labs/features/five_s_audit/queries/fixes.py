"""Fix reads: who sees which fixes, the filtered list and one fix with its photos and history."""

from __future__ import annotations

from typing import Any

from django.db.models import Q, QuerySet
from django.utils import timezone

from core.labs.features.five_s_audit.exceptions import FiveSFixNotFoundError
from core.labs.features.five_s_audit.queries.audits import can_conduct
from core.labs.models.auditing.five_s import FiveSFix, FiveSFixEvent, FiveSFixStatus, FiveSPhoto, FiveSPhotoKind

_RELATIONS = (
    "owner",
    "completed_by",
    "verified_by",
    "creator",
    "answer",
    "audit",
    "audit__auditor",
    "audit__target_room",
    "audit__target_station",
    "audit__target_station__room",
    "audit__target_bench",
    "audit__target_bench__setup_location",
    "audit__target_bench__setup_location__room",
)


def visible_fix_filter(actor: Any) -> Q:
    """Operators see every fix; others see fixes they own and fixes on audits they may read."""
    if can_conduct(actor):
        return Q()
    return (
        Q(owner_id=actor.pk)
        | Q(audit__auditor_id=actor.pk)
        | Q(audit__target_room__owner_id=actor.pk)
        | Q(audit__target_station__owner_id=actor.pk)
        | Q(audit__target_bench__owner_id=actor.pk)
    )


def fix_queryset() -> QuerySet[FiveSFix]:
    return FiveSFix.objects.select_related(*_RELATIONS)


def list_fixes(
    *,
    actor: Any,
    status: list[str] | None = None,
    overdue: bool | None = None,
    owner_id: int | None = None,
    room_id: int | None = None,
    audit_id: int | None = None,
    kind: str | None = None,
    mine: bool = False,
    q: str | None = None,
) -> QuerySet[FiveSFix]:
    """Overdue first, then by due date (I11: overdue is open and past its due date, never stored)."""
    today = timezone.localdate()
    queryset = fix_queryset().filter(visible_fix_filter(actor))
    if status:
        queryset = queryset.filter(status__in=status)
    if overdue is True:
        queryset = queryset.filter(status=FiveSFixStatus.OPEN, due_date__lt=today)
    elif overdue is False:
        queryset = queryset.exclude(status=FiveSFixStatus.OPEN, due_date__lt=today)
    if owner_id is not None:
        queryset = queryset.filter(owner_id=owner_id)
    if mine:
        queryset = queryset.filter(owner_id=actor.pk)
    if room_id is not None:
        queryset = queryset.filter(
            Q(audit__target_room_id=room_id)
            | Q(audit__target_station__room_id=room_id)
            | Q(audit__target_bench__setup_location__room_id=room_id)
        )
    if audit_id is not None:
        queryset = queryset.filter(audit_id=audit_id)
    if kind:
        queryset = queryset.filter(kind=kind)
    if q:
        queryset = queryset.filter(Q(title__icontains=q) | Q(description__icontains=q))
    return queryset.order_by("status", "due_date", "id")


def with_detail(fix: FiveSFix) -> FiveSFix:
    """Attach the fix's photos (before: its answer's; after: its own) and history for the detail projection."""
    photos = list(
        FiveSPhoto.objects.select_related("uploaded_by")
        .filter(Q(answer_id=fix.answer_id) | Q(fix_id=fix.pk), audit_id=fix.audit_id, deleted_at__isnull=True)
        .order_by("taken_at", "id")
    )
    fix.before_photos = [p for p in photos if p.fix_id is None and p.kind != FiveSPhotoKind.AFTER]  # type: ignore[attr-defined]
    fix.after_photos = [p for p in photos if p.fix_id == fix.pk]  # type: ignore[attr-defined]
    fix.event_list = list(FiveSFixEvent.objects.select_related("actor").filter(fix=fix).order_by("at", "id"))  # type: ignore[attr-defined]
    return fix


def get_fix(fix_id: int, *, actor: Any) -> FiveSFix:
    fix = fix_queryset().filter(visible_fix_filter(actor), pk=fix_id).first()
    if fix is None:
        raise FiveSFixNotFoundError()
    return with_detail(fix)


__all__ = ["fix_queryset", "get_fix", "list_fixes", "visible_fix_filter", "with_detail"]
