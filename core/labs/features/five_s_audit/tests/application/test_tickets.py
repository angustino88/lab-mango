"""Support Desk tickets for fixes (phase 4): managers only, one ticket per fix."""

from __future__ import annotations

import pytest

from core.labs.features.five_s_audit import application
from core.labs.features.five_s_audit.exceptions import FiveSPermissionDeniedError, FiveSTicketError
from core.labs.features.five_s_audit.tests.application.test_audits import start
from core.labs.features.five_s_audit.tests.application.test_fixes import raise_fix
from core.labs.features.five_s_audit.tests.factories import make_user
from core.service_desk.models import Ticket, TicketResourceLink
from core.service_desk.tests.conftest import service_desk_setup  # noqa: F401 - fixture

pytestmark = pytest.mark.django_db


@pytest.fixture
def fix(admin, room):
    audit = start(admin, room)
    return raise_fix(audit, admin, make_user("member", username="ticket-fixer"), title="Replace the lamp")


def test_a_manager_opens_one_ticket_linked_to_the_place(service_desk_setup, admin, room, fix):  # noqa: F811
    updated = application.raise_ticket(fix.pk, actor=admin)

    ticket = Ticket.objects.get(key=updated.ticket_key)
    assert ticket.subject == f"5S fix at {room.name}: Replace the lamp"
    assert "Check: " in ticket.description
    assert ticket.due_date == fix.due_date
    assert TicketResourceLink.objects.filter(ticket=ticket, resource_type="room", resource_id=str(room.pk)).exists()
    events = updated.event_list  # type: ignore[attr-defined]
    assert events[-1].comment == f"Support Desk ticket {ticket.key}"

    again = application.raise_ticket(fix.pk, actor=admin)
    assert again.ticket_key == updated.ticket_key
    assert Ticket.objects.count() == 1


def test_only_managers_open_tickets(service_desk_setup, operator, fix):  # noqa: F811
    with pytest.raises(FiveSPermissionDeniedError):
        application.raise_ticket(fix.pk, actor=operator)


def test_a_closed_support_desk_becomes_a_ticket_error(admin, fix):
    with pytest.raises(FiveSTicketError):
        application.raise_ticket(fix.pk, actor=admin)
    fix.refresh_from_db()
    assert fix.ticket_key == ""
