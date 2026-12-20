"""Data sent to the Power Automate flow (``SERVICE_DESK_TEAMS_WORKFLOW_URL``) for ticket events.

The backend sends plain data plus a ready-made Adaptive Card (``card``): the flow can post the card as is, or
parse the data and design its own message. Contract: ``docs/power-automate.md`` and
``docs/power-automate-payload.schema.json`` next to this feature; ``tests/application/test_power_automate_payload.py``
validates every body against that schema.

Never sent: ticket descriptions, comment text, resolution text or other long free text. The ticket subject is
sent and shown in the card.
"""

from datetime import datetime
from typing import Any

from django.conf import settings
from django.utils import timezone

from core.infrastructure.teams.cards import adaptive_card
from core.service_desk.contracts import RESOLUTION_CODE_CHOICES, TICKET_TYPE_CHOICES
from core.service_desk.features.tickets.application.shared import actor_display_name
from core.service_desk.models.ticket import Ticket

SCHEMA_VERSION = "1.0"

#: Internal event name -> ``event_type`` sent to the flow. Events not listed (field edits, internal notes) are not sent.
FLOW_EVENT_TYPES = {
    "ticket_created": "ticket.created_unassigned",  # only when nobody owns the new ticket
    "ticket_assigned": "ticket.assigned",
    "ticket_routed": "ticket.routed",
    "comment_added": "ticket.comment_added",  # public comments only
    "status_changed": "ticket.status_changed",
    "ticket_resolved": "ticket.resolved",
    "ticket_reopened": "ticket.reopened",
    "sla_breached": "ticket.sla_breached",
}

#: Card title and tone per event type.
_CARD_HEADINGS = {
    "ticket.created_unassigned": ("New ticket needs an owner", "warning"),
    "ticket.assigned": ("Ticket assigned", "info"),
    "ticket.routed": ("Ticket routed to a team", "info"),
    "ticket.comment_added": ("New comment on a ticket", "info"),
    "ticket.status_changed": ("Ticket status changed", "info"),
    "ticket.resolved": ("Ticket resolved", "success"),
    "ticket.reopened": ("Ticket reopened", "warning"),
    "ticket.sla_breached": ("SLA breached", "danger"),
}

_TYPE_LABELS = dict(TICKET_TYPE_CHOICES)
_RESOLUTION_LABELS = dict(RESOLUTION_CODE_CHOICES)


def absolute_link(path: str) -> str:
    """``SERVICE_DESK_BASE_URL`` + an app route (``/service-desk/SUP-1``); the path unchanged if no base is set."""
    base = (getattr(settings, "SERVICE_DESK_BASE_URL", "") or "").rstrip("/")
    if path.startswith("/") and base:
        return f"{base}{path}"
    return path


def _iso(value: datetime | None) -> str | None:
    return value.isoformat().replace("+00:00", "Z") if value else None


def _local(value: datetime | None) -> str:
    """'Tue 20 Oct 2026, 17:30' in ``TIME_ZONE``; empty when there is no value."""
    return f"{timezone.localtime(value):%a %d %b %Y, %H:%M}" if value else ""


def _card(event_type: str, ticket: Ticket, body: dict[str, Any]) -> dict[str, Any]:
    title, tone = _CARD_HEADINGS[event_type]
    info, details = body["ticket"], body["details"]
    facts = [
        ("Ticket", f"{ticket.key} · {ticket.subject}"),
        ("Type", info["type"]["label"]),
        ("Priority", info["priority"]["name"]),
        ("Status", info["status"]["name"]),
        ("Category", info["category"]),
        ("Team", info["team"]),
        ("Requester", (info["requester"] or {}).get("name")),
        ("Assignee", (info["assignee"] or {}).get("name") or "Unassigned"),
        ("Resolution", (details.get("resolution_code") or {}).get("label")),
        ("Response due", _local(ticket.response_due_at)),
        ("Resolution due", _local(ticket.resolution_due_at)),
        ("Time zone", settings.TIME_ZONE),
    ]
    return adaptive_card(
        title=title, summary=body["summary"], tone=tone, facts=facts, actions=[("Open ticket", info["url"])]
    )


