"""Schedules (spec "Schedules", I7): audit one target on a cadence, rotating the auditor.

The hourly tick expires stale scheduled audits first (I7), then creates the audits that are due. Unique
``(schedule, due_date)`` on audits and ``select_for_update(skip_locked=True)`` on schedules make it safe to run twice
or on two workers. Lock order: schedule, then audit.
"""

from __future__ import annotations

import calendar
import logging
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone

from core.labs.features.five_s_audit.application.access import five_s_actor
from core.labs.features.five_s_audit.application.audits import (
    OPEN_CONSTRAINTS,
    previous_audit_id,
    published_version,
    snapshot_answers,
)
from core.labs.features.five_s_audit.application.hints import compute_start_hints
from core.labs.features.five_s_audit.application.notifications import audit_path, notify, target_name
from core.labs.features.five_s_audit.application.policies import ensure_can_manage
from core.labs.features.five_s_audit.exceptions import (
    FiveSAuditError,
    FiveSScheduleExistsError,
    FiveSScheduleNotFoundError,
    FiveSTemplateNotFoundError,
    InvalidScheduleError,
)
from core.labs.features.five_s_audit.queries.targets import get_target
from core.labs.models.auditing.five_s import (
    FiveSAudit,
    FiveSAuditStatus,
    FiveSCadence,
    FiveSEntryMode,
    FiveSSchedule,
    FiveSTemplate,
)
from core.websocket.models import Notification

logger = logging.getLogger(__name__)

MAX_LEAD_DAYS = 30
MAX_ROTATION = 20
TICK_BATCH = 200
_SCHEDULE_CONSTRAINTS = frozenset(
    {
        "five_s_schedule_one_active_per_room",
        "five_s_schedule_one_active_per_station",
        "five_s_schedule_one_active_per_bench",
    }
)
_UNSET: Any = object()


def add_months(day: date, months: int) -> date:
    """Same day of the month, clamped to the month's last day (31 Jan + 1 month = 28 or 29 Feb)."""
    month_index = day.month - 1 + months
    year, month = day.year + month_index // 12, month_index % 12 + 1
    return day.replace(year=year, month=month, day=min(day.day, calendar.monthrange(year, month)[1]))


def _month_end(day: date) -> int:
    return calendar.monthrange(day.year, day.month)[1]


def _from_anchor(following: date, previous: date, anchor_day: int | None) -> date:
    if anchor_day is None or previous.day != _month_end(previous) or anchor_day <= previous.day:
        return following
    return following.replace(day=min(anchor_day, _month_end(following)))


def next_due(day: date, cadence: str, *, anchor_day: int | None = None) -> date:
    """The due date after ``day``. ``anchor_day`` is the schedule's day of the month: when ``day`` was clamped to a
    short month's end, the next one goes back to it (31 Jan, 28 Feb, 31 Mar).
    """
    if cadence == FiveSCadence.WEEKLY:
        return day + timedelta(days=7)
    if cadence == FiveSCadence.EVERY_2_WEEKS:
        return day + timedelta(days=14)
    if cadence == FiveSCadence.MONTHLY:
        return _from_anchor(add_months(day, 1), day, anchor_day)
    if cadence == FiveSCadence.EVERY_2_MONTHS:
        return _from_anchor(add_months(day, 2), day, anchor_day)
    raise InvalidScheduleError(details={"cadence": "Use weekly, every_2_weeks, monthly or every_2_months."})


@dataclass(frozen=True, slots=True)
class CreateScheduleInput:
    target_kind: str
    target_id: int
    template_id: int
    cadence: str
    start_date: date
    lead_days: int = 2
    rotation: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class UpdateScheduleInput:
    schedule_id: int
    cadence: str | None = None
    lead_days: int | None = None
    rotation: Any = _UNSET
    next_due_date: date | None = None
    is_active: bool | None = None


