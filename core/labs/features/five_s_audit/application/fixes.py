"""Fix commands (spec "Fix lifecycle"): raise, edit, complete with an after photo, verify, reopen and cancel.

Lock order is the feature's: the audit row first, then the fix. Every transition appends a ``FiveSFixEvent``.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from core.labs.features.five_s_audit.application.access import five_s_actor, target_owner_id
from core.labs.features.five_s_audit.application.audits import lock_audit
from core.labs.features.five_s_audit.application.notifications import (
    notify_fix_assigned,
    notify_fix_done,
    notify_fix_reopened,
    target_name,
    user_name,
)
from core.labs.features.five_s_audit.application.policies import (
    FiveSActor,
    can_read_fix,
    ensure_can_cancel_fix,
    ensure_can_complete_fix,
    ensure_can_edit_fix,
    ensure_can_raise_fix,
    ensure_can_reopen_fix,
    ensure_can_verify_fix,
)
from core.labs.features.five_s_audit.exceptions import (
    AfterPhotoRequiredError,
    FiveSAnswerNotFoundError,
    FiveSAuditClosedError,
    FiveSFixClosedError,
    FiveSFixNotFoundError,
    FiveSPermissionDeniedError,
    FiveSTicketError,
    FiveSUserNotFoundError,
    FixCommentRequiredError,
    FixDueDateInvalidError,
    InvalidAnswerError,
    InvalidFiveSFixTransitionError,
    RedTagDecisionRequiredError,
)
from core.labs.models.auditing.five_s import (
    FiveSAnswer,
    FiveSAudit,
    FiveSAuditStatus,
    FiveSFix,
    FiveSFixEvent,
    FiveSFixEventKind,
    FiveSFixKind,
    FiveSFixStatus,
    FiveSPhoto,
    FiveSPhotoKind,
    FiveSRedTagDecision,
    is_allowed_five_s_fix_transition,
)

logger = logging.getLogger(__name__)

_TARGET_FKS = ("target_room", "target_station", "target_bench")
#: Fixes are raised on audits that were walked: while entering, after submit and after review.
FIX_AUDIT_STATUSES = frozenset({FiveSAuditStatus.IN_PROGRESS, FiveSAuditStatus.SUBMITTED, FiveSAuditStatus.REVIEWED})
REPEATED_RAISE_WINDOW = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class RaiseFixInput:
    audit_id: int
    answer_id: int
    title: str
    owner_id: int
    due_date: date
    kind: str = FiveSFixKind.FIX
    description: str = ""
    resource_uid: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class UpdateFixInput:
    fix_id: int
    title: str | None = None
    description: str | None = None
    owner_id: int | None = None
    due_date: date | None = None


@dataclass(frozen=True, slots=True)
class CompleteFixInput:
    fix_id: int
    note: str = ""
    red_tag_decision: str = ""


@dataclass(frozen=True, slots=True)
class FixCommentInput:
    fix_id: int
    comment: str = ""


def _active_user(user_id: int) -> Any:
    user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
    if user is None:
        raise FiveSUserNotFoundError(details={"owner_id": "Pick an active user."})
    return user


def _check_due_date(due_date: date) -> None:
    if due_date < timezone.localdate():
        raise FixDueDateInvalidError(details={"due_date": "Pick today or a later day."})


def _event(fix: FiveSFix, kind: str, *, actor: Any, comment: str = "") -> None:
    FiveSFixEvent.objects.create(fix=fix, event=kind, actor=actor, comment=comment[:2000], at=timezone.now())


def lock_fix(fix_id: int, *, actor: FiveSActor) -> tuple[FiveSAudit, FiveSFix]:
    """Lock the fix's audit, then the fix; hide fixes the actor may not read (the fix owner always may)."""
    audit_id = FiveSFix.objects.filter(pk=fix_id).values_list("audit_id", flat=True).first()
    if audit_id is None:
        raise FiveSFixNotFoundError()
    audit = (
        FiveSAudit.objects.select_for_update(of=("self",), no_key=True).select_related(*_TARGET_FKS).get(pk=audit_id)
    )
    fix = FiveSFix.objects.select_for_update().filter(pk=fix_id).first()
    if fix is None or not can_read_fix(
        actor, auditor_id=audit.auditor_id, target_owner_id=target_owner_id(audit), fix_owner_id=fix.owner_id
    ):
        raise FiveSFixNotFoundError()
    return audit, fix


