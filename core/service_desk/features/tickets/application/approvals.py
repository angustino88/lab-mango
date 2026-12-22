"""Approval of requests before work starts."""

from dataclasses import dataclass
from typing import Any

from django.db import transaction
from django.utils import timezone

from core.service_desk.contracts import ActivityEventType, ApprovalStatus, SystemState
from core.service_desk.exceptions import (
    ApprovalAlreadyDecidedError,
    InvalidFieldValueError,
    PermissionDeniedError,
    RecordNotFoundError,
)
from core.service_desk.features.tickets.application.notifications import queue_ticket_notifications
from core.service_desk.features.tickets.application.policies import can_decide_approval
from core.service_desk.features.tickets.application.shared import actor_display_name, get_ticket_for_actor
from core.service_desk.features.tickets.application.sla import resume_clock_updates
from core.service_desk.models.activity import TicketActivity
from core.service_desk.models.approval import TicketApproval
from core.service_desk.models.request_template import RequestTemplate
from core.service_desk.models.ticket import Ticket


@dataclass(frozen=True, slots=True)
class DecideApprovalInput:
    ticket_key: str
    is_approved: bool
    comment: str = ""


def request_approval(ticket: Ticket, template: RequestTemplate) -> TicketApproval | None:
    """Open the approval a template asks for; ``None`` when it names no approvers. Runs in the create transaction.

    The requester and the person filing the ticket are never approvers of it. If nobody else is left, service desk
    administrators decide.
    """
    configured = list(template.approvers.all())
    if not configured:
        return None
    excluded = {ticket.requester_id, ticket.created_by_id}
    approvers = [user for user in configured if user.is_active and user.pk not in excluded]
    approval = TicketApproval.objects.create(ticket=ticket)
    approval.approvers.set(approvers)
    TicketActivity.objects.create(
        ticket=ticket,
        event_type=ActivityEventType.APPROVAL_REQUESTED.value,
        actor=None,
        actor_name="System",
        payload={"approvers": [actor_display_name(user) for user in approvers]},
    )
    queue_ticket_notifications(ticket, "approval_requested", None)
    return approval


def decide_approval(command: DecideApprovalInput, *, actor: Any) -> Ticket:
    """Approve or reject a request. Race guard: ticket row lock, then approval row lock; same decision is a no-op."""
    comment = command.comment.strip()
    wanted = ApprovalStatus.APPROVED.value if command.is_approved else ApprovalStatus.REJECTED.value
    with transaction.atomic():
        ticket = get_ticket_for_actor(command.ticket_key, actor, lock=True, select_related=("status", "team"))
        approval = TicketApproval.objects.select_for_update().filter(ticket=ticket).first()
        if approval is None:
            raise RecordNotFoundError("This ticket needs no approval.")
        ticket.approval = approval
        if not can_decide_approval(actor, ticket):
            raise PermissionDeniedError(
                "Only the approvers of this request can decide it, and nobody approves their own request."
            )
        if approval.status == wanted:
            return ticket
        if approval.status != ApprovalStatus.PENDING.value:
            raise ApprovalAlreadyDecidedError("This request is already decided.")
        if ticket.status.system_state == SystemState.DONE.value:
            raise ApprovalAlreadyDecidedError("This ticket is finished; there is nothing left to approve.")
        if not command.is_approved and not comment:
            raise InvalidFieldValueError("Tell the requester why the request is rejected.")

        now = timezone.now()
        approval.status = wanted
        approval.decided_at = now
        approval.decided_by = actor
        approval.comment = comment
        approval.save(update_fields=["status", "decided_at", "decided_by", "comment"])

        updates: dict[str, Any] = {"version": ticket.version + 1}
        if command.is_approved and not ticket.status.pauses_sla:
            updates |= resume_clock_updates(ticket, now=now)
        Ticket.objects.filter(pk=ticket.pk).update(**updates)
        for name, value in updates.items():
            setattr(ticket, name, value)

        event = ActivityEventType.APPROVAL_GRANTED if command.is_approved else ActivityEventType.APPROVAL_REJECTED
        TicketActivity.objects.create(
            ticket=ticket,
            event_type=event.value,
            actor=actor,
            actor_name=actor_display_name(actor),
            payload={"comment": comment},
        )
        queue_ticket_notifications(
            ticket, "approval_decided", actor, {"is_approved": command.is_approved, "comment": comment}
        )
    return ticket
