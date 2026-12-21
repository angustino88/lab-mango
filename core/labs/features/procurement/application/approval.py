"""Approval of a requisition before it is committed, with segregation of duties.

* The owner or an invited editor requests approval of the draft as it stands; the request pins that version.
* The requester names one to five approvers: people holding ``requisition.approve`` who are neither the owner, an
  editor nor the requester. Only they are notified and only they may approve or reject (a rejection needs a
  reason). Any later edit of the draft makes the decision stale.
* The decision is announced to the requester, the owner, every collaborator and the other chosen approvers.
* With ``settings.PROCUREMENT_APPROVAL_REQUIRED`` the draft can only be committed (sent to the company, or ordered
  by the lab) while its current version is approved. Without it, approval is optional but still recorded.

Approval rows are never deleted. Requesting again while a request is pending (the draft changed, or the requester
picks other approvers) closes that request as withdrawn. Decisions do not change the requisition version (nothing in the requested
content changed), so the requester's If-Match stays valid.
"""

from dataclasses import dataclass

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core.labs.features.procurement.application.audit import record_requisition_audit
from core.labs.features.procurement.application.collaboration import draft_owner, require_draft_editor
from core.labs.features.procurement.application.commands import _require_match, requisition_etag
from core.labs.features.procurement.application.notifications import (
    actor_name,
    notify_users,
    requisition_followers,
    requisition_path,
)
from core.labs.features.procurement.application.receiving import _lock_requisition, _require_reason
from core.labs.features.procurement.exceptions import (
    RequisitionApprovalConflict,
    RequisitionApprovalDenied,
    RequisitionApproverRejected,
    RequisitionTransitionNotAllowed,
)
from core.labs.models import (
    Requisition,
    RequisitionApproval,
    RequisitionApprovalDecision,
    RequisitionAuditAction,
    RequisitionCollaborator,
    RequisitionCollaboratorRole,
    RequisitionStatus,
)
from core.users.public import LabsPermission, has_permission, users_with_permission

MAX_NOTE_LENGTH = 2_000
MAX_APPROVERS = 5
SUPERSEDED_REASON = "Superseded: the draft changed and approval was requested again."
REASSIGNED_REASON = "Superseded: approval was requested again from other approvers."
LEFT_DRAFT_REASON = "Superseded: the requisition left draft."


class ApprovalStatus:
    """API-visible approval states of a requisition."""

    NOT_REQUESTED = "not_requested"
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    STALE = "stale"  # decided or requested for an earlier version of the draft


@dataclass(frozen=True)
class ApprovalState:
    status: str
    is_required: bool
    latest: RequisitionApproval | None


@dataclass(frozen=True)
class RequestApprovalInput:
    requisition_id: int
    if_match: str | None
    approver_ids: tuple[int, ...] = ()
    note: str = ""
    request_id: str = ""


@dataclass(frozen=True)
class DecideApprovalInput:
    requisition_id: int
    if_match: str | None
    decision: str
    reason: str = ""
    request_id: str = ""


def raised_by_storekeeper(requisition: Requisition) -> bool:
    """The request was raised by someone who receives goods (a storekeeper), so they could receive it themselves.

    Storekeeper is an extra role held by Lab Coordinators and Lab Administrators, who may also request goods.
    """
    creator = requisition.creator
    return creator is not None and has_permission(creator, LabsPermission.PROCUREMENT_RECEIVE)


def approval_required(requisition: Requisition | None = None) -> bool:
    """Whether committing needs an approval: always when the setting is on, and for a storekeeper's own request.

    Segregation of duties: a storekeeper may raise a request and later receives it, so someone who may approve
    requisitions (and did not edit the draft) confirms it before it is committed.
    """
    if getattr(settings, "PROCUREMENT_APPROVAL_REQUIRED", False):
        return True
    return requisition is not None and raised_by_storekeeper(requisition)


def _latest(requisition: Requisition) -> RequisitionApproval | None:
    return (
        RequisitionApproval.objects.filter(requisition_id=requisition.pk)
        .select_related("requested_by", "decided_by")
        .prefetch_related("approvers")
        .order_by("-pk")
        .first()
    )


def approval_state(requisition: Requisition) -> ApprovalState:
    latest = _latest(requisition)
    if latest is None or latest.decision == RequisitionApprovalDecision.WITHDRAWN:
        status = ApprovalStatus.NOT_REQUESTED
    elif latest.version != requisition.version and requisition.status == RequisitionStatus.DRAFT:
        status = ApprovalStatus.STALE
    elif latest.is_pending:
        status = ApprovalStatus.PENDING
    else:
        status = latest.decision
    return ApprovalState(status=status, is_required=approval_required(requisition), latest=latest)


