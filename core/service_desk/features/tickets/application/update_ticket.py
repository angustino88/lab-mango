"""Update service desk ticket command use case."""

from dataclasses import dataclass
from datetime import date
from typing import Any

from django.db import transaction
from django.utils import timezone

from core.service_desk.contracts import NON_SLA_TICKET_TYPES, ActivityEventType, SystemState, TicketType
from core.service_desk.exceptions import (
    ConcurrencyConflictError,
    InvalidFieldValueError,
    PermissionDeniedError,
    RequestLockedByApprovalError,
    TicketNotFoundError,
)
from core.service_desk.features.tickets.application.business_time import configured_calendar
from core.service_desk.features.tickets.application.notifications import notified_changes, queue_ticket_notifications
from core.service_desk.features.tickets.application.policies import (
    approval_of,
    can_change_category_or_priority,
    can_modify_ticket_fields,
    can_triage_ticket,
    can_view_ticket,
    is_approval_missing,
)
from core.service_desk.features.tickets.application.shared import UNSET, actor_display_name
from core.service_desk.features.tickets.application.sla import compute_deadlines, sla_applies, ticket_calendar
from core.service_desk.features.tickets.application.triage import (
    derive_priority,
    get_or_create_labels,
    label_names,
    label_names_for_ids,
    lock_labels_for_ids,
    normalize_label_names,
    validate_impact_urgency,
    validate_parent,
)
from core.service_desk.models.activity import TicketActivity
from core.service_desk.models.category import TicketCategory
from core.service_desk.models.priority import TicketPriority
from core.service_desk.models.settings import ServiceDeskSettings
from core.service_desk.models.team import ServiceDeskTeam
from core.service_desk.models.ticket import Ticket

_TICKET_TYPES = {t.value for t in TicketType}
#: What an approver decides on; the requester cannot change it once the approval exists.
_APPROVED_TEXT = frozenset({"subject", "description", "ticket_type", "category"})


@dataclass(frozen=True, slots=True)
class UpdateTicketInput:
    """Partial update. ``None`` means "leave unchanged"; use the ``clear_*`` flags to blank nullable fields."""

    ticket_key: str
    version: int
    subject: str | None = None
    description: str | None = None
    category_id: int | None = None
    priority_id: int | None = None
    ticket_type: str | None = None
    impact: str | None = None
    urgency: str | None = None
    external_reference: str | None = None
    due_date: date | None = UNSET
    # Agent-only triage fields
    team_id: int | None = UNSET
    labels: tuple[str, ...] | None = None
    label_ids: tuple[int, ...] | None = None
    parent_key: str | None = UNSET


