"""Audit commands: start, edit, answer, mark the sheet printed, and begin a scheduled audit.

Lock order everywhere in this feature: FiveSSchedule -> FiveSAudit -> FiveSAnswer (by pk) -> FiveSPhoto / FiveSFix.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from core.labs.features.five_s_audit.application.access import five_s_actor, target_owner_id
from core.labs.features.five_s_audit.application.hints import compute_start_hints
from core.labs.features.five_s_audit.application.policies import (
    FiveSActor,
    can_read_audit,
    ensure_can_enter,
    ensure_can_start,
)
from core.labs.features.five_s_audit.exceptions import (
    ConductedOnInvalidError,
    FiveSAnswerNotFoundError,
    FiveSAuditClosedError,
    FiveSAuditNotFoundError,
    FiveSAuditOpenError,
    FiveSTemplateNotFoundError,
    InvalidAnswerError,
    InvalidFiveSAuditTransitionError,
    TargetKindNotAllowedError,
    TemplateNotPublishedError,
)
from core.labs.features.five_s_audit.queries import detail_queryset, get_target, get_target_by_uid
from core.labs.models.auditing.five_s import (
    OPEN_AUDIT_STATUSES,
    SCORED_AUDIT_STATUSES,
    FiveSAnswer,
    FiveSAudit,
    FiveSAuditStatus,
    FiveSCheck,
    FiveSEntryMode,
    FiveSPhoto,
    FiveSTemplate,
    FiveSTemplateVersion,
    FiveSTemplateVersionStatus,
    is_allowed_five_s_audit_transition,
)

OPEN_CONSTRAINTS = frozenset(
    {"five_s_audit_one_open_per_room", "five_s_audit_one_open_per_station", "five_s_audit_one_open_per_bench"}
)
_TARGET_FKS = ("target_room", "target_station", "target_bench")
MISMATCH_TOLERANCE_DAYS = 1


@dataclass(frozen=True, slots=True)
class StartAuditInput:
    template_id: int
    entry_mode: str
    target_kind: str | None = None
    target_id: int | None = None
    target_uid: uuid.UUID | None = None
    notes: str = ""


@dataclass(frozen=True, slots=True)
class UpdateAuditInput:
    audit_id: int
    notes: str | None = None
    conducted_date: date | None = None
    entry_mode: str | None = None


@dataclass(frozen=True, slots=True)
class SaveAnswerInput:
    audit_id: int
    answer_id: int
    score: int | None
    not_applicable: bool = False
    remark: str = ""


def lock_audit(audit_id: int, *, actor: FiveSActor) -> FiveSAudit:
    """Lock the audit row (first in the feature's lock order) and hide audits the actor cannot read.

    ``no_key``: a new audit of the same target refers to this one as its previous audit, and that reference must not
    wait for this lock. With a full lock, sending an audit back while another starts is a deadlock (I1 index).
    """
    audit = (
        FiveSAudit.objects.select_for_update(of=("self",), no_key=True)
        .select_related(*_TARGET_FKS)
        .filter(pk=audit_id)
        .first()
    )
    if audit is None or not can_read_audit(actor, auditor_id=audit.auditor_id, target_owner_id=target_owner_id(audit)):
        raise FiveSAuditNotFoundError()
    return audit


def ensure_in_progress(audit: FiveSAudit) -> None:
    if audit.status != FiveSAuditStatus.IN_PROGRESS:
        raise FiveSAuditClosedError()


def reload_audit(audit: FiveSAudit) -> FiveSAudit:
    return detail_queryset().get(pk=audit.pk)


def photo_time_mismatch(taken_at: Any, conducted_date: date | None) -> bool:
    """A photo not taken within a day of the walk date is flagged (never rejected: camera clocks drift)."""
    if conducted_date is None or taken_at is None:
        return False
    taken_on = timezone.localtime(taken_at).date()
    return abs((taken_on - conducted_date).days) > MISMATCH_TOLERANCE_DAYS


def refresh_time_mismatch(audit: FiveSAudit) -> None:
    """Recompute ``time_mismatch`` for the audit's live photos (call with the audit locked)."""
    photos = list(
        FiveSPhoto.objects.filter(audit=audit, deleted_at__isnull=True).only("id", "taken_at", "time_mismatch")
    )
    changed = []
    for photo in photos:
        flag = photo_time_mismatch(photo.taken_at, audit.conducted_date)
        if flag != photo.time_mismatch:
            photo.time_mismatch = flag
            changed.append(photo)
    if changed:
        FiveSPhoto.objects.bulk_update(changed, ["time_mismatch"])


def validate_conducted_date(value: date, *, started_on: date) -> None:
    """I12: not in the future and not more than one day before the audit started."""
    if value > timezone.localdate() or value < started_on - timedelta(days=1):
        raise ConductedOnInvalidError()


def published_version(template_id: int, target_kind: str) -> FiveSTemplateVersion:
    template = FiveSTemplate.objects.filter(pk=template_id).first()
    if template is None:
        raise FiveSTemplateNotFoundError()
    if target_kind not in template.target_kinds:
        raise TargetKindNotAllowedError()
    version = FiveSTemplateVersion.objects.filter(
        template=template, status=FiveSTemplateVersionStatus.PUBLISHED
    ).first()
    if version is None or not template.is_active:
        raise TemplateNotPublishedError()
    return version


def previous_audit_id(kind: str, target_id: int) -> int | None:
    return (
        FiveSAudit.objects.filter(**{f"target_{kind}_id": target_id}, status__in=SCORED_AUDIT_STATUSES)
        .order_by(F("conducted_date").desc(nulls_last=True), F("submitted_at").desc(nulls_last=True), "-id")
        .values_list("id", flat=True)
        .first()
    )


def save_as_open_audit(audit: FiveSAudit, *, actor: Any, update_fields: list[str] | None = None) -> None:
    """Save an audit that becomes its target's one open audit (I1), in a savepoint.

    Race guard: the partial unique ``five_s_audit_one_open_per_*``; losing answers ``409 five_s_audit_open`` with the
    id of the audit that is open.
    """
    try:
        with transaction.atomic():
            audit.save(actor=actor, update_fields=update_fields)
    except IntegrityError as exc:
        constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)
        if constraint not in OPEN_CONSTRAINTS:
            raise
        open_id = _open_audit_id(audit.target_kind, audit.target_id)
        raise FiveSAuditOpenError(details={"open_audit_id": str(open_id or "")}) from exc


