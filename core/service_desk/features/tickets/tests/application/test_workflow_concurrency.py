"""Two writers at once: creation replay, checklist, approval, saved views, bulk, presence, and the periodic jobs."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from django.db import close_old_connections
from django.utils import timezone

from core.service_desk.features.tickets.application import (
    CreateTicketInput,
    TransitionTicketInput,
    create_ticket,
    transition_ticket,
)
from core.service_desk.features.tickets.application.approvals import DecideApprovalInput, decide_approval
from core.service_desk.features.tickets.application.outages import StartOutageInput, start_outage
from core.service_desk.features.tickets.application.request_templates import SetChecklistItemInput, set_checklist_item
from core.service_desk.features.tickets.application.tasks import (
    auto_close_resolved_tickets,
    flag_sla_breaches,
    send_sla_warnings,
)
from core.service_desk.features.tickets.application.workspace import (
    BulkOperation,
    bulk_change_tickets,
    create_saved_view,
    record_presence,
)
from core.service_desk.models import (
    NotificationOutbox,
    RequestTemplate,
    Ticket,
    TicketActivity,
    TicketChecklistItem,
    TicketPresence,
    TicketResourceOutage,
    TicketSavedView,
    TicketSlaAlert,
)
from tests.factories import UserFactory, create_computing_equipment

pytestmark = pytest.mark.django_db(transaction=True)


def race(*calls):
    """Run the calls at the same moment; each outcome is the return value or the error code."""
    barrier = threading.Barrier(len(calls))

    def run(call):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return call()
        except Exception as error:  # noqa: BLE001 - the outcome is asserted by the test
            return getattr(error, "code", repr(error))
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        return list(pool.map(run, calls))


@pytest.fixture
def new(service_desk_setup, agent_user):
    def run(actor=None, **extra):
        data = {"subject": "S", "description": "D", "category_id": service_desk_setup["category"].id, **extra}
        return create_ticket(CreateTicketInput(**data), actor=actor or agent_user)

    return run


@pytest.fixture
def template(db):
    template = RequestTemplate.objects.create(name="A", code="a", checklist=["Grant"])
    template.approvers.add(UserFactory(username="boss"))
    return template


def test_same_creation_key_files_one_ticket(new, template):
    outcomes = race(*[lambda: new(request_template_id=template.pk, idempotency_key="k").pk] * 2)
    assert outcomes == [Ticket.objects.get().pk] * 2
    assert TicketChecklistItem.objects.count() == 1
    assert TicketActivity.objects.filter(event_type="created").count() == 1


def test_same_creation_key_of_two_people_never_shares_a_ticket(new, agent_user, requester_user):
    outcomes = race(
        lambda: new(agent_user, idempotency_key="k").created_by_id,
        lambda: new(requester_user, idempotency_key="k").created_by_id,
    )
    assert outcomes.count("idempotency_key_conflict") == 1
    assert Ticket.objects.get().created_by_id in outcomes


def test_one_checklist_tick_and_one_approval_are_recorded(new, template, agent_user, admin_user, requester_user):
    ticket = new(requester_user, request_template_id=template.pk)
    item = TicketChecklistItem.objects.get()
    tick = SetChecklistItemInput(ticket.key, item.pk, True)
    assert race(*[lambda: set_checklist_item(tick, actor=agent_user).pk] * 2) == [item.pk] * 2
    approve = DecideApprovalInput(ticket.key, True)
    assert race(*[lambda: decide_approval(approve, actor=admin_user).pk] * 2) == [ticket.pk] * 2
    for event in ("checklist_updated", "approval_granted"):
        assert ticket.activities.filter(event_type=event).count() == 1


def test_one_saved_view_per_name(agent_user):
    outcomes = race(
        lambda: create_saved_view(name="Mine", query="", actor=agent_user).name,
        lambda: create_saved_view(name="mine", query="", actor=agent_user).name,
    )
    assert outcomes.count("conflict") == 1
    assert TicketSavedView.objects.get().name in outcomes


def test_one_presence_row_per_agent(new, agent_user):
    key = new().key
    assert race(*[lambda: record_presence(key, is_replying=True, actor=agent_user)] * 2) == [[], []]
    assert TicketPresence.objects.count() == 1


def test_atomic_bulk_changes_in_opposite_order_do_not_deadlock(new, agent_user, admin_user):
    ids = [new().pk for _ in range(6)]

    def assign(order, assignee):
        rows = [BulkOperation(pk, "assign", {"assignee_id": assignee.pk}) for pk in order]
        return lambda: len(bulk_change_tickets(rows, is_atomic=True, actor=agent_user))

    assert race(assign(ids, agent_user), assign(ids[::-1], admin_user)) == [6, 6]
    # The later request wins on every ticket, and no change was lost.
    assert Ticket.objects.values("assignee").distinct().count() == 1
    assert TicketActivity.objects.filter(event_type="assigned").count() == 12
    assert set(Ticket.objects.values_list("version", flat=True)) == {3}


@pytest.mark.parametrize(
    ("job", "event", "resolution_due"),
    [(send_sla_warnings, "sla_warning", 1), (flag_sla_breaches, "sla_breached", -1)],
)
def test_two_workers_announce_an_sla_event_once(job, event, resolution_due, new, agent_user):
    tickets = [new(assignee_id=agent_user.pk) for _ in range(5)]
    now = timezone.now()
    Ticket.objects.update(created_at=now - timedelta(hours=8), resolution_due_at=now + timedelta(hours=resolution_due))
    outcomes = race(job, job)
    assert sum(outcomes) == len(tickets), outcomes
    assert TicketActivity.objects.filter(event_type=event).count() == len(tickets)
    assert NotificationOutbox.objects.filter(payload__event_name=event).count() == 2 * len(tickets)
    if event == "sla_warning":
        assert TicketSlaAlert.objects.count() == len(tickets)


def test_two_workers_auto_close_once(new, service_desk_setup):
    new()
    Ticket.objects.update(
        status=service_desk_setup["status_resolved"], resolved_at=timezone.now() - timedelta(days=30)
    )
    assert sorted(race(auto_close_resolved_tickets, auto_close_resolved_tickets)) == [0, 1]
    assert TicketActivity.objects.filter(event_type="status_changed").count() == 1


def test_ticket_is_never_resolved_while_an_outage_starts(new, service_desk_setup, agent_user):
    settings = service_desk_setup["settings"]
    settings.repair_verification_required = True
    settings.save()
    unit = create_computing_equipment(sku="PC-1", name="PC 1")
    ticket = new(linked_resources=(("equipment", str(unit.pk)),))
    Ticket.objects.update(status=service_desk_setup["status_active"])
    resolve = TransitionTicketInput(
        ticket.key, service_desk_setup["status_resolved"].pk, ticket.version, resolution_summary="ok"
    )
    outcomes = race(
        lambda: transition_ticket(resolve, actor=agent_user) and "ok",
        lambda: start_outage(StartOutageInput(ticket.key, "equipment", str(unit.pk), "x"), actor=agent_user) and "ok",
    )
    assert outcomes.count("ok") == 1, outcomes
    ticket.refresh_from_db()
    assert (ticket.status == service_desk_setup["status_resolved"]) != TicketResourceOutage.objects.exists()
