"""Authorization and business policies for Service Desk."""

from datetime import timedelta
from typing import Any

from django.db.models import Q, QuerySet
from django.utils import timezone

from core.service_desk.contracts import (
    ApprovalStatus,
    CommentVisibility,
    ResolutionCode,
    ServiceDeskRole,
    SystemState,
)
from core.service_desk.features.tickets.application.adapters import get_adapter
from core.service_desk.models.approval import TicketApproval
from core.service_desk.models.comment import TicketComment
from core.service_desk.models.settings import ServiceDeskSettings
from core.service_desk.models.ticket import Ticket
from core.service_desk.models.transition import TicketStatusTransition
from core.service_desk.models.watcher import TicketWatcher
from core.users.public import LabsPermission, has_permission


def resolve_service_desk_role(user: Any) -> ServiceDeskRole | None:
    """Resolve the service desk role from Labs permissions: ``service_desk.administer`` -> service desk admin,
    ``service_desk.handle`` -> service desk agent, any other signed-in user -> requester.

    Group names grant nothing; who holds the permissions is configured in ``core.users``.
    """
    if not user or not getattr(user, "is_authenticated", False):
        return None
    if has_permission(user, LabsPermission.SERVICE_DESK_ADMINISTER):
        return ServiceDeskRole.ADMIN
    if has_permission(user, LabsPermission.SERVICE_DESK_HANDLE):
        return ServiceDeskRole.AGENT
    return ServiceDeskRole.REQUESTER


def is_service_desk_admin(user: Any) -> bool:
    return resolve_service_desk_role(user) == ServiceDeskRole.ADMIN


def is_service_desk_agent(user: Any) -> bool:
    return resolve_service_desk_role(user) in (ServiceDeskRole.AGENT, ServiceDeskRole.ADMIN)


def visible_tickets(queryset: QuerySet[Ticket], user: Any) -> QuerySet[Ticket]:
    """Restrict ``queryset`` to tickets ``user`` may see.

    Agents and administrators see every ticket. Requesters see tickets they requested, created,
    watch, or are asked to approve.
    """
    if not user or not getattr(user, "is_authenticated", False):
        return queryset.none()
    if is_service_desk_agent(user):
        return queryset
    watched = TicketWatcher.objects.filter(user=user).values("ticket_id")
    approving = TicketApproval.objects.filter(approvers=user).values("ticket_id")
    return queryset.filter(Q(requester=user) | Q(created_by=user) | Q(pk__in=watched) | Q(pk__in=approving))


def can_view_ticket(user: Any, ticket: Ticket) -> bool:
    """Object-level counterpart of :func:`visible_tickets`."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if is_service_desk_agent(user):
        return True
    if ticket.requester_id == user.pk or ticket.created_by_id == user.pk:
        return True
    return (
        TicketWatcher.objects.filter(ticket=ticket, user=user).exists()
        or TicketApproval.objects.filter(ticket=ticket, approvers=user).exists()
    )


def is_ticket_participant(user: Any, ticket: Ticket) -> bool:
    """Who may add to a ticket they can see. An approver only reads the request and decides it."""
    if not can_view_ticket(user, ticket):
        return False
    return (
        is_service_desk_agent(user)
        or user.pk in (ticket.requester_id, ticket.created_by_id)
        or TicketWatcher.objects.filter(ticket=ticket, user=user).exists()
    )


def can_manage_watchers(user: Any, ticket: Ticket, target_user_id: int) -> bool:
    """Agents manage anyone's subscription; others may only (un)subscribe themselves on a ticket they can see."""
    if is_service_desk_agent(user):
        return True
    return target_user_id == user.pk and is_ticket_participant(user, ticket)


def can_link_tickets(user: Any) -> bool:
    return is_service_desk_agent(user)


def can_triage_ticket(user: Any) -> bool:
    """Change type, impact, urgency, team, labels, parent, due date."""
    return is_service_desk_agent(user)


def can_submit_csat(user: Any, ticket: Ticket) -> bool:
    return bool(user and getattr(user, "is_authenticated", False) and ticket.requester_id == user.pk)


def is_csat_submission_open(
    user: Any,
    ticket: Ticket,
    *,
    app_settings: ServiceDeskSettings | None = None,
    now: Any = None,
) -> bool:
    """True when ``user`` can submit or amend a CSAT rating on ``ticket`` right now."""
    if not can_submit_csat(user, ticket):
        return False
    settings_obj = app_settings or ServiceDeskSettings.get_solo()
    if not settings_obj.csat_enabled:
        return False
    if ticket.status.system_state != SystemState.DONE.value:
        return False
    resolved_at = ticket.resolved_at or ticket.closed_at or ticket.updated_at
    current_time = now or timezone.now()
    return bool(current_time <= resolved_at + timedelta(days=settings_obj.csat_window_days))


def can_view_internal_notes(user: Any) -> bool:
    return is_service_desk_agent(user)


def can_view_restricted_attachments(user: Any) -> bool:
    return is_service_desk_agent(user)


def can_create_ticket_on_behalf(user: Any) -> bool:
    return is_service_desk_agent(user)


def can_assign_ticket(user: Any) -> bool:
    return is_service_desk_agent(user)


