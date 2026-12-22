"""The 5S overview: one row per audited target with its latest score, the score before it and its open audit.

One query per target kind (subqueries on the ``(target_*, -conducted_date)`` indexes). Targets with an active
schedule are listed before their first audit, with the schedule's next due date.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from django.db.models import F, Func, IntegerField, OuterRef, Q, QuerySet, Subquery, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from core.common.api.wire_names import relation_name
from core.labs.features.five_s_audit.queries.audits import can_conduct, visible_audit_filter
from core.labs.features.five_s_audit.queries.fixes import visible_fix_filter
from core.labs.features.five_s_audit.queries.targets import TARGET_MODELS, target_location
from core.labs.models.auditing.five_s import (
    OPEN_AUDIT_STATUSES,
    SCORED_AUDIT_STATUSES,
    FiveSAudit,
    FiveSFix,
    FiveSFixStatus,
    FiveSSchedule,
    FiveSTargetKind,
)

MAX_OVERVIEW_ROWS = 2000


@dataclass(frozen=True, slots=True)
class OverviewRow:
    target_kind: str
    target_id: int
    target_uid: Any
    target_name: str
    target_sku: str
    target_location: str
    owner_id: int | None
    latest_audit_id: int | None
    latest_conducted_date: date | None
    latest_total_pct: int | None
    latest_band: str
    previous_total_pct: int | None
    open_audit_id: int | None
    open_audit_status: str
    open_audit_entry_mode: str
    open_audit_due_date: date | None
    next_due_date: date | None
    is_audit_overdue: bool
    open_fix_count: int
    overdue_fix_count: int
    audit_count: int


def _target_field(kind: str) -> str:
    return f"target_{kind}"


def _count(queryset: QuerySet[Any]) -> Coalesce:
    """A correlated ``COUNT(*)`` subquery (no GROUP BY, so it always returns one row)."""
    counted = queryset.order_by().annotate(n=Func(F("pk"), function="COUNT")).values("n")
    return Coalesce(Subquery(counted, output_field=IntegerField()), Value(0))


def _rows_for_kind(
    kind: str, *, actor: Any, conduct: bool, band: str | None, owner_id: int | None, overdue: bool | None = None
) -> list[OverviewRow]:
    field = _target_field(kind)
    model = TARGET_MODELS[kind]
    same_target = {field: OuterRef("pk")}
    # Someone who once audited a place they don't own sees their own audits of it, not later ones (D5).
    audits = FiveSAudit.objects.filter(visible_audit_filter(actor))
    scored = audits.filter(**same_target, status__in=SCORED_AUDIT_STATUSES).order_by(
        F("conducted_date").desc(nulls_last=True), F("submitted_at").desc(nulls_last=True), "-id"
    )
    open_audit = audits.filter(**same_target, status__in=OPEN_AUDIT_STATUSES).order_by("-id")
    fixes = FiveSFix.objects.filter(visible_fix_filter(actor)).filter(
        **{f"audit__{field}": OuterRef("pk")}, status=FiveSFixStatus.OPEN
    )
    audited_ids = FiveSAudit.objects.filter(**{f"{field}__isnull": False}).exclude(status="cancelled")
    schedules = FiveSSchedule.objects.filter(**{f"{field}__isnull": False}, is_active=True)
    active_schedule = FiveSSchedule.objects.filter(**same_target, is_active=True).order_by("next_due_date")
    targets = model.objects.filter(Q(pk__in=audited_ids.values(field)) | Q(pk__in=schedules.values(field)))
    if not conduct:
        mine = FiveSAudit.objects.filter(**{f"{field}__isnull": False}, auditor_id=actor.pk).values(field)
        targets = targets.filter(Q(owner_id=actor.pk) | Q(pk__in=mine))
    if owner_id is not None:
        targets = targets.filter(owner_id=owner_id)
    select: tuple[str, ...] = ()
    if kind == FiveSTargetKind.STATION:
        select = ("room",)
    elif kind == FiveSTargetKind.BENCH:
        select = ("setup_location", "setup_location__room")
    today = timezone.localdate()
    targets = targets.select_related(*select).annotate(
        latest_id=Subquery(scored.values("id")[:1]),
        latest_conducted_date=Subquery(scored.values("conducted_date")[:1]),
        latest_total=Subquery(scored.values("total_pct")[:1]),
        latest_band=Coalesce(Subquery(scored.values("band")[:1]), Value("")),
        previous_total=Subquery(scored.values("total_pct")[1:2]),
        open_id=Subquery(open_audit.values("id")[:1]),
        open_status=Coalesce(Subquery(open_audit.values("status")[:1]), Value("")),
        open_entry_mode=Coalesce(Subquery(open_audit.values("entry_mode")[:1]), Value("")),
        open_due_date=Subquery(open_audit.values("due_date")[:1]),
        next_due=Subquery(active_schedule.values("next_due_date")[:1]),
        open_fixes=_count(fixes),
        overdue_fixes=_count(fixes.filter(due_date__lt=today)),
        scored_count=_count(audits.filter(**same_target, status__in=SCORED_AUDIT_STATUSES)),
    )
    if band:
        targets = targets.filter(latest_band=band)
    rows = []
    for target in targets.order_by("name", "pk")[:MAX_OVERVIEW_ROWS]:
        late = target.open_due_date is not None and target.open_due_date < today
        if overdue is not None and late != overdue:
            continue
        rows.append(
            OverviewRow(
                target_kind=kind,
                target_id=target.pk,
                target_uid=target.uid,
                target_name=relation_name(target),
                target_sku=target.sku,
                target_location=target_location(kind, target),
                owner_id=target.owner_id,
                latest_audit_id=target.latest_id,
                latest_conducted_date=target.latest_conducted_date,
                latest_total_pct=target.latest_total,
                latest_band=target.latest_band,
                previous_total_pct=target.previous_total,
                open_audit_id=target.open_id,
                open_audit_status=target.open_status,
                open_audit_entry_mode=target.open_entry_mode,
                open_audit_due_date=target.open_due_date,
                next_due_date=target.next_due,
                is_audit_overdue=late,
                open_fix_count=target.open_fixes,
                overdue_fix_count=target.overdue_fixes,
                audit_count=target.scored_count,
            )
        )
    return rows


def list_overview(
    *,
    actor: Any,
    target_kind: str | None = None,
    band: str | None = None,
    owner_id: int | None = None,
    overdue: bool | None = None,
    q: str | None = None,
) -> list[OverviewRow]:
    """Rows for every target with a non-cancelled audit or an active schedule, visible to the actor.

    Overdue audits first, then worst latest band.
    """
    conduct = can_conduct(actor)
    kinds = [target_kind] if target_kind else list(TARGET_MODELS)
    rows: list[OverviewRow] = []
    for kind in kinds:
        rows.extend(_rows_for_kind(kind, actor=actor, conduct=conduct, band=band, owner_id=owner_id, overdue=overdue))
    if q:
        term = q.strip().lower()
        rows = [row for row in rows if term in row.target_name.lower() or term in row.target_sku.lower()]
    band_rank = {"poor": 0, "needs_work": 1, "good": 2, "": 3}
    rows.sort(
        key=lambda row: (
            not row.is_audit_overdue,
            band_rank.get(row.latest_band, 3),
            row.target_name.lower(),
            row.target_id,
        )
    )
    return rows


__all__ = ["MAX_OVERVIEW_ROWS", "OverviewRow", "list_overview"]