def _validate(cadence: str, lead_days: int, rotation: tuple[int, ...] | list[int]) -> list[int]:
    if cadence not in FiveSCadence.values:
        raise InvalidScheduleError(details={"cadence": "Use weekly, every_2_weeks, monthly or every_2_months."})
    if not 0 <= lead_days <= MAX_LEAD_DAYS:
        raise InvalidScheduleError(details={"lead_days": f"Use 0 to {MAX_LEAD_DAYS} days."})
    ids = list(dict.fromkeys(int(pk) for pk in rotation))
    if len(ids) > MAX_ROTATION:
        raise InvalidScheduleError(details={"rotation": f"At most {MAX_ROTATION} auditors."})
    if ids:
        active = set(get_user_model().objects.filter(pk__in=ids, is_active=True).values_list("pk", flat=True))
        missing = [pk for pk in ids if pk not in active]
        if missing:
            raise InvalidScheduleError(details={"rotation": "Pick active users only.", "user_ids": missing})
    return ids


def _reload(schedule: FiveSSchedule) -> FiveSSchedule:
    from core.labs.features.five_s_audit.queries.schedules import schedule_queryset, with_rotation_users

    return with_rotation_users([schedule_queryset().get(pk=schedule.pk)])[0]


def _lock_usable_template(template_id: int, target_kind: str) -> None:
    """The checklist must be active, published and allowed for this kind of target.

    Race guard: the template row lock, which switching a checklist off and retiring its version also take before they
    look for active schedules.
    """
    if FiveSTemplate.objects.select_for_update().filter(pk=template_id).first() is None:
        raise FiveSTemplateNotFoundError()
    published_version(template_id, target_kind)


def create_schedule(command: CreateScheduleInput, *, actor: Any) -> FiveSSchedule:
    ensure_can_manage(five_s_actor(actor))
    rotation = _validate(command.cadence, command.lead_days, command.rotation)
    target = get_target(command.target_kind, command.target_id)
    schedule = FiveSSchedule(
        target_kind=command.target_kind,
        template_id=command.template_id,
        cadence=command.cadence,
        start_date=command.start_date,
        next_due_date=command.start_date,
        lead_days=command.lead_days,
        rotation=rotation,
    )
    setattr(schedule, f"target_{command.target_kind}", target)
    with transaction.atomic():
        _lock_usable_template(command.template_id, command.target_kind)
        try:
            with transaction.atomic():
                schedule.save(actor=actor)
        except IntegrityError as exc:
            constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)
            if constraint in _SCHEDULE_CONSTRAINTS:
                raise FiveSScheduleExistsError() from exc
            raise
    return _reload(schedule)


def update_schedule(command: UpdateScheduleInput, *, actor: Any) -> FiveSSchedule:
    """Change cadence, lead days, rotation or the next due date, or switch it off (open audits stay)."""
    ensure_can_manage(five_s_actor(actor))
    with transaction.atomic():
        schedule = FiveSSchedule.objects.select_for_update().filter(pk=command.schedule_id).first()
        if schedule is None:
            raise FiveSScheduleNotFoundError()
        cadence = command.cadence or schedule.cadence
        lead_days = schedule.lead_days if command.lead_days is None else command.lead_days
        rotation = schedule.rotation if command.rotation is _UNSET else list(command.rotation or [])
        schedule.rotation = _validate(cadence, lead_days, rotation)
        schedule.cadence = cadence
        schedule.lead_days = lead_days
        if command.rotation is not _UNSET:
            schedule.rotation_index = 0
        if command.next_due_date is not None and command.next_due_date != schedule.next_due_date:
            # The rhythm starts again from the date the manager picked, so later months keep its day (``_following``).
            schedule.next_due_date = schedule.start_date = command.next_due_date
        if command.is_active is not None:
            if command.is_active and not schedule.is_active:
                _lock_usable_template(schedule.template_id, schedule.target_kind)
            schedule.is_active = command.is_active
        try:
            with transaction.atomic():
                schedule.save(actor=actor)
        except IntegrityError as exc:
            constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)
            if constraint in _SCHEDULE_CONSTRAINTS:
                raise FiveSScheduleExistsError() from exc
            raise
    return _reload(schedule)


def deactivate_schedule(schedule_id: int, *, actor: Any) -> None:
    update_schedule(UpdateScheduleInput(schedule_id=schedule_id, is_active=False), actor=actor)


# --- Tick ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TickResult:
    expired: int
    created: int
    skipped: int


