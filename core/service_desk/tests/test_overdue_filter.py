"""`overdue=true` on the ticket list, and the queue stats count of the same tickets."""

from datetime import timedelta

import pytest
from django.utils import timezone

from core.service_desk.contracts import TicketType
from core.service_desk.models.ticket import Ticket


def _ticket(setup, requester, subject, **fields):
    defaults = {
        "subject": subject,
        "description": "Overdue filter check.",
        "category": setup["category"],
        "priority": setup["priority_med"],
        "status": setup["status_open"],
        "requester": requester,
        "created_by": requester,
    }
    return Ticket.objects.create(**{**defaults, **fields})


@pytest.mark.django_db
def test_overdue_filter_matches_sla_and_due_date_deadlines(service_desk_setup, agent_client, requester_user):
    now = timezone.now()
    today = timezone.localdate()
    s = service_desk_setup
    sla_late = _ticket(s, requester_user, "SLA passed", resolution_due_at=now - timedelta(hours=1))
    due_late = _ticket(s, requester_user, "Due date passed", due_date=today - timedelta(days=1))
    _ticket(s, requester_user, "Due today", due_date=today)
    _ticket(s, requester_user, "SLA ahead", resolution_due_at=now + timedelta(hours=4))
    _ticket(s, requester_user, "SLA paused", resolution_due_at=now - timedelta(hours=1), sla_paused_at=now)
    _ticket(
        s,
        requester_user,
        "Feedback runs no SLA",
        ticket_type=TicketType.FEEDBACK.value,
        resolution_due_at=now - timedelta(hours=1),
    )
    _ticket(
        s,
        requester_user,
        "Resolved late",
        status=s["status_resolved"],
        due_date=today - timedelta(days=3),
        resolution_due_at=now - timedelta(days=2),
    )

    res = agent_client.get("/api/service-desk/tickets?overdue=true&page_size=50")
    assert res.status_code == 200, res.content
    assert {row["key"] for row in res.json()["data"]} == {sla_late.key, due_late.key}

    not_overdue = agent_client.get("/api/service-desk/tickets?overdue=false&page_size=50").json()["data"]
    assert len(not_overdue) == 5

    stats = agent_client.get("/api/service-desk/tickets/stats").json()["data"]
    assert stats["overdue"] == 2