def _ensure_audit_live(audit: FiveSAudit) -> None:
    """I2: a fix of a cancelled audit does not move any more."""
    if audit.status == FiveSAuditStatus.CANCELLED:
        raise FiveSAuditClosedError("The audit this fix belongs to was cancelled, so the fix cannot be changed.")


def _transition(fix: FiveSFix, target: str) -> None:
    if not is_allowed_five_s_fix_transition(current=fix.status, target=target):
        raise InvalidFiveSFixTransitionError()
    fix.status = target


def reload_fix(fix: FiveSFix) -> FiveSFix:
    from core.labs.features.five_s_audit.queries.fixes import fix_queryset, with_detail

    return with_detail(fix_queryset().get(pk=fix.pk))


def _just_raised(command: RaiseFixInput, *, title: str, actor: Any) -> FiveSFix | None:
    """The same open fix raised by the same person moments ago (AC10: a double click or a retry never doubles it).

    Race guard: the audit row lock the caller holds.
    """
    return FiveSFix.objects.filter(
        audit_id=command.audit_id,
        answer_id=command.answer_id,
        kind=command.kind,
        title=title,
        description=command.description.strip(),
        owner_id=command.owner_id,
        due_date=command.due_date,
        status=FiveSFixStatus.OPEN,
        creator=actor,
        created__gte=timezone.now() - REPEATED_RAISE_WINDOW,
    ).first()


def raise_fix(command: RaiseFixInput, *, actor: Any) -> FiveSFix:
    """Raise a fix (or red tag) from one answer of a walked audit and tell its owner."""
    facts = five_s_actor(actor)
    title = command.title.strip()
    if not title:
        raise InvalidAnswerError(details={"title": "Say what needs fixing."})
    if command.kind not in FiveSFixKind.values:
        raise InvalidAnswerError(details={"kind": "Use fix or red_tag."})
    _check_due_date(command.due_date)
    owner = _active_user(command.owner_id)
    with transaction.atomic():
        audit = lock_audit(command.audit_id, actor=facts)
        ensure_can_raise_fix(facts, auditor_id=audit.auditor_id)
        if audit.status not in FIX_AUDIT_STATUSES:
            raise FiveSAuditClosedError("Fixes are raised on audits that are being entered or were submitted.")
        if not FiveSAnswer.objects.filter(pk=command.answer_id, audit=audit).exists():
            raise FiveSAnswerNotFoundError()
        repeated = _just_raised(command, title=title[:160], actor=actor)
        if repeated is not None:
            return reload_fix(repeated)
        fix = FiveSFix(
            audit=audit,
            answer_id=command.answer_id,
            kind=command.kind,
            title=title[:160],
            description=command.description.strip(),
            owner=owner,
            due_date=command.due_date,
            resource_uid=command.resource_uid if command.kind == FiveSFixKind.RED_TAG else None,
        )
        fix.save(actor=actor)
        _event(fix, FiveSFixEventKind.RAISED, actor=actor)
        notify_fix_assigned(fix, audit, actor=actor)
    logger.info("five_s.fix.raised", extra={"fix_uid": str(fix.uid), "audit_uid": str(audit.uid)})
    return reload_fix(fix)


def update_fix(command: UpdateFixInput, *, actor: Any) -> FiveSFix:
    """Change the title, description, owner or due date of an open fix; a new owner is told."""
    facts = five_s_actor(actor)
    with transaction.atomic():
        audit, fix = lock_fix(command.fix_id, actor=facts)
        ensure_can_edit_fix(facts, auditor_id=audit.auditor_id, raised_by_id=fix.creator_id)
        if fix.status != FiveSFixStatus.OPEN:
            raise FiveSFixClosedError()
        fields: list[str] = []
        reassigned = False
        if command.title is not None:
            title = command.title.strip()
            if not title:
                raise InvalidAnswerError(details={"title": "Say what needs fixing."})
            fix.title = title[:160]
            fields.append("title")
        if command.description is not None:
            fix.description = command.description.strip()
            fields.append("description")
        if command.due_date is not None and command.due_date != fix.due_date:
            _check_due_date(command.due_date)
            fix.due_date = command.due_date
            fields.append("due_date")
        if command.owner_id is not None and command.owner_id != fix.owner_id:
            fix.owner = _active_user(command.owner_id)
            fields.append("owner")
            reassigned = True
        if fields:
            fix.save(actor=actor, update_fields=[*fields, "modified"])
            _event(fix, FiveSFixEventKind.UPDATED, actor=actor)
        if reassigned:
            notify_fix_assigned(fix, audit, actor=actor)
    return reload_fix(fix)