def _next_auditor(schedule: FiveSSchedule, target: Any) -> tuple[Any, int]:
    """The next active user in the rotation (advancing past inactive ones), or the target's owner."""
    users = get_user_model().objects.in_bulk([int(pk) for pk in schedule.rotation])
    size = len(schedule.rotation)
    for step in range(size):
        index = (schedule.rotation_index + step) % size
        user = users.get(int(schedule.rotation[index]))
        if user is not None and user.is_active:
            return user, (index + 1) % size
    owner = getattr(target, "owner", None)
    if owner is not None and owner.is_active:
        return owner, schedule.rotation_index
    return None, schedule.rotation_index


def _expiry_days() -> int:
    return int(getattr(settings, "FIVE_S_SCHEDULED_EXPIRY_DAYS", 14))


def _expire_scheduled(today: date) -> int:
    """I7: a scheduled audit more than FIVE_S_SCHEDULED_EXPIRY_DAYS past due is cancelled as expired."""
    cutoff = today - timedelta(days=_expiry_days())
    expired = 0
    stale = list(
        FiveSAudit.objects.filter(status=FiveSAuditStatus.SCHEDULED, due_date__lt=cutoff)
        .values_list("pk", "schedule_id")
        .order_by("pk")[:TICK_BATCH]
    )
    for audit_id, schedule_id in stale:
        with transaction.atomic():
            if schedule_id is not None:
                FiveSSchedule.objects.select_for_update().filter(pk=schedule_id).first()
            audit = (
                FiveSAudit.objects.select_for_update(no_key=True)
                .filter(pk=audit_id, status=FiveSAuditStatus.SCHEDULED)
                .first()
            )
            if audit is None:
                continue
            audit.status = FiveSAuditStatus.CANCELLED
            audit.cancelled_at = timezone.now()
            audit.cancel_reason = "expired"
            audit.save(update_fields=["status", "cancelled_at", "cancel_reason", "modified"])
            if schedule_id is not None:
                FiveSSchedule.objects.filter(pk=schedule_id).update(missed_count=F("missed_count") + 1)
            expired += 1
            logger.info("five_s.audit.expired", extra={"audit_uid": str(audit.uid)})
    return expired


def _following(schedule: FiveSSchedule, due: date) -> date:
    return next_due(due, schedule.cadence, anchor_day=schedule.start_date.day)


def _current_period(schedule: FiveSSchedule, today: date) -> date:
    """The schedule's due date, moved past periods that a later one already replaced (never piling up audits)."""
    due = schedule.next_due_date
    while (following := _following(schedule, due)) <= today:
        due = following
    return due


def _advance(schedule: FiveSSchedule, due: date, today: date) -> None:
    following = _following(schedule, due)
    while following <= today:
        following = _following(schedule, following)
    schedule.next_due_date = following
    schedule.save(update_fields=["next_due_date", "rotation_index", "modified"])


def _create_due_audit(schedule: FiveSSchedule, today: date) -> bool:
    """Create the scheduled audit for ``schedule.next_due_date`` and advance the schedule (lock held)."""
    kind = schedule.target_kind
    target = getattr(schedule, f"target_{kind}")
    due = _current_period(schedule, today)
    created = False
    if due < today - timedelta(days=_expiry_days()):
        # The whole window has passed (worker down, schedule paused): an audit would expire at the next tick.
        logger.warning("five_s.schedule.skipped", extra={"schedule_id": schedule.pk, "reason": "period_expired"})
        _advance(schedule, due, today)
        return False
    auditor, next_index = _next_auditor(schedule, target)
    try:
        version = published_version(schedule.template_id, kind)
    except FiveSAuditError:
        version = None
    if auditor is None or version is None:
        logger.warning(
            "five_s.schedule.skipped",
            extra={"schedule_id": schedule.pk, "reason": "no_auditor" if auditor is None else "no_published_version"},
        )
    else:
        audit = FiveSAudit(
            target_kind=kind,
            template_version=version,
            schedule=schedule,
            due_date=due,
            status=FiveSAuditStatus.SCHEDULED,
            entry_mode=FiveSEntryMode.PAPER,
            auditor=auditor,
            previous_audit_id=previous_audit_id(kind, target.pk),
        )
        setattr(audit, f"target_{kind}", target)
        try:
            with transaction.atomic():
                audit.save()
                snapshot_answers(audit, version)
                compute_start_hints(audit)
            created = True
        except IntegrityError as exc:
            constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)
            if constraint not in OPEN_CONSTRAINTS and constraint != "five_s_audit_schedule_due_uniq":
                raise
            # The target already has an open audit, or this period was created before: nothing new to do.
        if created:
            schedule.rotation_index = next_index
            notify(
                [auditor.pk],
                actor_id=None,
                message=f"5S audit for you: {target_name(audit)}, due {due:%d %b %Y}",
                details="Print the sheet, or start it on a company tablet when you walk the place.",
                action_path=audit_path(audit.pk, "sheet"),
                message_type=Notification.INFO,
            )
            logger.info("five_s.audit.scheduled", extra={"audit_uid": str(audit.uid), "schedule_id": schedule.pk})
    _advance(schedule, due, today)
    return created