def _editor_ids(requisition: Requisition) -> set[int]:
    editors = set(
        RequisitionCollaborator.objects.filter(
            requisition_id=requisition.pk, role=RequisitionCollaboratorRole.EDITOR
        ).values_list("user_id", flat=True)
    )
    owner = draft_owner(requisition)
    if owner is not None:
        editors.add(owner.pk)
    elif requisition.creator_id is not None:
        editors.add(requisition.creator_id)
    return editors


def eligible_approvers(requisition: Requisition, *, requester=None):
    """Active holders of ``requisition.approve`` who neither own nor edit the draft, and are not the requester."""
    excluded = _editor_ids(requisition)
    if getattr(requester, "pk", None):
        excluded.add(requester.pk)
    return users_with_permission(LabsPermission.REQUISITION_APPROVE).exclude(pk__in=excluded)


def list_approver_candidates(*, requisition_id: int, actor, search: str = "", limit: int = 20):
    """Who the actor may ask to approve this requisition (at most ``limit`` matches, by name)."""
    requisition = Requisition.objects.get(pk=requisition_id)
    require_draft_editor(requisition, actor)
    candidates = eligible_approvers(requisition, requester=actor)
    term = search.strip()
    if term:
        candidates = candidates.filter(
            Q(username__icontains=term)
            | Q(display_name__icontains=term)
            | Q(first_name__icontains=term)
            | Q(last_name__icontains=term)
            | Q(email__icontains=term)
        )
    return list(candidates.order_by("display_name", "username")[:limit])


def can_decide_approval(requisition: Requisition, actor, *, pending: RequisitionApproval | None = None) -> bool:
    """Holds ``requisition.approve``, is neither the owner, an editor nor the requester (no self-approval), and,
    when the request names approvers, is one of them."""
    if actor is None or not getattr(actor, "pk", None) or not actor.is_active:
        return False
    if not has_permission(actor, LabsPermission.REQUISITION_APPROVE):
        return False
    if actor.pk in _editor_ids(requisition):
        return False
    if pending is None:
        return True
    if pending.requested_by_id == actor.pk:
        return False
    chosen = {user.pk for user in pending.approvers.all()}
    return not chosen or actor.pk in chosen


def _chosen_approvers(requisition: Requisition, approver_ids: tuple[int, ...], *, requester) -> list:
    ids = list(dict.fromkeys(approver_ids))
    if not ids:
        raise RequisitionApproverRejected(
            "Choose who should approve this requisition.", details={"approver_ids": "Choose at least one approver."}
        )
    if len(ids) > MAX_APPROVERS:
        raise RequisitionApproverRejected(
            f"Ask at most {MAX_APPROVERS} approvers.", details={"approver_ids": f"At most {MAX_APPROVERS}."}
        )
    approvers = list(eligible_approvers(requisition, requester=requester).filter(pk__in=ids))
    if len(approvers) != len(ids):
        missing = sorted(set(ids) - {user.pk for user in approvers})
        raise RequisitionApproverRejected(
            "Approvers must hold requisition approval and may not own, edit or have requested this requisition.",
            details={"approver_ids": f"Not eligible: {', '.join(str(pk) for pk in missing)}."},
        )
    return approvers


def require_commit_approval(requisition: Requisition) -> None:
    """Raise unless the draft's current version is approved (only when approval is required)."""
    if not approval_required(requisition):
        return
    latest = _latest(requisition)
    if latest is None or latest.decision != RequisitionApprovalDecision.APPROVED:
        raise RequisitionTransitionNotAllowed(
            "This requisition needs an approval before it is committed; request approval first."
        )
    if latest.version != requisition.version:
        raise RequisitionTransitionNotAllowed(
            "The draft changed after it was approved; request approval of the current version."
        )


def close_pending_approval(requisition: Requisition, *, reason: str) -> None:
    """Close a pending request without a decider (draft changed and re-requested, or the requisition left draft)."""
    RequisitionApproval.objects.filter(requisition_id=requisition.pk, decision="").update(
        decision=RequisitionApprovalDecision.WITHDRAWN, decided_at=timezone.now(), reason=reason
    )


def _snapshot(approval: RequisitionApproval) -> dict[str, object]:
    return {
        "approval_id": approval.pk,
        "version": approval.version,
        "decision": approval.decision or "pending",
        "requested_by": approval.requested_by_id,
        "approvers": sorted(user.pk for user in approval.approvers.all()),
        "decided_by": approval.decided_by_id,
    }


