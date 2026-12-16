"""Transactional outbox notification dispatch logic for Service Desk."""

import uuid
from collections.abc import Iterable
from typing import Any

from django.contrib.auth import get_user_model
from django.db import transaction

from core.service_desk.contracts import TICKET_TYPE_CHOICES, OutboxChannel, OutboxStatus
from core.service_desk.features.tickets.application.policies import can_view_ticket
from core.service_desk.features.tickets.application.shared import actor_display_name
from core.service_desk.models.outbox import NotificationOutbox
from core.service_desk.models.ticket import Ticket
from core.service_desk.models.watcher import TicketWatcher
from core.users.public import LabsPermission, users_with_permission

User = get_user_model()

BOTH_CHANNELS = (OutboxChannel.EMAIL, OutboxChannel.IN_APP)
IN_APP_ONLY = (OutboxChannel.IN_APP,)

# Ticket edits that people on the ticket are told about, in display order. Every other edit (impact, urgency,
# external reference, team, labels, parent) stays in the ticket history only: it is triage, not news.
NOTIFIED_UPDATE_FIELDS = {
    "subject": "Subject",
    "priority": "Priority",
    "category": "Category",
    "ticket_type": "Type",
    "due_date": "Due date",
    "description": "Description",
}
# Free text that can be long or sensitive: say that it changed, never copy it into the message.
CHANGED_ONLY_FIELDS = frozenset({"description"})
_TICKET_TYPE_LABELS = dict(TICKET_TYPE_CHOICES)


def _display(field: str, value: Any) -> str:
    if value in (None, ""):
        return "None"
    if field == "ticket_type":
        return str(_TICKET_TYPE_LABELS.get(value, value))
    if field == "due_date":
        from datetime import date

        return f"{date.fromisoformat(value):%a %d %b %Y}"
    return str(value)


