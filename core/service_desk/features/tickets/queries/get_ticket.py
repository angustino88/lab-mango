"""Read query selector for ticket detail."""

from typing import Any

from django.db.models import Prefetch

from core.service_desk.contracts import ServiceDeskRole, SystemState
from core.service_desk.features.tickets.application.policies import (
    can_transition_ticket,
    can_view_ticket,
    is_approval_missing,
    resolve_service_desk_role,
)
from core.service_desk.models.activity import TicketActivity
from core.service_desk.models.attachment import TicketAttachment
from core.service_desk.models.checklist import TicketChecklistItem
from core.service_desk.models.comment import TicketComment
from core.service_desk.models.label import TicketLabel
from core.service_desk.models.outage import TicketResourceOutage
from core.service_desk.models.resource_link import TicketResourceLink
from core.service_desk.models.settings import ServiceDeskSettings
from core.service_desk.models.ticket import Ticket
from core.service_desk.models.ticket_link import TicketLink
from core.service_desk.models.transition import TicketStatusTransition
from core.service_desk.models.watcher import TicketWatcher


def get_ticket_by_key(ticket_key: str, *, viewer: Any = None, include_workflow: bool = False) -> Ticket | None:
    """Fetch complete ticket projection by its public key.

    If ``viewer`` is supplied and may not see the ticket, ``None`` is returned (indistinguishable from "missing").
    """
    # Only the full detail (``include_workflow``) shows the approval, checklist and outages.
    detail_only = (
        (
            "approval__approvers",
            Prefetch("checklist_items", queryset=TicketChecklistItem.objects.select_related("done_by")),
            Prefetch(
                "outages",
                queryset=TicketResourceOutage.objects.select_related("started_by", "repaired_by", "verified_by"),
            ),
        )
        if include_workflow
        else ()
    )
    ticket = (
        Ticket.objects.select_related(
            "category",
            "priority",
            "status",
            "requester",
            "created_by",
            "assignee",
            "resolved_by",
            "team",
            "parent",
            "request_template",
            "approval",
            "approval__decided_by",
        )
        .prefetch_related(
            *detail_only,
            Prefetch("labels", queryset=TicketLabel.objects.order_by("name")),
            Prefetch("watchers", queryset=TicketWatcher.objects.select_related("user").order_by("created_at")),
            Prefetch("children", queryset=Ticket.objects.select_related("status", "priority").order_by("number")),
            Prefetch(
                "outgoing_links",
                queryset=TicketLink.objects.select_related("target", "target__status").order_by("created_at"),
            ),
            Prefetch(
                "incoming_links",
                queryset=TicketLink.objects.select_related("source", "source__status").order_by("created_at"),
            ),
            Prefetch(
                "resource_links",
                queryset=TicketResourceLink.objects.select_related("linked_by", "unlinked_by").order_by("-linked_at"),
            ),
            Prefetch(
                "comments",
                queryset=TicketComment.objects.select_related("author")
                .filter(deleted_at__isnull=True)
                .order_by("created_at"),
            ),
            Prefetch(
                "attachments",
                queryset=TicketAttachment.objects.select_related("uploaded_by")
                .filter(deleted_at__isnull=True)
                .order_by("created_at"),
            ),
            Prefetch(
                "activities",
                queryset=TicketActivity.objects.select_related("actor").order_by("occurred_at"),
            ),
        )
        .filter(key=ticket_key)
        .first()
    )
    if ticket is None:
        return None
    if viewer is not None and not can_view_ticket(viewer, ticket):
        return None
    if viewer is not None and include_workflow:
        reopen_window_days = None
        if (
            ticket.status.system_state == SystemState.DONE
            and resolve_service_desk_role(viewer) == ServiceDeskRole.REQUESTER
        ):
            reopen_window_days = ServiceDeskSettings.get_solo().reopen_window_days
        transitions = (
            TicketStatusTransition.objects.select_related("to_status")
            .filter(from_status_id=ticket.status_id, to_status__is_active=True)
            .exclude(to_status_id=ticket.status_id)
            .order_by("to_status__sort_order", "id")
        )
        ticket.available_transitions = [
            transition
            for transition in transitions
            if can_transition_ticket(viewer, ticket, transition, reopen_window_days=reopen_window_days)
            and not (transition.to_status.system_state == SystemState.ACTIVE.value and is_approval_missing(ticket))
        ]
    return ticket
