"""Read query selector for ticket collections."""

from datetime import date, datetime
from typing import Any

from django.db.models import BooleanField, Case, Prefetch, Q, QuerySet, Value, When
from django.utils import timezone

from core.service_desk.contracts import NON_SLA_TICKET_TYPES, SystemState
from core.service_desk.features.tickets.application.policies import visible_tickets
from core.service_desk.models.label import TicketLabel
from core.service_desk.models.ticket import Ticket

#: Large text columns the list projection never serializes.
_HEAVY_COLUMNS = ("description", "resolution_summary", "root_cause", "csat_comment")


def overdue_q(now: datetime | None = None, today: date | None = None) -> Q:
    """Unfinished tickets past a deadline: the resolution SLA (running, SLA-bound types) or the due date."""
    now = now or timezone.now()
    today = today or timezone.localdate(now)
    sla_overdue = Q(resolution_due_at__lt=now, sla_paused_at__isnull=True) & ~Q(ticket_type__in=NON_SLA_TICKET_TYPES)
    return ~Q(status__system_state=SystemState.DONE.value) & (sla_overdue | Q(due_date__lt=today))


def list_tickets(viewer: Any = None) -> QuerySet[Ticket]:
    """Base query for listing tickets with efficient joins and stable ordering.

    When ``viewer`` is given the result is restricted to tickets that user may see (agents: all;
    requesters: own / created / watched). Always pass the request user from API code.
    """
    qs = (
        Ticket.objects.select_related(
            "category",
            "priority",
            "status",
            "requester",
            "assignee",
            "team",
        )
        .prefetch_related(Prefetch("labels", queryset=TicketLabel.objects.order_by("name")))
        .defer(*_HEAVY_COLUMNS)
        # Case, not a bare expression: a missing deadline must read as False, not NULL.
        .annotate(
            is_overdue=Case(When(overdue_q(), then=Value(True)), default=Value(False), output_field=BooleanField())
        )
        .order_by("priority__rank", "created_at", "id")
    )
    if viewer is not None:
        qs = visible_tickets(qs, viewer)
    return qs
