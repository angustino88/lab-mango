"""Agent workspace: who else has a ticket open, personal saved views, and bulk changes."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.common.domain.errors import DetailMessage, DomainError
from core.service_desk.exceptions import (
    InvalidFieldValueError,
    PermissionDeniedError,
    RecordNotFoundError,
    SavedViewNameConflictError,
    TicketNotFoundError,
)
from core.service_desk.features.tickets.application.assign_ticket import AssignTicketInput, assign_ticket
from core.service_desk.features.tickets.application.policies import is_service_desk_agent
from core.service_desk.features.tickets.application.shared import get_ticket_for_actor
from core.service_desk.features.tickets.application.transition_ticket import TransitionTicketInput, transition_ticket
from core.service_desk.features.tickets.application.update_ticket import UpdateTicketInput, update_ticket
from core.service_desk.models.presence import TicketPresence
from core.service_desk.models.saved_view import TicketSavedView
from core.service_desk.models.ticket import Ticket

#: The page sends a heartbeat every 20 seconds; three missed ones mean the agent left.
PRESENCE_LIFETIME = timedelta(seconds=60)
MAX_SAVED_VIEWS = 50
MAX_BULK_OPERATIONS = 100


def record_presence(ticket_key: str, *, is_replying: bool, actor: Any) -> list[TicketPresence]:
    """Refresh the agent's own heartbeat and return the other agents on the ticket.

    Race guard: one atomic upsert on ``ticket_presence_once_per_user``.
    """
    ticket = get_ticket_for_actor(ticket_key, actor)
    if not is_service_desk_agent(actor):
        raise PermissionDeniedError("Only service desk agents share their presence.")
    now = timezone.now()
    TicketPresence.objects.bulk_create(
        [TicketPresence(ticket=ticket, user=actor, is_replying=is_replying, seen_at=now)],
        update_conflicts=True,
        unique_fields=["ticket", "user"],
        update_fields=["is_replying", "seen_at"],
    )
    return list(
        TicketPresence.objects.select_related("user")
        .filter(ticket=ticket, seen_at__gte=now - PRESENCE_LIFETIME)
        .exclude(user=actor)
        .order_by("seen_at", "id")[:20]
    )


def create_saved_view(*, name: str, query: str, actor: Any) -> TicketSavedView:
    """Save the caller's current queue filter. Race guards: ``saved_view_name_per_user``; the user row lock."""
    if not is_service_desk_agent(actor):
        raise PermissionDeniedError("Only service desk agents can save queue views.")
    name = name.strip()
    query = query.strip().removeprefix("?")
    if not name:
        raise InvalidFieldValueError("Name the view.")
    if any(ord(ch) <= 32 or ch in "#<>\"'\\" for ch in query):
        raise InvalidFieldValueError("The view is not a valid query string.")
    try:
        with transaction.atomic():
            # Serializes this user's creations, so the limit holds under concurrent requests.
            get_user_model().objects.select_for_update(no_key=True).get(pk=actor.pk)
            if TicketSavedView.objects.filter(user=actor).count() >= MAX_SAVED_VIEWS:
                raise InvalidFieldValueError(f"You can keep at most {MAX_SAVED_VIEWS} saved views. Delete one first.")
            return TicketSavedView.objects.create(user=actor, name=name, query=query)
    except IntegrityError as error:
        if getattr(getattr(error.__cause__, "diag", None), "constraint_name", None) != "saved_view_name_per_user":
            raise
        raise SavedViewNameConflictError(f"You already have a view named '{name}'.") from error


def delete_saved_view(view_id: int, *, actor: Any) -> None:
    deleted, _ = TicketSavedView.objects.filter(pk=view_id, user=actor).delete()
    if not deleted:
        raise RecordNotFoundError(f"Saved view {view_id} not found.")


@dataclass(frozen=True, slots=True)
class BulkOperation:
    ticket_id: int
    action: str  # update | assign | transition
    data: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class BulkResult:
    id: int
    error: DomainError | None = None

    @property
    def is_applied(self) -> bool:
        return self.error is None


def _apply(ticket: Ticket | None, operation: BulkOperation, actor: Any) -> None:
    if ticket is None:
        raise TicketNotFoundError(f"Ticket {operation.ticket_id} not found.")
    data = operation.data
    if operation.action == "assign":
        assign_ticket(AssignTicketInput(ticket.key, data["assignee_id"], ticket.version), actor=actor)
    elif operation.action == "transition":
        transition_ticket(TransitionTicketInput(ticket_key=ticket.key, version=ticket.version, **data), actor=actor)
    else:
        update_ticket(UpdateTicketInput(ticket_key=ticket.key, version=ticket.version, **data), actor=actor)


def bulk_change_tickets(operations: Sequence[BulkOperation], *, is_atomic: bool, actor: Any) -> list[BulkResult]:
    """Apply one existing command per ticket (response standard BLK-2).

    Atomic: all tickets are locked in primary-key order, and the first failure rolls everything back. Partial: every
    operation has its own transaction and result. Each command keeps its own permission checks and history rows.
    """
    if not is_service_desk_agent(actor):
        raise PermissionDeniedError("Only service desk agents and administrators can change tickets in bulk.")
    if not is_atomic:
        results = []
        for operation in operations:
            try:
                with transaction.atomic():
                    ticket = Ticket.objects.select_for_update().filter(pk=operation.ticket_id).first()
                    _apply(ticket, operation, actor)
                results.append(BulkResult(operation.ticket_id))
            except DomainError as error:
                results.append(BulkResult(operation.ticket_id, error))
        return results
    with transaction.atomic():
        ids = [operation.ticket_id for operation in operations]
        tickets = {t.pk: t for t in Ticket.objects.select_for_update().filter(pk__in=ids).order_by("pk")}
        for index, operation in enumerate(operations):
            try:
                _apply(tickets.get(operation.ticket_id), operation, actor)
            except DomainError as error:
                error.details = {f"operations[{index}]": DetailMessage(error.message, error.code)}
                raise
    return [BulkResult(operation.ticket_id) for operation in operations]