def complete_fix(command: CompleteFixInput, *, actor: Any) -> FiveSFix:
    """``open -> done``: needs an after photo (I8) and, for a red tag, a decision (I10). Never changes a resource."""
    facts = five_s_actor(actor)
    with transaction.atomic():
        audit, fix = lock_fix(command.fix_id, actor=facts)
        ensure_can_complete_fix(facts, fix_owner_id=fix.owner_id)
        if fix.status == FiveSFixStatus.DONE:
            return reload_fix(fix)
        _transition(fix, FiveSFixStatus.DONE)
        if not FiveSPhoto.objects.filter(fix=fix, kind=FiveSPhotoKind.AFTER, deleted_at__isnull=True).exists():
            raise AfterPhotoRequiredError()
        fields = ["status", "completed_at", "completed_by", "modified"]
        if fix.kind == FiveSFixKind.RED_TAG:
            if command.red_tag_decision not in FiveSRedTagDecision.values:
                raise RedTagDecisionRequiredError()
            fix.red_tag_decision = command.red_tag_decision
            fields.append("red_tag_decision")
        fix.completed_at = timezone.now()
        fix.completed_by = actor
        fix.save(actor=actor, update_fields=fields)
        _event(fix, FiveSFixEventKind.COMPLETED, actor=actor, comment=command.note.strip())
        notify_fix_done(fix, audit, actor=actor, owner_id=target_owner_id(audit))
    logger.info("five_s.fix.completed", extra={"fix_uid": str(fix.uid)})
    return reload_fix(fix)


def verify_fix(fix_id: int, *, actor: Any) -> FiveSFix:
    """``done -> verified`` by someone other than the person who did it (I9)."""
    facts = five_s_actor(actor)
    with transaction.atomic():
        audit, fix = lock_fix(fix_id, actor=facts)
        ensure_can_verify_fix(
            facts,
            auditor_id=audit.auditor_id,
            target_owner_id=target_owner_id(audit),
            completed_by_id=fix.completed_by_id,
        )
        if fix.status == FiveSFixStatus.VERIFIED:
            return reload_fix(fix)
        _ensure_audit_live(audit)
        _transition(fix, FiveSFixStatus.VERIFIED)
        fix.verified_at = timezone.now()
        fix.verified_by = actor
        fix.save(actor=actor, update_fields=["status", "verified_at", "verified_by", "modified"])
        _event(fix, FiveSFixEventKind.VERIFIED, actor=actor)
    logger.info("five_s.fix.verified", extra={"fix_uid": str(fix.uid)})
    return reload_fix(fix)


def reopen_fix(command: FixCommentInput, *, actor: Any) -> FiveSFix:
    """``done | verified -> open`` with a reason; the owner is told."""
    facts = five_s_actor(actor)
    comment = command.comment.strip()
    if not comment:
        raise FixCommentRequiredError(details={"comment": "Say what is still wrong."})
    with transaction.atomic():
        audit, fix = lock_fix(command.fix_id, actor=facts)
        ensure_can_reopen_fix(facts, auditor_id=audit.auditor_id, target_owner_id=target_owner_id(audit))
        _ensure_audit_live(audit)
        _transition(fix, FiveSFixStatus.OPEN)
        fix.reopened_count += 1
        fix.last_comment = comment
        fix.completed_at = None
        fix.completed_by = None
        fix.verified_at = None
        fix.verified_by = None
        fix.red_tag_decision = ""
        fix.save(
            actor=actor,
            update_fields=[
                "status",
                "reopened_count",
                "last_comment",
                "completed_at",
                "completed_by",
                "verified_at",
                "verified_by",
                "red_tag_decision",
                "modified",
            ],
        )
        _event(fix, FiveSFixEventKind.REOPENED, actor=actor, comment=comment)
        notify_fix_reopened(fix, audit, actor=actor)
    logger.info("five_s.fix.reopened", extra={"fix_uid": str(fix.uid)})
    return reload_fix(fix)


