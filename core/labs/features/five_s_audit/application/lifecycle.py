"""Audit lifecycle commands: submit (scores frozen), review (approve or send back once) and cancel."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from typing import Any

from django.db import transaction
from django.utils import timezone

from core.common.domain.errors import DetailMessage
from core.labs.features.five_s_audit.application.access import five_s_actor, target_owner_id
from core.labs.features.five_s_audit.application.audits import (
    ensure_in_progress,
    lock_audit,
    refresh_time_mismatch,
    reload_audit,
    save_as_open_audit,
    validate_conducted_date,
)
from core.labs.features.five_s_audit.application.fixes import cancel_open_fixes
from core.labs.features.five_s_audit.application.hints import compute_submit_hints
from core.labs.features.five_s_audit.application.notifications import notify_audit_returned, notify_audit_submitted
from core.labs.features.five_s_audit.application.policies import (
    ensure_can_cancel,
    ensure_can_review,
    ensure_can_submit,
    reviews_own_audit,
)
from core.labs.features.five_s_audit.application.scoring import ScoredAnswer, score_audit
from core.labs.features.five_s_audit.exceptions import (
    AnswersMissingError,
    ConductedOnRequiredError,
    FiveSAuditReturnLimitError,
    InvalidAnswerError,
    InvalidFiveSAuditTransitionError,
    PhotoRequiredError,
)
from core.labs.models.auditing.five_s import (
    PILLAR_ORDER,
    SCORED_AUDIT_STATUSES,
    FiveSAnswer,
    FiveSAudit,
    FiveSAuditStatus,
    FiveSPhoto,
    FiveSPhotoKind,
    FiveSPhotoRule,
    is_allowed_five_s_audit_transition,
)

logger = logging.getLogger(__name__)

REVIEW_APPROVE = "approve"
REVIEW_RETURN = "return"


@dataclass(frozen=True, slots=True)
class SubmitAuditInput:
    audit_id: int
    conducted_date: date | None = None


@dataclass(frozen=True, slots=True)
class ReviewAuditInput:
    audit_id: int
    decision: str
    comment: str = ""


@dataclass(frozen=True, slots=True)
class CancelAuditInput:
    audit_id: int
    reason: str = ""


def _photo_needed(answer: FiveSAnswer, *, threshold: int) -> bool:
    if answer.not_applicable or answer.score is None:
        return False
    if answer.photo_rule == FiveSPhotoRule.ALWAYS:
        return True
    return answer.photo_rule == FiveSPhotoRule.ON_LOW and answer.score <= threshold


def _ensure_submittable(audit: FiveSAudit, answers: list[FiveSAnswer], photos: list[FiveSPhoto]) -> None:
    """I3: every check answered, the photo rule met, and the overview photo present when required."""
    missing = {
        str(a.pk): DetailMessage("Score this check or mark it N/A.", "answer_missing")
        for a in answers
        if not a.is_answered
    }
    if missing:
        raise AnswersMissingError(details={"answers": missing})
    if all(a.not_applicable for a in answers):
        raise AnswersMissingError(
            "Score at least one check: an audit with every check marked N/A has no result. Cancel it instead."
        )
    with_photo = {photo.answer_id for photo in photos if photo.answer_id is not None}
    threshold = audit.template_version.photo_threshold
    lacking: dict[str, Any] = {
        str(a.pk): DetailMessage("Add a photo for this answer.", "photo_required")
        for a in answers
        if _photo_needed(a, threshold=threshold) and a.pk not in with_photo
    }
    problems: dict[str, Any] = {}
    if lacking:
        problems["answers"] = lacking
    if audit.template_version.require_overview_photo and not any(p.kind == FiveSPhotoKind.OVERVIEW for p in photos):
        problems["overview"] = DetailMessage("Add one overview photo of the target.", "photo_required")
    if problems:
        raise PhotoRequiredError(details=problems)


def submit_audit(command: SubmitAuditInput, *, actor: Any) -> FiveSAudit:
    """Freeze the audit (AC4): validate I3 and I12, compute and store scores once, in one transaction.

    Race guard: the audit row lock, which photo uploads and answer saves also take first, so a photo that
    commits during submit is either counted or refused with ``409``. Submitting a submitted audit returns it.
    """
    facts = five_s_actor(actor)
    with transaction.atomic():
        audit = lock_audit(command.audit_id, actor=facts)
        ensure_can_submit(facts, auditor_id=audit.auditor_id)
        if audit.status in SCORED_AUDIT_STATUSES:
            return reload_audit(audit)
        ensure_in_progress(audit)
        started_on = timezone.localtime(audit.started_at or timezone.now()).date()
        if command.conducted_date is not None and command.conducted_date != audit.conducted_date:
            validate_conducted_date(command.conducted_date, started_on=started_on)
            audit.conducted_date = command.conducted_date
            refresh_time_mismatch(audit)
        if audit.conducted_date is None:
            raise ConductedOnRequiredError()
        validate_conducted_date(audit.conducted_date, started_on=started_on)
        version = audit.template_version
        answers = list(FiveSAnswer.objects.filter(audit=audit).order_by("id"))
        photos = list(FiveSPhoto.objects.filter(audit=audit, deleted_at__isnull=True))
        _ensure_submittable(audit, answers, photos)
        result = score_audit(
            [
                ScoredAnswer(
                    pillar=a.pillar,
                    score=a.score,
                    not_applicable=a.not_applicable,
                    weight=a.weight,
                    is_critical=a.is_critical,
                )
                for a in answers
            ],
            pillars=PILLAR_ORDER,
            good_from=version.good_from,
            poor_below=version.poor_below,
        )
        compute_submit_hints(audit)
        audit.status = FiveSAuditStatus.SUBMITTED
        audit.submitted_at = timezone.now()
        audit.submitted_by = actor
        audit.total_pct = result.total_pct
        audit.pillar_pct = result.pillar_pct
        audit.band = result.band
        audit.capped_by_critical = result.capped_by_critical
        audit.save(
            actor=actor,
            update_fields=[
                "status",
                "conducted_date",
                "submitted_at",
                "submitted_by",
                "total_pct",
                "pillar_pct",
                "band",
                "capped_by_critical",
                "modified",
            ],
        )
        notify_audit_submitted(audit, actor=actor, owner_id=target_owner_id(audit))
    logger.info("five_s.audit.submitted", extra={"audit_uid": str(audit.uid), "band": audit.band})
    return reload_audit(audit)


def review_audit(command: ReviewAuditInput, *, actor: Any) -> FiveSAudit:
    """Approve (``submitted -> reviewed``) or send back once (``submitted -> in_progress``, scores cleared)."""
    facts = five_s_actor(actor)
    if command.decision not in (REVIEW_APPROVE, REVIEW_RETURN):
        raise InvalidAnswerError(details={"decision": "Select approve or return."})
    if command.decision == REVIEW_RETURN and not command.comment.strip():
        raise InvalidAnswerError(details={"comment": "Say what to change when sending the audit back."})
    with transaction.atomic():
        audit = lock_audit(command.audit_id, actor=facts)
        ensure_can_review(facts, auditor_id=audit.auditor_id, target_owner_id=target_owner_id(audit))
        if command.decision == REVIEW_APPROVE and audit.status == FiveSAuditStatus.REVIEWED:
            return reload_audit(audit)
        if audit.status != FiveSAuditStatus.SUBMITTED:
            raise InvalidFiveSAuditTransitionError()
        if reviews_own_audit(facts, auditor_id=audit.auditor_id):
            logger.warning("five_s.audit.self_review", extra={"audit_uid": str(audit.uid), "user_id": facts.user_id})
        audit.reviewer = actor
        audit.review_comment = command.comment.strip()
        fields = ["reviewer", "review_comment", "status", "modified"]
        if command.decision == REVIEW_APPROVE:
            audit.status = FiveSAuditStatus.REVIEWED
            audit.reviewed_at = timezone.now()
            fields.append("reviewed_at")
        else:
            if audit.returned_count >= 1:
                raise FiveSAuditReturnLimitError()
            if not is_allowed_five_s_audit_transition(current=audit.status, target=FiveSAuditStatus.IN_PROGRESS):
                raise InvalidFiveSAuditTransitionError()
            audit.status = FiveSAuditStatus.IN_PROGRESS
            audit.returned_count += 1
            audit.submitted_at = None
            audit.submitted_by = None
            audit.total_pct = None
            audit.pillar_pct = None
            audit.band = ""
            audit.capped_by_critical = False
            fields += [
                "returned_count",
                "submitted_at",
                "submitted_by",
                "total_pct",
                "pillar_pct",
                "band",
                "capped_by_critical",
            ]
        if command.decision == REVIEW_APPROVE:
            audit.save(actor=actor, update_fields=fields)
        else:
            # The target may have a newer open audit by now (I1): a conflict that names it, never a server error.
            save_as_open_audit(audit, actor=actor, update_fields=fields)
            notify_audit_returned(audit, actor=actor)
    logger.info(
        "five_s.audit.reviewed" if command.decision == REVIEW_APPROVE else "five_s.audit.returned",
        extra={"audit_uid": str(audit.uid)},
    )
    return reload_audit(audit)


def cancel_audit(command: CancelAuditInput, *, actor: Any) -> FiveSAudit:
    """Cancel a scheduled or in-progress audit; answers and photos stay for history (I6).

    Its open fixes are cancelled with it, because a fix does not move on a cancelled audit (I2).
    """
    facts = five_s_actor(actor)
    with transaction.atomic():
        audit = lock_audit(command.audit_id, actor=facts)
        ensure_can_cancel(facts, auditor_id=audit.auditor_id)
        if audit.status == FiveSAuditStatus.CANCELLED:
            return reload_audit(audit)
        if not is_allowed_five_s_audit_transition(current=audit.status, target=FiveSAuditStatus.CANCELLED):
            raise InvalidFiveSAuditTransitionError()
        audit.status = FiveSAuditStatus.CANCELLED
        audit.cancelled_at = timezone.now()
        audit.cancel_reason = command.reason.strip()[:255]
        audit.save(actor=actor, update_fields=["status", "cancelled_at", "cancel_reason", "modified"])
        cancel_open_fixes(audit, actor=actor)
    logger.info("five_s.audit.cancelled", extra={"audit_uid": str(audit.uid)})
    return reload_audit(audit)


__all__ = [
    "REVIEW_APPROVE",
    "REVIEW_RETURN",
    "CancelAuditInput",
    "ReviewAuditInput",
    "SubmitAuditInput",
    "cancel_audit",
    "review_audit",
    "submit_audit",
]
