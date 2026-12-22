"""Audit reads: visibility, the paged list, the detail, the print sheet and the report projections."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from django.conf import settings
from django.db.models import Count, F, Prefetch, Q, QuerySet

from core.labs.features.five_s_audit.exceptions import FiveSAuditNotFoundError, FiveSPhotoNotFoundError
from core.labs.features.five_s_audit.queries.ordering import pillar_order
from core.labs.models.auditing.five_s import (
    SCORED_AUDIT_STATUSES,
    FiveSAnswer,
    FiveSAudit,
    FiveSFix,
    FiveSFixStatus,
    FiveSPhoto,
)
from core.users.public import LabsPermission, has_permission

_TARGET_RELATIONS = (
    "target_room",
    "target_station",
    "target_station__room",
    "target_bench",
    "target_bench__setup_location",
    "target_bench__setup_location__room",
)


def can_conduct(actor: Any) -> bool:
    return has_permission(actor, LabsPermission.FIVE_S_AUDIT_CONDUCT)


def visible_audit_filter(actor: Any) -> Q:
    """Operators see every audit; others see audits they run and audits of targets they own (D2, D5)."""
    if can_conduct(actor):
        return Q()
    return (
        Q(auditor_id=actor.pk)
        | Q(target_room__owner_id=actor.pk)
        | Q(target_station__owner_id=actor.pk)
        | Q(target_bench__owner_id=actor.pk)
    )


def _base() -> QuerySet[FiveSAudit]:
    return FiveSAudit.objects.select_related(
        *_TARGET_RELATIONS, "auditor", "reviewer", "submitted_by", "template_version__template"
    )


def list_audits(
    *,
    actor: Any,
    target_kind: str | None = None,
    room_id: int | None = None,
    station_id: int | None = None,
    bench_id: int | None = None,
    status: list[str] | None = None,
    band: list[str] | None = None,
    entry_mode: str | None = None,
    auditor_id: int | None = None,
    conducted_date_gte: date | None = None,
    conducted_date_lte: date | None = None,
    q: str | None = None,
) -> QuerySet[FiveSAudit]:
    queryset = _base().filter(visible_audit_filter(actor))
    if target_kind:
        queryset = queryset.filter(target_kind=target_kind)
    if room_id is not None:
        queryset = queryset.filter(target_room_id=room_id)
    if station_id is not None:
        queryset = queryset.filter(target_station_id=station_id)
    if bench_id is not None:
        queryset = queryset.filter(target_bench_id=bench_id)
    if status:
        queryset = queryset.filter(status__in=status)
    if band:
        queryset = queryset.filter(band__in=band)
    if entry_mode:
        queryset = queryset.filter(entry_mode=entry_mode)
    if auditor_id is not None:
        queryset = queryset.filter(auditor_id=auditor_id)
    if conducted_date_gte is not None:
        queryset = queryset.filter(conducted_date__gte=conducted_date_gte)
    if conducted_date_lte is not None:
        queryset = queryset.filter(conducted_date__lte=conducted_date_lte)
    if q:
        term = q.strip()
        queryset = queryset.filter(
            Q(target_room__name__icontains=term)
            | Q(target_room__sku__icontains=term)
            | Q(target_station__name__icontains=term)
            | Q(target_station__sku__icontains=term)
            | Q(target_bench__name__icontains=term)
            | Q(target_bench__sku__icontains=term)
            | Q(auditor__username__icontains=term)
        )
    return queryset.annotate(
        open_fix_count=Count("fixes", filter=Q(fixes__status=FiveSFixStatus.OPEN), distinct=True)
    ).order_by(F("conducted_date").desc(nulls_first=True), "-created", "-id")


def _answers() -> QuerySet[FiveSAnswer]:
    return FiveSAnswer.objects.select_related("answered_by").order_by(pillar_order(), "position", "id")


def _photos() -> QuerySet[FiveSPhoto]:
    return (
        FiveSPhoto.objects.filter(deleted_at__isnull=True)
        .select_related("uploaded_by")
        .order_by(F("sequence").asc(nulls_last=True), "taken_at", "id")
    )


def _fixes() -> QuerySet[FiveSFix]:
    return FiveSFix.objects.select_related("owner").order_by("due_date", "id")


def detail_queryset() -> QuerySet[FiveSAudit]:
    return _base().prefetch_related(
        Prefetch("answers", queryset=_answers()),
        Prefetch("photos", queryset=_photos()),
        Prefetch("fixes", queryset=_fixes()),
    )


def get_audit(audit_id: int, *, actor: Any) -> FiveSAudit:
    """The audit with answers (pillar order), live photos and fixes, if the actor may read it."""
    audit = detail_queryset().filter(visible_audit_filter(actor), pk=audit_id).first()
    if audit is None:
        raise FiveSAuditNotFoundError()
    return audit


def get_photo(photo_id: int, *, actor: Any) -> FiveSPhoto:
    """A live photo of an audit the actor may read, or of a fix they own (its answer's photos and its own)."""
    owned_fixes = FiveSFix.objects.filter(owner_id=actor.pk)
    photo = (
        _photos()
        .filter(pk=photo_id)
        .filter(
            Q(audit__in=FiveSAudit.objects.filter(visible_audit_filter(actor)).values("pk"))
            | Q(fix__in=owned_fixes.values("pk"))
            | Q(answer__in=owned_fixes.values("answer_id"))
        )
        .first()
    )
    if photo is None:
        raise FiveSPhotoNotFoundError()
    return photo


@dataclass(frozen=True, slots=True)
class AuditSheet:
    """Print projection of an audit (AC12)."""

    audit: FiveSAudit
    previous_open_fixes: list[FiveSFix]
    photo_notice: str


def previous_open_fixes(audit: FiveSAudit) -> list[FiveSFix]:
    if audit.previous_audit_id is None:
        return []
    return list(
        FiveSFix.objects.select_related("owner")
        .filter(audit_id=audit.previous_audit_id, status=FiveSFixStatus.OPEN)
        .order_by("due_date", "id")
    )


def get_audit_sheet(audit_id: int, *, actor: Any) -> AuditSheet:
    audit = get_audit(audit_id, actor=actor)
    return AuditSheet(
        audit=audit,
        previous_open_fixes=previous_open_fixes(audit),
        photo_notice=getattr(settings, "FIVE_S_SHEET_PHOTO_NOTICE", ""),
    )


@dataclass(frozen=True, slots=True)
class AuditReport:
    """Report projection (AC11): the audit, the previous scored audit of the target and before/after pairs."""

    audit: FiveSAudit
    previous_audit: FiveSAudit | None
    before_after: list[dict[str, Any]]


def get_audit_report(audit_id: int, *, actor: Any) -> AuditReport:
    audit = get_audit(audit_id, actor=actor)
    previous = None
    if audit.previous_audit_id is not None:
        previous = (
            FiveSAudit.objects.filter(pk=audit.previous_audit_id, status__in=SCORED_AUDIT_STATUSES)
            .only("id", "uid", "conducted_date", "submitted_at", "total_pct", "pillar_pct", "band")
            .first()
        )
    photos = list(audit.photos.all())
    pairs: list[dict[str, Any]] = []
    for fix in audit.fixes.all():
        after = [photo for photo in photos if photo.fix_id == fix.pk and photo.kind == "after"]
        if not after:
            continue
        before = [photo for photo in photos if photo.answer_id == fix.answer_id and photo.kind != "after"]
        pairs.append({"fix": fix, "before": before, "after": after})
    return AuditReport(audit=audit, previous_audit=previous, before_after=pairs)


__all__ = [
    "AuditReport",
    "AuditSheet",
    "can_conduct",
    "detail_queryset",
    "get_audit",
    "get_audit_report",
    "get_audit_sheet",
    "get_photo",
    "list_audits",
    "previous_open_fixes",
    "visible_audit_filter",
]
