"""Service desk jobs: who is warned and when, duplicate delivery, and retry after a run that failed half way."""

from datetime import UTC, datetime, timedelta

import pytest
from django.utils import timezone
from freezegun import freeze_time

from core.service_desk.features.tickets.application import CreateTicketInput, create_ticket, tasks
from core.service_desk.features.tickets.application.sla import sla_summary
from core.service_desk.features.tickets.application.workspace import record_presence
from core.service_desk.models import (
    NotificationOutbox,
    RequestTemplate,
    ServiceDeskTeam,
    Ticket,
    TicketActivity,
    TicketPresence,
    TicketSlaAlert,
)
from core.service_desk.tests.conftest import _grant_labs_role
from tests.factories import UserFactory

pytestmark = pytest.mark.django_db
MONDAY = datetime(2027, 1, 4, 2, 0, tzinfo=UTC)  # 09:00 in Ho Chi Minh City


def after(minutes):
    return freeze_time(MONDAY + timedelta(minutes=minutes))


@pytest.fixture
def desk(service_desk_setup):
    priority = service_desk_setup["priority_med"]
    priority.resolution_target_minutes = 240
    priority.save()
    return service_desk_setup


@pytest.fixture
def new(desk, agent_user):
    def run(**extra):
        data = {"subject": "S", "description": "D", "category_id": desk["category"].id, **extra}
        with after(0):
            return create_ticket(CreateTicketInput(**data), actor=agent_user)

    return run


def _warned():
    rows = NotificationOutbox.objects.filter(payload__event_name="sla_warning")
    return set(rows.values_list("recipient__username", flat=True))


@pytest.mark.parametrize(
    ("job", "minutes", "event"),
    [(tasks.send_sla_warnings, 200, "sla_warning"), (tasks.flag_sla_breaches, 241, "sla_breached")],
)
def test_failed_run_is_completed_by_the_next_one(job, minutes, event, new, agent_user, monkeypatch):
    first, second = new(assignee_id=agent_user.pk), new(assignee_id=agent_user.pk)
    real = tasks.queue_ticket_notifications

    def fail_on_second(ticket, *args, **kwargs):
        if ticket.pk == second.pk:
            raise RuntimeError("database went away")
        return real(ticket, *args, **kwargs)

    monkeypatch.setattr(tasks, "queue_ticket_notifications", fail_on_second)
    with after(minutes):
        with pytest.raises(RuntimeError):
            job()
        assert list(TicketActivity.objects.filter(event_type=event).values_list("ticket", flat=True)) == [first.pk]
        monkeypatch.setattr(tasks, "queue_ticket_notifications", real)
        assert job() == 1
        assert job() == 0
    for ticket in (first, second):
        assert ticket.activities.filter(event_type=event).count() == 1
        rows = NotificationOutbox.objects.filter(payload__event_name=event, payload__ticket_key=ticket.key)
        assert rows.values("channel").distinct().count() == rows.count() == 2


def test_no_warning_for_paused_met_or_feedback_clocks(new, desk, agent_user):
    template = RequestTemplate.objects.create(name="A", code="a")
    template.approvers.add(UserFactory(username="boss"))
    new(request_template_id=template.pk)
    new(ticket_type="feedback")
    finished = new()
    Ticket.objects.filter(pk=finished.pk).update(status=desk["status_resolved"], resolved_at=MONDAY)
    with after(230):
        assert tasks.send_sla_warnings() == 0
        running = new()
        assert tasks.send_sla_warnings() == 1  # the running ticket only; without a team lead nobody is escalated to
    assert set(TicketSlaAlert.objects.values_list("ticket", flat=True)) == {running.pk}


def test_unassigned_ticket_warns_the_team_and_only_the_team(new):
    member = UserFactory(username="member")
    for user in (member, UserFactory(username="other")):
        _grant_labs_role(user, "coord", 410001)
    team = ServiceDeskTeam.objects.create(name="T", code="t")
    team.members.add(member)
    new(team_id=team.pk)
    with after(200):
        assert tasks.send_sla_warnings() == 1
    assert _warned() == {"member"}


def test_a_reopened_clock_and_the_response_clock_warn_on_their_own(new, desk):
    ticket = new()
    with after(200):
        assert tasks.send_sla_warnings() == 1
    Ticket.objects.update(
        resolution_clock_base_at=MONDAY + timedelta(days=1), resolution_due_at=MONDAY + timedelta(days=1, hours=4)
    )
    with after(24 * 60 + 100):
        assert tasks.send_sla_warnings() == 0
    with after(24 * 60 + 200):
        assert tasks.send_sla_warnings() == 1
        assert tasks.send_sla_warnings() == 0
    Ticket.objects.update(response_due_at=MONDAY + timedelta(days=2))
    with after(47 * 60):
        assert tasks.send_sla_warnings() == 1
    assert set(ticket.sla_alerts.values_list("clock", "stage")) == {
        ("resolution", "warning"),
        ("response", "warning"),
    }


def test_switching_working_hours_on_keeps_stored_deadlines(new, desk):
    old = new()
    settings = desk["settings"]
    settings.business_hours_enabled = True
    settings.holidays = [{"holiday_date": "2027-01-05", "name": "Closed"}]
    settings.save()
    old.refresh_from_db()
    assert old.resolution_due_at == MONDAY + timedelta(hours=4)
    with freeze_time(MONDAY + timedelta(hours=6)):  # Monday 15:00, then the Tuesday holiday
        ticket = create_ticket(
            CreateTicketInput(subject="S", description="D", category_id=desk["category"].id), actor=old.created_by
        )
    assert ticket.resolution_due_at == datetime(2027, 1, 6, 3, 0, tzinfo=UTC)  # Wednesday 10:00
    # Two of four hours are used from Monday evening until Wednesday morning.
    for moment in (datetime(2027, 1, 4, 12, 0, tzinfo=UTC), datetime(2027, 1, 6, 1, 0, tzinfo=UTC)):
        assert sla_summary(ticket, now=moment, at_risk_percent=51)["resolution"]["state"] == "ok"
        assert sla_summary(ticket, now=moment, at_risk_percent=50)["resolution"]["state"] == "at_risk"


def test_auto_close_leaves_a_ticket_reopened_during_the_run(new, desk, monkeypatch):
    first, second = new(), new()
    for ticket in (first, second):
        Ticket.objects.filter(pk=ticket.pk).update(status=desk["status_resolved"], resolved_at=MONDAY)
    real = tasks.queue_ticket_notifications

    def reopen_second(ticket, *args, **kwargs):
        Ticket.objects.filter(pk=second.pk).update(status=desk["status_open"], resolved_at=None, version=2)
        return real(ticket, *args, **kwargs)

    monkeypatch.setattr(tasks, "queue_ticket_notifications", reopen_second)
    with after(30 * 24 * 60):
        assert tasks.auto_close_resolved_tickets() == 1
    second.refresh_from_db()
    assert (second.status, second.closed_at) == (desk["status_open"], None)
    assert not second.activities.filter(event_type="status_changed").exists()


def test_presence_purge_keeps_recent_heartbeats(new, agent_user, admin_user):
    ticket = new()
    record_presence(ticket.key, is_replying=False, actor=agent_user)
    record_presence(ticket.key, is_replying=False, actor=admin_user)
    TicketPresence.objects.filter(user=agent_user).update(seen_at=timezone.now() - timedelta(days=2))
    assert tasks.purge_ticket_presence() == 1
    assert tasks.purge_ticket_presence() == 0
    assert TicketPresence.objects.get().user == admin_user