def cancel_fix(command: FixCommentInput, *, actor: Any) -> FiveSFix:
    """``open -> cancelled`` with a reason (raised by mistake, duplicate)."""
    facts = five_s_actor(actor)
    comment = command.comment.strip()
    if not comment:
        raise FixCommentRequiredError(details={"comment": "Say why the fix is no longer needed."})
    with transaction.atomic():
        audit, fix = lock_fix(command.fix_id, actor=facts)
        ensure_can_cancel_fix(facts, auditor_id=audit.auditor_id, raised_by_id=fix.creator_id)
        if fix.status == FiveSFixStatus.CANCELLED:
            return reload_fix(fix)
        _transition(fix, FiveSFixStatus.CANCELLED)
        fix.last_comment = comment
        fix.save(actor=actor, update_fields=["status", "last_comment", "modified"])
        _event(fix, FiveSFixEventKind.CANCELLED, actor=actor, comment=comment)
    logger.info("five_s.fix.cancelled", extra={"fix_uid": str(fix.uid)})
    return reload_fix(fix)


def cancel_open_fixes(audit: FiveSAudit, *, actor: Any) -> int:
    """Cancel the open fixes of an audit that is being cancelled (call with the audit locked)."""
    comment = "The audit was cancelled."
    fixes = list(FiveSFix.objects.select_for_update().filter(audit=audit, status=FiveSFixStatus.OPEN).order_by("pk"))
    for fix in fixes:
        _transition(fix, FiveSFixStatus.CANCELLED)
        fix.last_comment = comment
        fix.save(actor=actor, update_fields=["status", "last_comment", "modified"])
        _event(fix, FiveSFixEventKind.CANCELLED, actor=actor, comment=comment)
    return len(fixes)


def raise_ticket(fix_id: int, *, actor: Any) -> FiveSFix:
    """Open a Support Desk ticket for a fix that needs facilities or IT (5S managers), linked to the place.

    A fix holds one ticket: asking again returns the fix with its ticket. The ticket carries the fix title, the
    check and the due date, never remarks or photos.
    """
    from core.service_desk.features.tickets.public import CreateTicketInput, ServiceDeskError, create_ticket

    facts = five_s_actor(actor)
    if not facts.can_manage:
        raise FiveSPermissionDeniedError("Only a 5S manager can open a Support Desk ticket for a fix.")
    with transaction.atomic():
        audit, fix = lock_fix(fix_id, actor=facts)
        if fix.ticket_key:
            return reload_fix(fix)
        if fix.status in (FiveSFixStatus.VERIFIED, FiveSFixStatus.CANCELLED):
            raise FiveSFixClosedError()
        _ensure_audit_live(audit)
        place = target_name(audit)
        answer = fix.answer
        description = (
            f"Raised from a 5S audit of {place}.\n\n"
            f"Fix: {fix.title}\nCheck: {answer.prompt}\nDue: {fix.due_date:%d %b %Y}\n"
            f"Owner in Lab Mango: {user_name(fix.owner)}\n\n"
            f"{fix.description}".rstrip()
        )
        try:
            ticket = create_ticket(
                CreateTicketInput(
                    subject=f"5S fix at {place}: {fix.title}"[:200],
                    description=description,
                    linked_resources=((audit.target_kind, str(audit.target_id)),),
                    idempotency_key=f"five-s-fix:{fix.uid}",
                    page_path=f"/five-s/fixes?open={fix.pk}",
                    due_date=fix.due_date,
                ),
                actor=actor,
            )
        except ServiceDeskError as exc:
            raise FiveSTicketError(str(exc) or FiveSTicketError.default_message) from exc
        fix.ticket_key = ticket.key
        fix.save(actor=actor, update_fields=["ticket_key", "modified"])
        _event(fix, FiveSFixEventKind.UPDATED, actor=actor, comment=f"Support Desk ticket {ticket.key}")
    logger.info("five_s.fix.ticket_raised", extra={"fix_uid": str(fix.uid), "ticket_key": fix.ticket_key})
    return reload_fix(fix)


__all__ = [
    "FIX_AUDIT_STATUSES",
    "CompleteFixInput",
    "FixCommentInput",
    "RaiseFixInput",
    "UpdateFixInput",
    "cancel_fix",
    "cancel_open_fixes",
    "complete_fix",
    "lock_fix",
    "raise_fix",
    "raise_ticket",
    "reopen_fix",
    "update_fix",
    "verify_fix",
]