def update_ticket(command: UpdateTicketInput, *, actor: Any) -> Ticket:
    """Apply partial updates to a ticket with optimistic locking and audit logging."""
    ticket = (
        Ticket.objects.select_related("category", "priority", "status", "requester", "team", "parent", "approval")
        .filter(key=command.ticket_key)
        .first()
    )
    if not ticket or not can_view_ticket(actor, ticket):
        raise TicketNotFoundError(f"Ticket {command.ticket_key} not found.")

    if not can_modify_ticket_fields(actor, ticket):
        raise PermissionDeniedError("You do not have permission to modify this ticket.")

    is_agent = can_triage_ticket(actor)
    changes: dict[str, dict[str, Any]] = {}
    updates: dict[str, Any] = {}
    priority_changed: TicketPriority | None = None
    new_team: ServiceDeskTeam | None = None
    team_changed = False
    new_labels = None

    if command.subject is not None and command.subject != ticket.subject:
        changes["subject"] = {"old": ticket.subject, "new": command.subject}
        updates["subject"] = command.subject

    if command.description is not None and command.description != ticket.description:
        changes["description"] = {"old": ticket.description, "new": command.description}
        updates["description"] = command.description

    if command.category_id is not None and command.category_id != ticket.category_id:
        if not can_change_category_or_priority(actor):
            raise PermissionDeniedError("Only service desk agents and administrators can change category.")
        category = TicketCategory.objects.filter(pk=command.category_id, is_active=True).first()
        if not category:
            raise PermissionDeniedError(f"Category {command.category_id} not found.")
        changes["category"] = {"old": ticket.category.name, "new": category.name}
        updates["category"] = category

    if command.priority_id is not None and command.priority_id != ticket.priority_id:
        if not can_change_category_or_priority(actor):
            raise PermissionDeniedError("Only service desk agents and administrators can change priority.")
        priority = TicketPriority.objects.filter(pk=command.priority_id, is_active=True).first()
        if not priority:
            raise PermissionDeniedError(f"Priority {command.priority_id} not found.")
        changes["priority"] = {"old": ticket.priority.name, "new": priority.name}
        updates["priority"] = priority
        updates["is_priority_set_by_hand"] = True
        priority_changed = priority

    if command.ticket_type is not None and command.ticket_type != ticket.ticket_type:
        if command.ticket_type not in _TICKET_TYPES:
            raise InvalidFieldValueError(f"Invalid ticket type '{command.ticket_type}'.")
        changes["ticket_type"] = {"old": ticket.ticket_type, "new": command.ticket_type}
        updates["ticket_type"] = command.ticket_type

    validate_impact_urgency(command.impact, command.urgency)
    if command.impact is not None and command.impact != ticket.impact:
        changes["impact"] = {"old": ticket.impact, "new": command.impact}
        updates["impact"] = command.impact
    if command.urgency is not None and command.urgency != ticket.urgency:
        changes["urgency"] = {"old": ticket.urgency, "new": command.urgency}
        updates["urgency"] = command.urgency

    if not is_agent and approval_of(ticket) is not None and _APPROVED_TEXT & updates.keys():
        raise RequestLockedByApprovalError(
            "This request was sent for approval, so its text cannot change. Add a comment, or file a new request."
        )

    # The priority follows impact and urgency, unless it was set by hand (now or earlier).
    is_priority_derived = False
    if is_agent and command.priority_id is None and ("impact" in updates or "urgency" in updates):
        was_set_by_hand = ticket.is_priority_set_by_hand
        if was_set_by_hand is None:  # older ticket: by hand if the priority is not the derived one
            previous = derive_priority(ticket.impact, ticket.urgency)
            was_set_by_hand = ticket.priority_id != previous.pk if previous else not ticket.priority.is_default
        derived = (
            derive_priority(updates.get("impact", ticket.impact), updates.get("urgency", ticket.urgency))
            or TicketPriority.objects.filter(is_default=True, is_active=True).first()
        )
        if derived is not None and derived.pk != ticket.priority_id and not was_set_by_hand:
            changes["priority"] = {"old": ticket.priority.name, "new": derived.name}
            updates["priority"] = derived
            priority_changed = derived
            is_priority_derived = True

    if command.external_reference is not None and command.external_reference != ticket.external_reference:
        changes["external_reference"] = {"old": ticket.external_reference, "new": command.external_reference}
        updates["external_reference"] = command.external_reference

    if command.due_date is None and ticket.due_date is not None:
        changes["due_date"] = {"old": ticket.due_date.isoformat(), "new": None}
        updates["due_date"] = None
    elif command.due_date is not UNSET and command.due_date is not None and command.due_date != ticket.due_date:
        changes["due_date"] = {
            "old": ticket.due_date.isoformat() if ticket.due_date else None,
            "new": command.due_date.isoformat(),
        }
        updates["due_date"] = command.due_date

    # --- agent-only triage -------------------------------------------------
    wants_triage = (
        command.team_id is not UNSET
        or command.labels is not None
        or command.label_ids is not None
        or command.parent_key is not UNSET
    )
    if wants_triage and not is_agent:
        raise PermissionDeniedError("Only service desk agents and administrators can change team, labels or parent.")

    if command.team_id is None and ticket.team_id is not None:
        changes["team"] = {"old": ticket.team.name, "new": None}
        updates["team"] = None
        team_changed = True
    elif command.team_id is not UNSET and command.team_id is not None and command.team_id != ticket.team_id:
        new_team = ServiceDeskTeam.objects.filter(pk=command.team_id, is_active=True).first()
        if not new_team:
            raise InvalidFieldValueError(f"Team {command.team_id} is not active or does not exist.")
        changes["team"] = {"old": ticket.team.name if ticket.team else None, "new": new_team.name}
        updates["team"] = new_team
        team_changed = True

    requested_labels = command.labels
    if command.label_ids is not None:
        requested_labels = tuple(label_names_for_ids(command.label_ids))
    if requested_labels is not None:
        wanted = normalize_label_names(requested_labels)
        current = label_names(ticket)
        if sorted(wanted) != current:
            changes["labels"] = {"old": current, "new": sorted(wanted)}
            new_labels = wanted

    if command.parent_key is None and ticket.parent_id is not None:
        changes["parent"] = {"old": ticket.parent.key, "new": None}
        updates["parent"] = None
    elif (
        command.parent_key is not UNSET
        and command.parent_key is not None
        and (ticket.parent is None or ticket.parent.key != command.parent_key)
    ):
        parent = Ticket.objects.filter(key=command.parent_key).first()
        if not parent:
            raise TicketNotFoundError(f"Parent ticket {command.parent_key} not found.")
        validate_parent(ticket, parent)
        changes["parent"] = {"old": ticket.parent.key if ticket.parent else None, "new": parent.key}
        updates["parent"] = parent

    if not updates and new_labels is None:
        return ticket

    # Re-evaluate open SLA windows when priority changes or when reclassifying between SLA and non-SLA types.
    final_ticket_type = updates.get("ticket_type", ticket.ticket_type)
    type_changed = "ticket_type" in updates
    if ticket.status.system_state != SystemState.DONE.value and (priority_changed or type_changed):
        if final_ticket_type in NON_SLA_TICKET_TYPES:
            updates["response_due_at"] = None
            updates["resolution_due_at"] = None
            updates["sla_paused_at"] = None
            updates["response_breached_at"] = None
            updates["resolution_breached_at"] = None
        elif ticket.ticket_type in NON_SLA_TICKET_TYPES:
            # Becoming SLA-bound: clocks start now, so time spent as feedback never counts as an instant breach.
            now = timezone.now()
            app_settings = ServiceDeskSettings.get_solo()
            clocks_on = sla_applies(final_ticket_type, app_settings=app_settings)
            deadlines = compute_deadlines(priority_changed or ticket.priority, start=now, enabled=clocks_on)
            if ticket.first_response_at is None:
                updates["response_due_at"] = deadlines["response_due_at"]
            updates["resolution_due_at"] = deadlines["resolution_due_at"]
            updates["response_breached_at"] = None
            updates["resolution_breached_at"] = None
            updates["sla_paused_at"] = (
                now if clocks_on and (ticket.status.pauses_sla or is_approval_missing(ticket)) else None
            )
            updates["sla_paused_seconds"] = 0
            updates["is_sla_in_working_hours"] = app_settings.business_hours_enabled
            updates["response_clock_base_at"] = now
            updates["resolution_clock_base_at"] = now
        elif priority_changed:
            # Each clock keeps its own origin (creation, reopen or reclassification); the new targets apply from there.
            app_settings = ServiceDeskSettings.get_solo()
            calendar = ticket_calendar(ticket, configured_calendar(app_settings))
            deadlines = {
                field: compute_deadlines(
                    priority_changed,
                    start=base or ticket.created_at,
                    paused_seconds=ticket.sla_paused_seconds,
                    enabled=app_settings.sla_enabled,
                    calendar=calendar,
                )[field]
                for field, base in (
                    ("response_due_at", ticket.response_clock_base_at),
                    ("resolution_due_at", ticket.resolution_clock_base_at),
                )
            }
            if ticket.first_response_at is None:
                updates["response_due_at"] = deadlines["response_due_at"]
            updates["resolution_due_at"] = deadlines["resolution_due_at"]
            # Moving to a more relaxed priority can un-breach a clock; moving to a stricter one is judged on the next scan.
            now = timezone.now()
            if deadlines["resolution_due_at"] and deadlines["resolution_due_at"] > now:
                updates["resolution_breached_at"] = None
            if (
                ticket.first_response_at is None
                and deadlines["response_due_at"]
                and deadlines["response_due_at"] > now
            ):
                updates["response_breached_at"] = None

    updates["version"] = ticket.version + 1

    with transaction.atomic():
        rows_updated = Ticket.objects.filter(
            pk=ticket.pk,
            version=command.version,
        ).update(**updates)

        if rows_updated == 0:
            raise ConcurrencyConflictError(
                "Ticket has been modified concurrently by another user. Please refresh and retry."
            )

        if new_labels is not None:
            if command.label_ids is not None:
                ticket.labels.set(lock_labels_for_ids(command.label_ids))
            else:
                ticket.labels.set(get_or_create_labels(new_labels))

        ticket.refresh_from_db()

        TicketActivity.objects.create(
            ticket=ticket,
            event_type=ActivityEventType.UPDATED.value,
            actor=actor,
            actor_name=actor_display_name(actor),
            payload={"changes": changes, **({"is_priority_derived": True} if is_priority_derived else {})},
        )

        if team_changed and ticket.team_id:
            queue_ticket_notifications(ticket, "ticket_routed", actor)

        # Only edits in NOTIFIED_UPDATE_FIELDS reach people; the rest stay in the activity history.
        if rows := notified_changes(changes):
            queue_ticket_notifications(ticket, "ticket_updated", actor, {"changes": rows})

    return ticket