def can_change_category_or_priority(user: Any) -> bool:
    return is_service_desk_agent(user)


def can_modify_ticket_fields(user: Any, ticket: Ticket) -> bool:
    if is_service_desk_agent(user):
        return True
    if ticket.requester_id == user.pk and ticket.status.system_state == SystemState.OPEN.value:
        return True
    return False


def is_reopen_transition(ticket: Ticket, transition: TicketStatusTransition) -> bool:
    return (
        ticket.status.system_state == SystemState.DONE.value
        and transition.to_status.system_state != SystemState.DONE.value
    )


def can_transition_ticket(
    user: Any,
    ticket: Ticket,
    transition: TicketStatusTransition,
    *,
    reopen_window_days: int | None = None,
) -> bool:
    role = resolve_service_desk_role(user)
    if not role:
        return False

    allowed_roles = transition.allowed_roles or []
    # If role not explicitly allowed
    if role.value not in allowed_roles:
        return False

    # Check reopening restrictions for requesters
    if is_reopen_transition(ticket, transition):
        if role == ServiceDeskRole.REQUESTER:
            if ticket.requester_id != user.pk:
                return False
            # Check reopen window
            if reopen_window_days is None:
                reopen_window_days = ServiceDeskSettings.get_solo().reopen_window_days
            resolved_time = ticket.resolved_at or ticket.closed_at or ticket.updated_at
            if timezone.now() > resolved_time + timedelta(days=reopen_window_days):
                return False

    # An approver sees the ticket only to decide it.
    return role != ServiceDeskRole.REQUESTER or is_ticket_participant(user, ticket)


def can_add_comment(user: Any, ticket: Ticket, visibility: str) -> bool:
    role = resolve_service_desk_role(user)
    if not role:
        return False
    if visibility == CommentVisibility.INTERNAL.value:
        return role in (ServiceDeskRole.AGENT, ServiceDeskRole.ADMIN)
    if role in (ServiceDeskRole.AGENT, ServiceDeskRole.ADMIN):
        return True
    return ticket.requester_id == user.pk


def can_edit_or_delete_comment(user: Any, comment: TicketComment) -> bool:
    if not user or not user.is_authenticated:
        return False
    if comment.author_id != user.pk:
        return False
    if comment.deleted_at is not None:
        return False

    settings = ServiceDeskSettings.get_solo()
    cutoff = comment.created_at + timedelta(minutes=settings.comment_edit_window_minutes)
    return timezone.now() <= cutoff


def can_link_resource(user: Any, resource_type: str, resource_id: str | int) -> bool:
    if is_service_desk_agent(user):
        return True
    adapter = get_adapter(resource_type)
    return adapter.can_view(resource_id, user)


def can_unlink_resource(user: Any) -> bool:
    return is_service_desk_agent(user)


def can_manage_configuration(user: Any) -> bool:
    return is_service_desk_admin(user)


def can_log_work(user: Any, ticket: Ticket) -> bool:
    """Support agents/admins and users who can view the ticket (requester/watcher) may log work."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    return is_ticket_participant(user, ticket)


def can_manage_work_log(user: Any, work_log: Any) -> bool:
    """Authors may edit/delete their own work logs; service desk agents/admins may manage any work log."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if is_service_desk_agent(user):
        return True
    return getattr(work_log, "author_id", None) == user.pk


def approval_of(ticket: Ticket) -> TicketApproval | None:
    """The ticket's approval, or ``None`` when it needs none (no query when loaded with ``select_related``)."""
    return getattr(ticket, "approval", None)


def is_approval_missing(ticket: Ticket) -> bool:
    approval = approval_of(ticket)
    return approval is not None and approval.status != ApprovalStatus.APPROVED.value


def can_decide_approval(user: Any, ticket: Ticket) -> bool:
    """A named approver or a service desk admin, but never the person the request is for or who filed it."""
    approval = approval_of(ticket)
    if approval is None or not user or not getattr(user, "is_authenticated", False):
        return False
    if user.pk in (ticket.requester_id, ticket.created_by_id):
        return False
    return is_service_desk_admin(user) or any(approver.pk == user.pk for approver in approval.approvers.all())


#: Outcomes that close a request without doing the work, so they need no approval.
_NO_WORK_OUTCOMES = frozenset(
    {ResolutionCode.DECLINED.value, ResolutionCode.WITHDRAWN.value, ResolutionCode.DUPLICATE.value}
)


def is_blocked_by_approval(ticket: Ticket, to_state: str, *, is_final: bool, resolution_code: str = "") -> bool:
    """Work may not start or be delivered without approval; it can only be closed without claiming a result."""
    if not is_approval_missing(ticket):
        return False
    if to_state == SystemState.ACTIVE.value:
        return True
    if to_state != SystemState.DONE.value or resolution_code in _NO_WORK_OUTCOMES:
        return False
    return bool(resolution_code) or not is_final


def can_manage_outages(user: Any) -> bool:
    """Taking a lab resource out of service needs the desk role and the labs right to schedule downtime."""
    return is_service_desk_agent(user) and has_permission(user, LabsPermission.LAB_OPERATIONS_MANAGE)