def _open_audit_id(kind: str, target_id: int | None) -> int | None:
    return (
        FiveSAudit.objects.filter(**{f"target_{kind}_id": target_id}, status__in=OPEN_AUDIT_STATUSES)
        .values_list("id", flat=True)
        .first()
    )


def snapshot_answers(audit: FiveSAudit, version: FiveSTemplateVersion) -> None:
    """Copy the version's checks into the audit's answers (AC7: later template changes never touch this audit)."""
    checks = FiveSCheck.objects.filter(version=version).order_by("pillar", "position")
    FiveSAnswer.objects.bulk_create(
        [
            FiveSAnswer(
                audit=audit,
                template_check=check,
                pillar=check.pillar,
                position=check.position,
                prompt=check.prompt,
                guidance=check.guidance,
                weight=check.weight,
                photo_rule=check.photo_rule,
                is_critical=check.is_critical,
            )
            for check in checks
        ]
    )


def start_audit(command: StartAuditInput, *, actor: Any) -> FiveSAudit:
    """Start an audit of one target (AC1): snapshot the published checks into answers (AC7).

    Race guard: the partial unique ``five_s_audit_one_open_per_*`` (I1). A retried start finds the open audit
    and answers ``409 five_s_audit_open`` with its id, so a double click never creates two audits.
    """
    facts = five_s_actor(actor)
    if command.entry_mode not in FiveSEntryMode.values:
        raise InvalidAnswerError("Select live or paper entry.", details={"entry_mode": "Select live or paper."})
    if command.target_uid is not None:
        kind, target = get_target_by_uid(command.target_uid)
    else:
        kind = str(command.target_kind or "")
        target = get_target(kind, int(command.target_id or 0))
    ensure_can_start(facts, target_owner_id=getattr(target, "owner_id", None))
    version = published_version(command.template_id, kind)
    now = timezone.now()
    with transaction.atomic():
        audit = FiveSAudit(
            target_kind=kind,
            template_version=version,
            status=FiveSAuditStatus.IN_PROGRESS,
            entry_mode=command.entry_mode,
            conducted_date=timezone.localdate() if command.entry_mode == FiveSEntryMode.LIVE else None,
            auditor=actor,
            started_at=now,
            notes=command.notes.strip(),
            previous_audit_id=previous_audit_id(kind, target.pk),
        )
        setattr(audit, f"target_{kind}", target)
        save_as_open_audit(audit, actor=actor)
        snapshot_answers(audit, version)
        compute_start_hints(audit)
    return reload_audit(audit)


def update_audit(command: UpdateAuditInput, *, actor: Any) -> FiveSAudit:
    """Edit notes, the walk date or the entry mode while the audit is in progress (I13).

    Direct entry happens in the room, so switching to it without a walk date sets today.
    """
    facts = five_s_actor(actor)
    if command.entry_mode is not None and command.entry_mode not in FiveSEntryMode.values:
        raise InvalidAnswerError(details={"entry_mode": "Select live or paper."})
    with transaction.atomic():
        audit = lock_audit(command.audit_id, actor=facts)
        ensure_can_enter(facts, auditor_id=audit.auditor_id)
        ensure_in_progress(audit)
        fields = ["modified"]
        if command.notes is not None:
            audit.notes = command.notes.strip()
            fields.append("notes")
        if command.entry_mode is not None:
            audit.entry_mode = command.entry_mode
            fields.append("entry_mode")
        walk_changed = False
        walk_date = command.conducted_date
        if walk_date is None and command.entry_mode == FiveSEntryMode.LIVE and audit.conducted_date is None:
            walk_date = timezone.localdate()
        if walk_date is not None and walk_date != audit.conducted_date:
            started_on = timezone.localtime(audit.started_at or timezone.now()).date()
            validate_conducted_date(walk_date, started_on=started_on)
            audit.conducted_date = walk_date
            fields.append("conducted_date")
            walk_changed = True
        audit.save(actor=actor, update_fields=fields)
        if walk_changed:
            refresh_time_mismatch(audit)
    return reload_audit(audit)