def _person(user: Any) -> dict[str, str] | None:
    if user is None:
        return None
    return {"name": actor_display_name(user), "email": getattr(user, "email", "") or ""}


def _summary(event_type: str, ticket: Ticket, actor_name: str, details: dict[str, Any]) -> str:
    assignee = actor_display_name(ticket.assignee) if ticket.assignee_id else "nobody"
    return {
        "ticket.created_unassigned": f"New ticket {ticket.key} opened by {actor_display_name(ticket.requester)} "
        "has no assignee.",
        "ticket.assigned": f"Ticket {ticket.key} is now assigned to {assignee}.",
        "ticket.routed": f"Ticket {ticket.key} was routed to {ticket.team.name if ticket.team else 'no team'}.",
        "ticket.comment_added": f"{actor_name} commented on ticket {ticket.key}.",
        "ticket.status_changed": f"Ticket {ticket.key} moved to {ticket.status.name}.",
        "ticket.resolved": f"Ticket {ticket.key} was resolved.",
        "ticket.reopened": f"Ticket {ticket.key} was reopened.",
        "ticket.sla_breached": f"Ticket {ticket.key} breached its {details.get('sla_kind', '')} SLA.",
    }[event_type]


def flow_body(
    ticket: Ticket,
    event_name: str,
    *,
    event_id: str,
    actor: Any,
    assignee: Any,
    extra: dict[str, Any] | None,
    occurred_at: datetime,
) -> dict[str, Any] | None:
    """The JSON body for the flow, or ``None`` when this event is not sent to Power Automate.

    ``assignee`` is the ticket's usable assignee (active and able to view it), as the other notifications use.
    """
    event_type = FLOW_EVENT_TYPES.get(event_name)
    extra = extra or {}
    if event_type is None:
        return None
    if event_type == "ticket.created_unassigned" and assignee is not None:
        return None
    if event_type == "ticket.comment_added" and extra.get("visibility") == "internal":
        return None

    details: dict[str, Any] = {}
    if event_type == "ticket.sla_breached":
        details["sla_kind"] = str(extra.get("sla_kind", "resolution"))
    elif event_type == "ticket.resolved" and ticket.resolution_code:
        details["resolution_code"] = {
            "value": ticket.resolution_code,
            "label": str(_RESOLUTION_LABELS.get(ticket.resolution_code, ticket.resolution_code)),
        }

    actor_name = actor_display_name(actor, default="System")
    body = {
        "schema_version": SCHEMA_VERSION,
        "event_id": event_id,
        "event_type": event_type,
        "occurred_at": _iso(occurred_at),
        "summary": _summary(event_type, ticket, actor_name, details),
        "actor": _person(actor),
        "ticket": {
            "key": ticket.key,
            "subject": ticket.subject,
            "url": absolute_link(f"/service-desk/{ticket.key}"),
            "type": {
                "value": ticket.ticket_type,
                "label": str(_TYPE_LABELS.get(ticket.ticket_type, ticket.ticket_type)),
            },
            "status": {"name": ticket.status.name, "state": ticket.status.system_state},
            "priority": {"name": ticket.priority.name, "color": ticket.priority.color_hex or ""},
            "category": ticket.category.name,
            "team": ticket.team.name if ticket.team is not None else None,
            "requester": _person(ticket.requester),
            "assignee": _person(assignee),
            "created_at": _iso(ticket.created_at),
            "response_due_at": _iso(ticket.response_due_at),
            "resolution_due_at": _iso(ticket.resolution_due_at),
        },
        "details": details,
    }
    body["card"] = _card(event_type, ticket, body)
    return body