@transaction.atomic
def request_requisition_approval(command: RequestApprovalInput, *, actor) -> RequisitionApproval:
    requisition = _lock_requisition(command.requisition_id)
    _require_match(command.if_match, requisition_etag(requisition))
    if requisition.status != RequisitionStatus.DRAFT:
        raise RequisitionApprovalConflict("Approval is requested while the requisition is a draft.")
    require_draft_editor(requisition, actor)
    if not requisition.items.exists():
        raise RequisitionApprovalConflict("Add at least one line before requesting approval.")
    note = (command.note or "").strip()
    if len(note) > MAX_NOTE_LENGTH:
        raise RequisitionApprovalConflict(f"The note is limited to {MAX_NOTE_LENGTH} characters.")
    approvers = _chosen_approvers(requisition, command.approver_ids, requester=actor)
    pending = RequisitionApproval.objects.select_for_update().filter(requisition=requisition, decision="").first()
    if pending is not None:
        same_version = pending.version == requisition.version
        close_pending_approval(requisition, reason=REASSIGNED_REASON if same_version else SUPERSEDED_REASON)
    latest = _latest(requisition)
    if (
        latest is not None
        and latest.version == requisition.version
        and latest.decision == RequisitionApprovalDecision.APPROVED
    ):
        raise RequisitionApprovalConflict("This version is already approved.")
    approval = RequisitionApproval.objects.create(
        requisition=requisition,
        version=requisition.version,
        requested_by=actor if getattr(actor, "pk", None) else None,
        note=note,
    )
    approval.approvers.set(approvers)
    record_requisition_audit(
        requisition=requisition,
        action=RequisitionAuditAction.APPROVAL,
        entity_type="requisition_approval",
        entity_id=approval.pk,
        actor=actor,
        request_id=command.request_id,
        reason=note,
        before=None,
        after=_snapshot(approval),
    )
    notify_users(
        [user.pk for user in approvers],
        actor=actor,
        message=f"{requisition.requisition_number}: approval requested",
        details=f"{actor_name(actor)} asks you to approve this requisition." + (f" {note}" if note else ""),
        action_path=requisition_path(requisition.pk),
        requisition=requisition,
        event_type="procurement.approval_requested",
    )
    return approval


@transaction.atomic
def decide_requisition_approval(command: DecideApprovalInput, *, actor) -> RequisitionApproval:
    requisition = _lock_requisition(command.requisition_id)
    _require_match(command.if_match, requisition_etag(requisition))
    if command.decision not in (RequisitionApprovalDecision.APPROVED, RequisitionApprovalDecision.REJECTED):
        raise RequisitionApprovalConflict("Choose approved or rejected.")
    pending = RequisitionApproval.objects.select_for_update().filter(requisition=requisition, decision="").first()
    if pending is None:
        raise RequisitionApprovalConflict("No approval is pending for this requisition.")
    if requisition.status != RequisitionStatus.DRAFT or pending.version != requisition.version:
        raise RequisitionApprovalConflict(
            "The requisition changed after approval was requested; the requester has to request it again."
        )
    if not can_decide_approval(requisition, actor, pending=pending):
        raise RequisitionApprovalDenied(
            "Approval is decided by a person holding requisition approval who neither owns, edits nor requested it."
        )
    reason = (command.reason or "").strip()
    if command.decision == RequisitionApprovalDecision.REJECTED:
        reason = _require_reason(reason, what="reject a requisition")
    before = _snapshot(pending)
    pending.decision = command.decision
    pending.decided_by = actor
    pending.decided_at = timezone.now()
    pending.reason = reason[:MAX_NOTE_LENGTH]
    pending.save(update_fields=["decision", "decided_by", "decided_at", "reason"])
    record_requisition_audit(
        requisition=requisition,
        action=RequisitionAuditAction.APPROVAL,
        entity_type="requisition_approval",
        entity_id=pending.pk,
        actor=actor,
        request_id=command.request_id,
        reason=reason,
        before=before,
        after=_snapshot(pending),
    )
    approved = command.decision == RequisitionApprovalDecision.APPROVED
    notify_users(
        requisition_followers(requisition) | {pending.requested_by_id} | {user.pk for user in pending.approvers.all()},
        actor=actor,
        message=f"{requisition.requisition_number}: {'approved' if approved else 'approval rejected'}",
        details=f"{actor_name(actor)} {'approved' if approved else 'rejected'} the requisition."
        + (f" {reason}" if reason else ""),
        action_path=requisition_path(requisition.pk),
        message_type="success" if approved else "warning",
        requisition=requisition,
        event_type="procurement.approved" if approved else "procurement.rejected",
    )
    return pending


__all__ = [
    "ApprovalState",
    "ApprovalStatus",
    "DecideApprovalInput",
    "MAX_APPROVERS",
    "RequestApprovalInput",
    "approval_required",
    "eligible_approvers",
    "list_approver_candidates",
    "approval_state",
    "can_decide_approval",
    "close_pending_approval",
    "decide_requisition_approval",
    "request_requisition_approval",
    "require_commit_approval",
]