def notified_changes(changes: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    """The subset of an update's ``changes`` worth notifying about, as display rows ``{field, label, old, new}``."""
    rows = []
    for field, label in NOTIFIED_UPDATE_FIELDS.items():
        change = changes.get(field)
        if change is None:
            continue
        if field in CHANGED_ONLY_FIELDS:
            rows.append({"field": field, "label": label, "old": "", "new": "Updated"})
        else:
            rows.append(
                {
                    "field": field,
                    "label": label,
                    "old": _display(field, change.get("old")),
                    "new": _display(field, change.get("new")),
                }
            )
    return rows


def _get_service_desk_agents_and_admins() -> list[Any]:
    """Active service desk agents and administrators: holders of ``service_desk.handle`` and superusers."""
    return list(users_with_permission(LabsPermission.SERVICE_DESK_HANDLE))


def _team_or_all_agents(ticket: Ticket) -> list[Any]:
    """Agents who should hear about a new/unowned ticket: its team if it has one, otherwise everyone."""
    team = getattr(ticket, "team", None)
    if team is not None:
        members = list(team.members.filter(is_active=True))
        if team.lead and team.lead.is_active and team.lead not in members:
            members.append(team.lead)
        if members:
            return members
    return _get_service_desk_agents_and_admins()


def _watchers(ticket: Ticket) -> list[Any]:
    return [w.user for w in TicketWatcher.objects.filter(ticket=ticket, user__is_active=True).select_related("user")]


def queue_notification(
    *,
    event_id: str,
    recipient: Any,
    channel: OutboxChannel,
    payload: dict[str, Any],
) -> None:
    """Create an outbox record if not already queued for this event/recipient/channel."""
    NotificationOutbox.objects.get_or_create(
        event_id=event_id,
        recipient=recipient,
        channel=channel.value,
        defaults={
            "payload": payload,
            "status": OutboxStatus.PENDING.value,
        },
    )


def _fan_out(
    event_id: str,
    recipients: Iterable[Any],
    channels: Iterable[OutboxChannel],
    payload: dict[str, Any],
    *,
    exclude_pk: int | None,
) -> None:
    """Queue ``payload`` for each distinct recipient (never the actor) on each channel."""
    seen: set[int] = set()
    for recipient in recipients:
        pk = getattr(recipient, "pk", None)
        if pk is None or pk == exclude_pk or pk in seen:
            continue
        seen.add(pk)
        for channel in channels:
            queue_notification(event_id=event_id, recipient=recipient, channel=channel, payload=payload)


def queue_ticket_notifications(
    ticket: Ticket,
    event_name: str,
    actor: Any,
    extra: dict[str, Any] | None = None,
) -> None:
    """Queue appropriate notifications for a ticket lifecycle event inside the active transaction.

    Watchers follow every public event on the ticket; internal notes only go to agents.
    """
    event_id = str(uuid.uuid4())
    actor_pk = getattr(actor, "pk", None)
    base_payload = {
        "event_id": event_id,
        "event_name": event_name,
        "ticket_key": ticket.key,
        "ticket_subject": ticket.subject,
        "actor_id": actor_pk,
        "actor_name": actor_display_name(actor, default="System"),
        # The web app's ticket page (frontend route /service-desk/:key).
        "deep_link": f"/service-desk/{ticket.key}",
        **(extra or {}),
    }

    def payload(subject: str, message: str, **more: Any) -> dict[str, Any]:
        return {**base_payload, "subject": f"[{ticket.key}] {subject}", "message": message, **more}

    def send(
        recipients: Iterable[Any],
        channels: Iterable[OutboxChannel],
        body: dict[str, Any],
        *,
        notify_actor: bool = False,
    ) -> None:
        _fan_out(event_id, recipients, channels, body, exclude_pk=None if notify_actor else actor_pk)

    assignee = ticket.assignee
    if assignee and (not assignee.is_active or not can_view_ticket(assignee, ticket)):
        assignee = None

    with transaction.atomic():
        if event_name == "ticket_created":
            send(
                [ticket.requester],
                BOTH_CHANNELS,
                payload(
                    f"Ticket Created: {ticket.subject}", f"Your ticket [{ticket.key}] has been submitted successfully."
                ),
                notify_actor=True,  # confirmation goes to the requester even when they filed it themselves
            )
            if assignee:
                send(
                    [assignee],
                    BOTH_CHANNELS,
                    payload(f"Ticket Assigned: {ticket.subject}", f"You have been assigned to ticket [{ticket.key}]."),
                    notify_actor=True,
                )
            send(
                _team_or_all_agents(ticket),
                IN_APP_ONLY,
                payload(
                    f"New Service Desk Ticket: {ticket.subject}",
                    f"A new service desk ticket [{ticket.key}] has been opened.",
                ),
            )
            send(
                _watchers(ticket),
                IN_APP_ONLY,
                payload(f"Watching: {ticket.subject}", f"You are watching [{ticket.key}]."),
            )

        elif event_name == "ticket_assigned":
            if assignee:
                send(
                    [assignee],
                    BOTH_CHANNELS,
                    payload(f"Ticket Assigned: {ticket.subject}", f"You have been assigned to ticket [{ticket.key}]."),
                    notify_actor=True,  # self-assignment still gets a confirmation
                )
            send(
                [ticket.requester, *_watchers(ticket)],
                BOTH_CHANNELS,
                payload(
                    f"Assignee Updated: {ticket.subject}",
                    f"Ticket [{ticket.key}] is now assigned to {actor_display_name(ticket.assignee, default='nobody')}.",
                ),
            )

        elif event_name == "ticket_updated":
            rows = (extra or {}).get("changes") or []
            if rows:
                labels = [row["label"].lower() for row in rows]
                summary = labels[0] if len(labels) == 1 else f"{', '.join(labels[:-1])} and {labels[-1]}"
                send(
                    [ticket.requester, assignee, *_watchers(ticket)],
                    BOTH_CHANNELS,
                    payload(
                        f"Ticket Updated: {ticket.subject}",
                        f"{base_payload['actor_name']} updated the {summary} of ticket [{ticket.key}].",
                    ),
                )

        elif event_name == "ticket_routed":
            send(
                _team_or_all_agents(ticket),
                IN_APP_ONLY,
                payload(f"Routed to your team: {ticket.subject}", f"Ticket [{ticket.key}] was routed to your queue."),
            )

        elif event_name == "comment_added":
            if extra and extra.get("visibility") == "internal":
                # Internal note: assignee, prior commenting agents and the team lead (in-app only)
                recipients: list[Any] = []
                if assignee:
                    recipients.append(assignee)
                prior_author_ids = (
                    ticket.comments.exclude(author_id=actor_pk).values_list("author_id", flat=True).distinct()
                )
                recipients.extend(User.objects.filter(pk__in=list(prior_author_ids), is_active=True))
                from core.service_desk.features.tickets.application.policies import is_service_desk_agent

                send(
                    [r for r in recipients if is_service_desk_agent(r)],
                    IN_APP_ONLY,
                    payload(
                        f"New Internal Note: {ticket.subject}", f"A new internal note was added to [{ticket.key}]."
                    ),
                )
            else:
                send(
                    [ticket.requester, assignee, *_watchers(ticket)],
                    BOTH_CHANNELS,
                    payload(f"New Comment: {ticket.subject}", f"A new comment was added to ticket [{ticket.key}]."),
                )

        elif event_name == "status_changed":
            send(
                [ticket.requester, assignee, *_watchers(ticket)],
                BOTH_CHANNELS,
                payload(
                    f"Status Changed to {ticket.status.name}: {ticket.subject}",
                    f"Ticket [{ticket.key}] status changed to {ticket.status.name}.",
                ),
            )

        elif event_name == "ticket_resolved":
            send(
                [ticket.requester, *_watchers(ticket)],
                BOTH_CHANNELS,
                payload(
                    f"Resolved: {ticket.subject}",
                    f"Your ticket [{ticket.key}] has been marked Resolved.\n\nResolution:\n{ticket.resolution_summary}",
                    reopen_link=f"/support/tickets/{ticket.key}/reopen",
                    csat_link=f"/support/tickets/{ticket.key}/csat",
                ),
                notify_actor=True,
            )

        elif event_name == "ticket_reopened":
            recipients = [assignee] if assignee else _team_or_all_agents(ticket)
            send(
                [*recipients, *_watchers(ticket)],
                BOTH_CHANNELS,
                payload(f"Ticket Reopened: {ticket.subject}", f"Ticket [{ticket.key}] has been reopened."),
            )

        elif event_name == "sla_breached":
            sla_kind = (extra or {}).get("sla_kind", "resolution")
            lead = ticket.team.lead if getattr(ticket, "team", None) else None
            send(
                [assignee, lead] if assignee or lead else _team_or_all_agents(ticket),
                BOTH_CHANNELS,
                payload(
                    f"SLA Breached ({sla_kind}): {ticket.subject}",
                    f"Ticket [{ticket.key}] has breached its {sla_kind} SLA.",
                ),
            )
