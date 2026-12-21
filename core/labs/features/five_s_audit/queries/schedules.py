"""Schedule reads (managers) and the per-target score trend (operators and the target's owner)."""

from __future__ import annotations

from typing import Any

from django.contrib.auth import get_user_model
from django.db.models import F, Q, QuerySet

from core.labs.features.five_s_audit.exceptions import FiveSPermissionDeniedError, FiveSScheduleNotFoundError
from core.labs.features.five_s_audit.queries.audits import can_conduct
from core.labs.features.five_s_audit.queries.targets import get_target
from core.labs.models.auditing.five_s import SCORED_AUDIT_STATUSES, FiveSAudit, FiveSSchedule
from core.users.public import LabsPermission, has_permission

MAX_TREND_POINTS = 24


def can_manage(actor: Any) -> bool:
    return has_permission(actor, LabsPermission.FIVE_S_AUDIT_MANAGE)


def schedule_queryset() -> QuerySet[FiveSSchedule]:
    return FiveSSchedule.objects.select_related(
        "template",
        "target_room",
        "target_station",
        "target_station__room",
        "target_bench",
        "target_bench__setup_location",
        "target_bench__setup_location__room",
    )


def with_rotation_users(schedules: list[FiveSSchedule]) -> list[FiveSSchedule]:
    """Attach the rotation's users in order (one query for the whole page)."""
    ids = {int(pk) for schedule in schedules for pk in schedule.rotation}
    users = get_user_model().objects.in_bulk(list(ids)) if ids else {}
    for schedule in schedules:
        schedule.rotation_users = [users[int(pk)] for pk in schedule.rotation if int(pk) in users]  # type: ignore[attr-defined]
    return schedules


def list_schedules(
    *, actor: Any, is_active: bool | None = True, target_kind: str | None = None, q: str | None = None
) -> list[FiveSSchedule]:
    if not can_manage(actor):
        raise FiveSPermissionDeniedError("Only a 5S manager can see schedules.")
    queryset = schedule_queryset()
    if is_active is not None:
        queryset = queryset.filter(is_active=is_active)
    if target_kind:
        queryset = queryset.filter(target_kind=target_kind)
    if q:
        queryset = queryset.filter(
            Q(target_room__name__icontains=q)
            | Q(target_station__name__icontains=q)
            | Q(target_bench__name__icontains=q)
        )
    return with_rotation_users(list(queryset.order_by("next_due_date", "pk")[:1000]))


def get_schedule(schedule_id: int, *, actor: Any) -> FiveSSchedule:
    if not can_manage(actor):
        raise FiveSScheduleNotFoundError()
    schedule = schedule_queryset().filter(pk=schedule_id).first()
    if schedule is None:
        raise FiveSScheduleNotFoundError()
    return with_rotation_users([schedule])[0]


def target_trend(*, actor: Any, target_kind: str, target_id: int, limit: int = 12) -> list[FiveSAudit]:
    """Scored audits of one target, oldest first, for the trend chart (cancelled ones excluded, I6)."""
    target = get_target(target_kind, target_id)
    if not (can_conduct(actor) or getattr(target, "owner_id", None) == actor.pk):
        raise FiveSPermissionDeniedError("Only lab operators and the target's owner see its 5S trend.")
    limit = max(1, min(int(limit), MAX_TREND_POINTS))
    latest = list(
        FiveSAudit.objects.filter(**{f"target_{target_kind}_id": target.pk}, status__in=SCORED_AUDIT_STATUSES)
        .order_by(F("conducted_date").desc(nulls_last=True), F("submitted_at").desc(nulls_last=True), "-id")
        .only("id", "uid", "conducted_date", "submitted_at", "total_pct", "pillar_pct", "band")[:limit]
    )
    return list(reversed(latest))


__all__ = [
    "MAX_TREND_POINTS",
    "can_manage",
    "get_schedule",
    "list_schedules",
    "schedule_queryset",
    "target_trend",
    "with_rotation_users",
]