def _place_exists() -> Q:
    """The room, station or bench is not deleted. Its schedule waits, and goes on if the place is restored."""
    return (
        Q(target_room__deleted_at__isnull=True)
        & Q(target_station__deleted_at__isnull=True)
        & Q(target_bench__deleted_at__isnull=True)
    )


def tick_schedules(*, today: date | None = None) -> TickResult:
    today = today or timezone.localdate()
    expired = _expire_scheduled(today)
    created = skipped = 0
    candidates = list(
        FiveSSchedule.objects.filter(
            _place_exists(), is_active=True, next_due_date__lte=today + timedelta(days=MAX_LEAD_DAYS)
        )
        .order_by("next_due_date", "pk")
        .values_list("pk", flat=True)[: TICK_BATCH * 2]
    )
    processed = 0
    for schedule_id in candidates:
        if processed >= TICK_BATCH:
            break
        with transaction.atomic():
            schedule = (
                FiveSSchedule.objects.select_for_update(skip_locked=True, of=("self",))
                .select_related("target_room__owner", "target_station__owner", "target_bench__owner")
                .filter(_place_exists(), pk=schedule_id, is_active=True)
                .first()
            )
            if schedule is None or schedule.next_due_date - timedelta(days=schedule.lead_days) > today:
                continue
            processed += 1
            if _create_due_audit(schedule, today):
                created += 1
            else:
                skipped += 1
    return TickResult(expired=expired, created=created, skipped=skipped)


# --- Entry reminders -----------------------------------------------------------------------------------------


def entry_reminder_path(audit_id: int, today: date) -> str:
    return f"{audit_path(audit_id, 'enter')}?reminded={today.isoformat()}"


def remind_entries(*, today: date | None = None) -> int:
    """A printed paper audit not entered after FIVE_S_ENTRY_REMINDER_DAYS reminds its auditor once a day."""
    today = today or timezone.localdate()
    days = int(getattr(settings, "FIVE_S_ENTRY_REMINDER_DAYS", 2))
    cutoff = timezone.now() - timedelta(days=days)
    audits = list(
        FiveSAudit.objects.select_related("target_room", "target_station", "target_bench")
        .filter(
            status=FiveSAuditStatus.IN_PROGRESS,
            entry_mode=FiveSEntryMode.PAPER,
            sheet_printed_at__isnull=False,
            sheet_printed_at__lte=cutoff,
        )
        .order_by("pk")[:2000]
    )
    sent = 0
    with transaction.atomic():
        for audit in audits:
            path = entry_reminder_path(audit.pk, today)
            if Notification.objects.filter(target_user_id=audit.auditor_id, action_path=path).exists():
                continue
            printed = timezone.localdate(audit.sheet_printed_at)
            notify(
                [audit.auditor_id],
                actor_id=None,
                message=f"5S results to enter: {target_name(audit)}",
                details=f"The sheet was printed on {printed:%d %b %Y}. Enter the scores and photos when you can.",
                action_path=path,
                message_type=Notification.INFO,
            )
            sent += 1
    return sent


__all__ = [
    "CreateScheduleInput",
    "TickResult",
    "UpdateScheduleInput",
    "add_months",
    "create_schedule",
    "deactivate_schedule",
    "next_due",
    "remind_entries",
    "tick_schedules",
    "update_schedule",
]
