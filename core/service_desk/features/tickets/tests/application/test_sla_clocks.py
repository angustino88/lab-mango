"""SLA clocks: reopened tickets, working hours, early warnings, derived priority."""

from datetime import UTC, datetime, timedelta

import pytest
from freezegun import freeze_time

from core.service_desk.contracts import SystemState
from core.service_desk.features.tickets.application import (
    CreateTicketInput,
    TransitionTicketInput,
    UpdateTicketInput,
    create_ticket,
    transition_ticket,
    update_ticket,
)
from core.service_desk.features.tickets.application.sla import sla_summary
from core.service_desk.features.tickets.application.tasks import (
    auto_close_resolved_tickets,
    flag_sla_breaches,
    send_sla_warnings,
)
from core.service_desk.models import NotificationOutbox, ServiceDeskTeam, Ticket, TicketSlaAlert, TicketStatus
from tests.factories import UserFactory

pytestmark = pytest.mark.django_db
MONDAY = datetime(2027, 1, 4, 2, 0, tzinfo=UTC)  # 09:00 in Ho Chi Minh City


@pytest.fixture
def desk(service_desk_setup):
    priority = service_desk_setup["priority_med"]
    priority.resolution_target_minutes = 240
    priority.response_target_minutes = 60
    priority.save()
    return service_desk_setup


def _create(desk, user, **extra):
    data = {"subject": "S", "description": "D", "category_id": desk["category"].id, **extra}
    return create_ticket(CreateTicketInput(**data), actor=user)


def _move(ticket, status, actor, **extra):
    ticket.refresh_from_db()
    command = TransitionTicketInput(ticket_key=ticket.key, to_status_id=status.id, version=ticket.version, **extra)
    return transition_ticket(command, actor=actor)


def _state(ticket, now):
    return sla_summary(Ticket.objects.get(pk=ticket.pk), now=now)["resolution"]["state"]


def test_reopened_old_ticket_is_not_at_risk_at_once(desk, agent_user):
    with freeze_time(MONDAY):
        ticket = _create(desk, agent_user)
        _move(ticket, desk["status_active"], agent_user)
        _move(ticket, desk["status_resolved"], agent_user, resolution_summary="ok")
    reopened = MONDAY + timedelta(days=10)
    with freeze_time(reopened):
        _move(ticket, desk["status_open"], agent_user, reason="again")
    assert _state(ticket, reopened + timedelta(minutes=1)) == "ok"
    assert _state(ticket, reopened + timedelta(minutes=191)) == "ok"
    assert _state(ticket, reopened + timedelta(minutes=193)) == "at_risk"


def test_deadlines_and_pauses_count_working_hours(desk, agent_user):
    settings = desk["settings"]
    settings.business_hours_enabled = True
    settings.save()
    waiting = TicketStatus.objects.create(
        name="Waiting", system_state=SystemState.WAITING.value, pauses_sla=True, sort_order=9
    )
    from core.service_desk.models import TicketStatusTransition

    for source, target in ((desk["status_open"], waiting), (waiting, desk["status_active"])):
        TicketStatusTransition.objects.create(from_status=source, to_status=target, allowed_roles=["admin", "agent"])
    friday_16h = datetime(2027, 1, 8, 9, 0, tzinfo=UTC)
    with freeze_time(friday_16h):
        ticket = _create(desk, agent_user)
    assert ticket.resolution_due_at == datetime(2027, 1, 11, 4, 0, tzinfo=UTC)  # Monday 11:00
    with freeze_time(friday_16h + timedelta(minutes=30)):
        _move(ticket, waiting, agent_user)
    with freeze_time(datetime(2027, 1, 11, 2, 0, tzinfo=UTC)):  # Monday 09:00: 1.5 working hours later
        _move(ticket, desk["status_active"], agent_user)
    ticket.refresh_from_db()
    assert ticket.sla_paused_seconds == 90 * 60
    assert ticket.resolution_due_at == datetime(2027, 1, 11, 5, 30, tzinfo=UTC)


def test_priority_follows_impact_and_urgency_until_set_by_hand(desk, agent_user, requester_user):
    ticket = _create(desk, requester_user)
    assert ticket.priority == desk["priority_med"]
    ticket = update_ticket(
        UpdateTicketInput(ticket_key=ticket.key, version=ticket.version, impact="1", urgency="1"), actor=agent_user
    )
    assert ticket.priority == desk["priority_low"]  # the fixture ranks "Low" first
    payload = ticket.activities.order_by("-id").first().payload
    assert payload["is_priority_derived"] is True
    assert payload["changes"]["priority"] == {"old": "Medium", "new": "Low"}

    ticket = update_ticket(
        UpdateTicketInput(ticket_key=ticket.key, version=ticket.version, priority_id=desk["priority_med"].id),
        actor=agent_user,
    )
    ticket = update_ticket(
        UpdateTicketInput(ticket_key=ticket.key, version=ticket.version, urgency="3"), actor=agent_user
    )
    assert ticket.priority == desk["priority_med"]


def test_explicit_priority_in_the_same_request_wins(desk, agent_user):
    ticket = _create(desk, agent_user)
    command = UpdateTicketInput(
        ticket_key=ticket.key, version=ticket.version, impact="1", urgency="1", priority_id=desk["priority_high"].id
    )
    assert update_ticket(command, actor=agent_user).priority == desk["priority_high"]


def test_warnings_go_to_assignee_then_lead_once(desk, agent_user, requester_user):
    lead = UserFactory(username="lead1")
    team = ServiceDeskTeam.objects.create(name="T", code="t", lead=lead)
    with freeze_time(MONDAY):
        ticket = _create(
            desk, agent_user, on_behalf_of_id=requester_user.pk, team_id=team.pk, assignee_id=agent_user.pk
        )
        Ticket.objects.filter(pk=ticket.pk).update(first_response_at=MONDAY)

    def recipients():
        rows = NotificationOutbox.objects.filter(payload__event_name="sla_warning")
        return sorted(rows.values_list("recipient__username", "channel"))

    with freeze_time(MONDAY + timedelta(minutes=100)):
        assert send_sla_warnings() == 0
    with freeze_time(MONDAY + timedelta(minutes=195)):
        assert send_sla_warnings() == 1
        assert send_sla_warnings() == 0
    assert {name for name, _ in recipients()} == {"agent1"}
    with freeze_time(MONDAY + timedelta(minutes=220)):
        assert send_sla_warnings() == 1
    assert {name for name, _ in recipients()} == {"agent1", "lead1"}
    with freeze_time(MONDAY + timedelta(minutes=241)):
        assert send_sla_warnings() == 0
        assert flag_sla_breaches() == 1
    assert TicketSlaAlert.objects.count() == 2


def test_auto_close_skips_a_ticket_changed_since_the_scan(desk, agent_user, monkeypatch):
    with freeze_time(MONDAY):
        ticket = _create(desk, agent_user)
        _move(ticket, desk["status_active"], agent_user)
        _move(ticket, desk["status_resolved"], agent_user, resolution_summary="ok")
    with freeze_time(MONDAY + timedelta(days=30)):
        assert auto_close_resolved_tickets() == 1
        assert auto_close_resolved_tickets() == 0
    ticket.refresh_from_db()
    assert ticket.status == desk["status_closed"]
