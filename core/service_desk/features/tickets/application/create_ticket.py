"""Create service desk ticket command use case."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction

from core.common.domain.errors import Conflict
from core.service_desk.contracts import (
    ActivityEventType,
    SystemState,
    TicketSource,
    TicketType,
)
from core.service_desk.exceptions import (
    InvalidFieldValueError,
    PermissionDeniedError,
    ResourceAccessDeniedError,
    TicketCreationDisabledError,
    TicketNotFoundError,
)
from core.service_desk.features.tickets.application.adapters import get_adapter
from core.service_desk.features.tickets.application.approvals import request_approval
from core.service_desk.features.tickets.application.auto_assign import AutoAssignment, pick_auto_assignee
from core.service_desk.features.tickets.application.notifications import queue_ticket_notifications
from core.service_desk.features.tickets.application.policies import (
    can_assign_ticket,
    can_create_ticket_on_behalf,
    can_link_resource,
    can_triage_ticket,
)
from core.service_desk.features.tickets.application.request_templates import copy_checklist, snapshot_answers
from core.service_desk.features.tickets.application.shared import actor_display_name
from core.service_desk.features.tickets.application.sla import compute_deadlines, sla_applies
from core.service_desk.features.tickets.application.triage import (
    get_or_create_labels,
    label_names_for_ids,
    lock_labels_for_ids,
    resolve_category,
    resolve_priority,
    sanitize_client_context,
    sanitize_page_path,
    validate_impact_urgency,
    validate_parent,
)
from core.service_desk.models.activity import TicketActivity
from core.service_desk.models.category import TicketCategory
from core.service_desk.models.priority import TicketPriority
from core.service_desk.models.request_template import RequestTemplate
from core.service_desk.models.resource_link import TicketResourceLink
from core.service_desk.models.settings import ServiceDeskSettings
from core.service_desk.models.status import TicketStatus
from core.service_desk.models.team import ServiceDeskTeam
from core.service_desk.models.ticket import Ticket
from core.service_desk.models.watcher import TicketWatcher

User = get_user_model()

_TICKET_TYPES = {t.value for t in TicketType}
_SOURCES = {s.value for s in TicketSource if s is not TicketSource.SYSTEM}


@dataclass(frozen=True, slots=True)
class CreateTicketInput:
    subject: str
    description: str
    category_id: int | None = None
    priority_id: int | None = None
    linked_resources: tuple[tuple[str, str], ...] = ()
    assignee_id: int | None = None
    on_behalf_of_id: int | None = None
    idempotency_key: str | None = None
    ticket_type: str | None = None
    impact: str = ""
    urgency: str = ""
    source: str = TicketSource.WEB.value
    external_reference: str = ""
    page_path: str = ""
    client_context: Mapping[str, Any] | None = None
    due_date: date | None = None
    # Triage fields (service desk agents / administrators only)
    team_id: int | None = None
    labels: tuple[str, ...] = ()
    label_ids: tuple[int, ...] = ()
    parent_key: str | None = None
    watcher_ids: tuple[int, ...] = ()
    request_template_id: int | None = None
    form_answers: Mapping[str, Any] | None = None


_NO_STATUS_MESSAGE = (
    "No active status is configured for service desk tickets. An administrator must add one "
    "(or run `manage.py provision_reference_data` to create the default workflow)."
)


def _resolve_initial_status() -> TicketStatus:
    initial_status = TicketStatus.objects.filter(is_initial=True, is_active=True).first()
    if not initial_status:
        initial_status = TicketStatus.objects.filter(system_state=SystemState.OPEN.value, is_active=True).first()
    if not initial_status:
        initial_status = TicketStatus.objects.filter(is_active=True).first()
    if not initial_status:
        raise TicketCreationDisabledError(_NO_STATUS_MESSAGE)
    return initial_status


def _has_active_priority() -> bool:
    return TicketPriority.objects.filter(is_active=True).exists()


def create_ticket(command: CreateTicketInput, *, actor: Any) -> Ticket:
    """Create a new service desk ticket within an atomic transaction."""
    if not actor or not actor.is_authenticated:
        raise PermissionDeniedError("Authentication is required to create a ticket.")

    def previous_creation() -> Ticket | None:
        if not command.idempotency_key:
            return None
        existing = Ticket.objects.filter(idempotency_key=command.idempotency_key).first()
        if existing and existing.created_by_id != actor.pk:
            raise Conflict("This ticket creation key is already in use.", code="idempotency_key_conflict")
        return existing

    if existing := previous_creation():
        return existing

    app_settings = ServiceDeskSettings.get_solo()

    # FR-26: Block creation until a category, a priority and a status are defined
    has_active_category = TicketCategory.objects.filter(is_active=True).exists()
    has_active_priority = _has_active_priority()
    if not has_active_category or not has_active_priority:
        raise TicketCreationDisabledError(
            "Ticket creation is disabled until an administrator defines at least one category and one priority."
        )
    if not TicketStatus.objects.filter(is_active=True).exists():
        raise TicketCreationDisabledError(_NO_STATUS_MESSAGE)

    is_agent = can_triage_ticket(actor)

    template: RequestTemplate | None = None
    form_answers: list[dict[str, Any]] = []
    if command.request_template_id is not None:
        template = (
            RequestTemplate.objects.select_related("category", "priority", "team")
            .prefetch_related("approvers")
            .filter(pk=command.request_template_id, is_active=True)
            .first()
        )
        if template is None:
            raise InvalidFieldValueError(f"Request template {command.request_template_id} is not available.")
        form_answers = snapshot_answers(template, command.form_answers or {})
    elif command.form_answers:
        raise InvalidFieldValueError("Answers need the request template they belong to.")

    ticket_type = command.ticket_type or (template.ticket_type if template else app_settings.default_ticket_type)
    if ticket_type not in _TICKET_TYPES:
        raise InvalidFieldValueError(f"Invalid ticket type '{ticket_type}'.")
    if command.source not in _SOURCES:
        raise InvalidFieldValueError(f"Invalid source '{command.source}'.")
    validate_impact_urgency(command.impact, command.urgency)
    page_path = sanitize_page_path(command.page_path)
    client_context = sanitize_client_context(command.client_context)

    category_id = command.category_id
    if category_id is None and template and template.category and template.category.is_active:
        category_id = template.category_id
    category = resolve_category(explicit_id=category_id, ticket_type=ticket_type)

    # Priority: requesters may be restricted to describing impact/urgency only.
    explicit_priority_id = command.priority_id
    if explicit_priority_id and not is_agent and not app_settings.requesters_can_set_priority:
        explicit_priority_id = None
    if (
        not explicit_priority_id
        and not (command.impact or command.urgency)
        and template
        and template.priority
        and template.priority.is_active
    ):
        explicit_priority_id = template.priority_id
    priority = resolve_priority(
        explicit_id=explicit_priority_id,
        impact=command.impact,
        urgency=command.urgency,
    )

    initial_status = _resolve_initial_status()

    # Determine requester
    requester = actor
    if command.on_behalf_of_id:
        if not can_create_ticket_on_behalf(actor):
            raise PermissionDeniedError(
                "Only service desk agents and administrators can submit tickets on behalf of others."
            )
        target_user = User.objects.filter(pk=command.on_behalf_of_id, is_active=True).first()
        if not target_user:
            raise PermissionDeniedError(f"User {command.on_behalf_of_id} not found.")
        requester = target_user

    # Determine assignee
    assignee = None
    if command.assignee_id is not None:
        if not can_assign_ticket(actor):
            raise PermissionDeniedError("Only service desk agents and administrators can pre-assign tickets.")
        assignee = User.objects.filter(pk=command.assignee_id, is_active=True).first()
        if assignee is None:
            raise InvalidFieldValueError("Select an active assignee.")

    # Agent-only triage fields
    if not is_agent and (
        command.team_id or command.labels or command.label_ids or command.parent_key or command.watcher_ids
    ):
        raise PermissionDeniedError(
            "Only service desk agents and administrators can set team, labels, parent or watchers."
        )
    wanted_labels = tuple(command.labels) + tuple(label_names_for_ids(command.label_ids))

    team = None
    if command.team_id:
        team = ServiceDeskTeam.objects.filter(pk=command.team_id, is_active=True).first()
        if not team:
            raise InvalidFieldValueError(f"Team {command.team_id} is not active or does not exist.")
    elif template and template.team and template.team.is_active:
        team = template.team
    elif category.default_team_id and category.default_team.is_active:
        team = category.default_team

    parent = None
    if command.parent_key:
        parent = Ticket.objects.filter(key=command.parent_key).first()
        if not parent:
            raise TicketNotFoundError(f"Parent ticket {command.parent_key} not found.")
        validate_parent(None, parent)

    watchers = list(User.objects.filter(pk__in=command.watcher_ids, is_active=True)) if command.watcher_ids else []

    try:
        with transaction.atomic():
            # No explicit assignee: the category delegate or the team's strategy may pick one (locks the team row).
            auto: AutoAssignment | None = None
            if assignee is None:
                auto = pick_auto_assignee(category=category, team=team, requester_id=requester.pk)
                if auto is not None:
                    assignee = auto.assignee

            ticket = Ticket.objects.create(
                subject=command.subject,
                description=command.description,
                ticket_type=ticket_type,
                source=command.source,
                impact=command.impact or "",
                urgency=command.urgency or "",
                external_reference=command.external_reference,
                page_path=page_path,
                client_context=client_context,
                due_date=command.due_date,
                category=category,
                priority=priority,
                status=initial_status,
                requester=requester,
                created_by=actor,
                assignee=assignee,
                team=team,
                parent=parent,
                idempotency_key=command.idempotency_key,
                request_template=template,
                form_answers=form_answers,
                is_sla_in_working_hours=app_settings.business_hours_enabled,
                is_priority_set_by_hand=bool(explicit_priority_id),
            )

            # SLA deadlines are measured from the moment the ticket was created, except for non-SLA feedback types.
            clocks_on = sla_applies(ticket_type, app_settings=app_settings)
            deadlines = compute_deadlines(priority, start=ticket.created_at, enabled=clocks_on)
            clock_values: dict[str, Any] = dict(deadlines)
            if clocks_on and (initial_status.pauses_sla or (template and template.approvers.all())):
                clock_values["sla_paused_at"] = ticket.created_at  # the clocks wait for the approval
            for field, value in clock_values.items():
                setattr(ticket, field, value)
            if any(clock_values.values()):
                ticket.save(update_fields=list(clock_values))
            if template:
                copy_checklist(ticket, template)

            if command.label_ids:
                ticket.labels.set(lock_labels_for_ids(command.label_ids) + get_or_create_labels(command.labels))
            elif wanted_labels:
                ticket.labels.set(get_or_create_labels(wanted_labels))

            TicketWatcher.objects.bulk_create(
                [TicketWatcher(ticket=ticket, user=user, added_by=actor) for user in watchers],
                ignore_conflicts=True,
            )

            # Link resources
            for res_type, res_id in command.linked_resources:
                if not can_link_resource(actor, res_type, res_id):
                    raise ResourceAccessDeniedError(f"You do not have access to link {res_type} {res_id}.")
                adapter = get_adapter(res_type)
                snapshot = adapter.snapshot(res_id)
                TicketResourceLink.objects.create(
                    ticket=ticket,
                    resource_type=res_type,
                    resource_id=str(res_id),
                    snapshot=snapshot,
                    linked_by=actor,
                )

            # Append activity log
            actor_name = actor_display_name(actor)
            activity_payload = {
                "subject": ticket.subject,
                "ticket_type": ticket.ticket_type,
                "category": category.name,
                "priority": priority.name,
                "status": initial_status.name,
                "requester_id": requester.pk,
                "requester_name": getattr(requester, "username", ""),
                "team": team.name if team else "",
                "source": ticket.source,
            }
            if page_path:
                activity_payload["page_path"] = page_path
            if assignee:
                activity_payload["assignee"] = actor_display_name(assignee)
            if auto is not None:
                activity_payload["auto_assignment_rule"] = auto.rule.value
            if command.impact or command.urgency:
                activity_payload["impact"] = command.impact
                activity_payload["urgency"] = command.urgency
            if template:
                activity_payload["request_template"] = template.name
            if parent:
                activity_payload["parent"] = parent.key
            if command.on_behalf_of_id and requester.pk != actor.pk:
                activity_payload["on_behalf_of"] = f"Created by {actor_name} on behalf of {requester.username}"

            TicketActivity.objects.create(
                ticket=ticket,
                event_type=ActivityEventType.CREATED.value,
                actor=actor,
                actor_name=actor_name,
                payload=activity_payload,
            )

            # Outbox notifications
            queue_ticket_notifications(ticket, "ticket_created", actor)
            if template:
                request_approval(ticket, template)
    except IntegrityError:
        # Concurrent retry with the same idempotency key lost the race: hand back the winner.
        if existing := previous_creation():
            return existing
        raise

    return ticket