def save_answer(command: SaveAnswerInput, *, actor: Any) -> FiveSAnswer:
    """Set one answer to the given state (PUT: repeating it leaves the same state). ``409`` when closed (I2)."""
    facts = five_s_actor(actor)
    if command.not_applicable and command.score is not None:
        raise InvalidAnswerError(details={"score": "Leave the score empty when the check is not applicable."})
    if command.score is not None and not 0 <= command.score <= 5:
        raise InvalidAnswerError(details={"score": "Score from 0 to 5."})
    with transaction.atomic():
        audit = lock_audit(command.audit_id, actor=facts)
        ensure_can_enter(facts, auditor_id=audit.auditor_id)
        ensure_in_progress(audit)
        answer = FiveSAnswer.objects.select_for_update().filter(pk=command.answer_id, audit=audit).first()
        if answer is None:
            raise FiveSAnswerNotFoundError()
        answer.score = command.score
        answer.not_applicable = command.not_applicable
        answer.remark = command.remark.strip()
        if answer.is_answered or answer.remark:
            answer.answered_by = actor
            answer.answered_at = timezone.now()
        answer.save(update_fields=["score", "not_applicable", "remark", "answered_by", "answered_at", "modified"])
    return FiveSAnswer.objects.select_related("answered_by").get(pk=answer.pk)


def mark_sheet_printed(audit_id: int, *, actor: Any) -> FiveSAudit:
    """Record the first print of the audit sheet and refresh its hints (AC12); a reprint keeps the first print time.

    Printing a scheduled audit's sheet starts it as paper entry: a printed audit waits for its results and never
    expires (I7).
    """
    facts = five_s_actor(actor)
    with transaction.atomic():
        audit = lock_audit(audit_id, actor=facts)
        ensure_can_enter(facts, auditor_id=audit.auditor_id)
        if audit.status not in OPEN_AUDIT_STATUSES:
            raise FiveSAuditClosedError()
        if audit.status == FiveSAuditStatus.SCHEDULED:
            _begin(audit, actor=actor, entry_mode=FiveSEntryMode.PAPER)
        else:
            compute_start_hints(audit)
        if audit.sheet_printed_at is None:
            audit.sheet_printed_at = timezone.now()
            audit.save(actor=actor, update_fields=["sheet_printed_at", "modified"])
    return reload_audit(audit)


def _begin(audit: FiveSAudit, *, actor: Any, entry_mode: str | None) -> None:
    """``scheduled -> in_progress`` with hints as of now (call with the audit locked)."""
    if not is_allowed_five_s_audit_transition(current=audit.status, target=FiveSAuditStatus.IN_PROGRESS):
        raise InvalidFiveSAuditTransitionError()
    audit.status = FiveSAuditStatus.IN_PROGRESS
    audit.started_at = timezone.now()
    fields = ["status", "started_at", "modified"]
    if entry_mode is not None:
        audit.entry_mode = entry_mode
        fields.append("entry_mode")
    if audit.entry_mode == FiveSEntryMode.LIVE and audit.conducted_date is None:
        audit.conducted_date = timezone.localdate()
        fields.append("conducted_date")
    audit.save(actor=actor, update_fields=fields)
    compute_start_hints(audit)


def begin_audit(audit_id: int, *, actor: Any, entry_mode: str | None = None) -> FiveSAudit:
    """``scheduled -> in_progress`` (a scheduled audit is started by its auditor); in progress is a no-op.

    ``entry_mode`` picks direct entry (walk date today) or paper; a scheduled audit starts as paper by default.
    """
    facts = five_s_actor(actor)
    if entry_mode is not None and entry_mode not in FiveSEntryMode.values:
        raise InvalidAnswerError("Select live or paper entry.", details={"entry_mode": "Select live or paper."})
    with transaction.atomic():
        audit = lock_audit(audit_id, actor=facts)
        ensure_can_enter(facts, auditor_id=audit.auditor_id)
        if audit.status == FiveSAuditStatus.SUBMITTED:
            raise InvalidFiveSAuditTransitionError("This audit was submitted; its reviewer can send it back.")
        if audit.status != FiveSAuditStatus.IN_PROGRESS:
            _begin(audit, actor=actor, entry_mode=entry_mode)
    return reload_audit(audit)


__all__ = [
    "MISMATCH_TOLERANCE_DAYS",
    "OPEN_CONSTRAINTS",
    "previous_audit_id",
    "published_version",
    "snapshot_answers",
    "SaveAnswerInput",
    "StartAuditInput",
    "UpdateAuditInput",
    "begin_audit",
    "ensure_in_progress",
    "lock_audit",
    "mark_sheet_printed",
    "photo_time_mismatch",
    "refresh_time_mismatch",
    "reload_audit",
    "save_answer",
    "save_as_open_audit",
    "start_audit",
    "update_audit",
    "validate_conducted_date",
]
