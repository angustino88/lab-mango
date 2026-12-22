"""Rules of the repair, request, approval, workspace and report features that need more than the happy path."""

from datetime import timedelta

import pytest
from django.utils import timezone

from core.labs.features.downtime.public import DowntimeActionInput, end_downtime
from core.labs.models import ResourceDowntime, ResourceServiceRecord
from core.service_desk.features.tickets.public import clean_template_fields
from core.service_desk.models import (
    NotificationOutbox,
    RequestTemplate,
    ServiceDeskTeam,
    Ticket,
    TicketActivity,
    TicketApproval,
    TicketChecklistItem,
    TicketResourceOutage,
    TicketSavedView,
)
from tests.factories import UserFactory, create_computing_equipment

API = "/api/service-desk"
TICKETS = f"{API}/tickets"
pytestmark = pytest.mark.django_db


def _file(client, setup, **extra):
    body = {"subject": "S", "description": "D", "category_id": setup["category"].id, **extra}
    res = client.post(TICKETS, body, format="json")
    assert res.status_code == 201, res.content
    return res.json()["data"]


def _code(res):
    return res.status_code, res.json()["error"]["code"]


@pytest.fixture
def equipment(db):
    return create_computing_equipment(sku="PC-1", name="PC 1")


@pytest.fixture
def ticket(service_desk_setup, agent_client, equipment):
    links = [{"resource_type": "equipment", "resource_id": str(equipment.pk)}]
    return _file(agent_client, service_desk_setup, linked_resources=links)


@pytest.fixture
def start(agent_client, ticket, equipment):
    def run():
        body = {"resource_type": "equipment", "resource_id": str(equipment.pk), "reason": "Sparks"}
        return agent_client.post(f"{TICKETS}/{ticket['key']}/actions/start-outage", body, format="json")

    return run


@pytest.fixture
def act(agent_client, ticket):
    def run(verb, **body):
        outage = TicketResourceOutage.objects.latest("id")
        return agent_client.post(f"{TICKETS}/{ticket['key']}/outages/{outage.pk}/actions/{verb}", body, format="json")

    return run


class TestRepair:
    def test_finished_ticket_cannot_start_an_outage(self, ticket, start, service_desk_setup):
        Ticket.objects.update(status=service_desk_setup["status_resolved"], resolved_at=timezone.now())
        assert _code(start()) == (409, "invalid_state_transition")
        assert not ResourceDowntime.objects.exists()

    def test_repeats_are_no_ops_and_returned_is_terminal(self, start, act):
        start()
        for _ in range(2):
            assert act("record-repair", notes="Fixed").status_code == 200
        assert TicketActivity.objects.filter(event_type="outage_repaired").count() == 1
        assert act("verify", is_passed=True).status_code == 200
        assert _code(act("cancel", reason="oops")) == (409, "invalid_state_transition")
        assert _code(act("record-repair", notes="again")) == (409, "invalid_state_transition")
        assert start().status_code == 200  # a returned resource can fail again
        assert TicketResourceOutage.objects.filter(ended_at__isnull=True).count() == 1

    def test_passed_check_works_when_labs_already_ended_the_window(self, start, act, agent_user, equipment):
        start()
        act("record-repair", notes="Fixed")
        end_downtime(DowntimeActionInput(ResourceDowntime.objects.get().pk), actor=agent_user)
        assert act("verify", is_passed=True).status_code == 200
        assert TicketResourceOutage.objects.get().status == "returned"
        assert ResourceDowntime.objects.condition_of(equipment) == "operational"

    def test_schedule_is_kept_and_a_past_due_date_is_refused(self, start, act, equipment):
        due = timezone.now() + timedelta(days=30)
        ResourceServiceRecord.for_new_resource(
            equipment,
            kind="calibration",
            performed_at=timezone.now() - timedelta(days=10),
            next_due_at=due,
            result="pass",
        ).save()
        start()
        act("record-repair", notes="Fixed")
        past = (timezone.now() - timedelta(days=1)).isoformat()
        refused = act("verify", is_passed=True, service_kind="calibration", next_due_at=past)
        assert refused.status_code == 422, refused.content
        assert ResourceServiceRecord.objects.count() == 1
        assert TicketResourceOutage.objects.get().status == "repaired"
        assert act("verify", is_passed=True, service_kind="calibration").status_code == 200
        assert ResourceServiceRecord.objects.latest("performed_at").next_due_at == due


class TestRequests:
    @pytest.fixture
    def template(self, service_desk_setup):
        return RequestTemplate.objects.create(
            name="Access",
            code="access",
            team=ServiceDeskTeam.objects.create(name="Access team", code="access"),
            priority=service_desk_setup["priority_high"],
            fields=clean_template_fields([{"key": "why", "label": "Why?", "type": "text"}]),
            checklist=["Grant"],
        )

    def test_routing_defaults_give_way_and_inactive_ones_are_skipped(self, template, service_desk_setup, agent_client):
        plain = _file(agent_client, service_desk_setup, request_template_id=template.id)
        assert (plain["team"]["name"], plain["priority"]["name"]) == ("Access team", "High")
        low = service_desk_setup["priority_low"]
        own = _file(agent_client, service_desk_setup, request_template_id=template.id, priority_id=low.id)
        assert own["priority"]["name"] == "Low"
        ServiceDeskTeam.objects.update(is_active=False)
        type(low).objects.filter(name="High").update(is_active=False)
        fallback = _file(agent_client, service_desk_setup, request_template_id=template.id)
        assert (fallback["team"], fallback["priority"]["name"]) == (None, "Medium")

    def test_later_template_edits_never_change_the_ticket(
        self, template, service_desk_setup, requester_client, agent_client
    ):
        filed = _file(requester_client, service_desk_setup, request_template_id=template.id, form_answers={"why": "x"})
        template.fields = clean_template_fields([{"key": "other", "label": "Other", "type": "text"}])
        template.checklist = ["Changed", "More"]
        template.save()
        now = agent_client.get(f"{TICKETS}/{filed['key']}").json()["data"]
        assert now["form_answers"] == filed["form_answers"] == [{"key": "why", "label": "Why?", "value": "x"}]
        assert [item["text"] for item in now["checklist_items"]] == ["Grant"]

    def test_replayed_creation_repeats_nothing(self, template, service_desk_setup, requester_client):
        template.approvers.add(UserFactory(username="boss", email="boss@example.com"))
        extra = {"request_template_id": template.id, "idempotency_key": "key-1"}
        first = _file(requester_client, service_desk_setup, **extra)
        messages = NotificationOutbox.objects.count()
        assert messages
        assert _file(requester_client, service_desk_setup, **extra)["key"] == first["key"]
        counts = [m.objects.count() for m in (Ticket, TicketApproval, TicketChecklistItem, NotificationOutbox)]
        assert counts == [1, 1, 1, messages]

    def test_administrators_decide_when_no_approver_is_left(
        self, template, service_desk_setup, requester_client, requester_user, admin_client, admin_user
    ):
        template.approvers.add(requester_user, UserFactory(username="gone", is_active=False))
        filed = _file(requester_client, service_desk_setup, request_template_id=template.id)
        assert filed["approval"]["approvers"] == []
        asked = NotificationOutbox.objects.filter(payload__event_name="approval_requested")
        assert set(asked.values_list("recipient__username", flat=True)) == {admin_user.username}
        url = f"{TICKETS}/{filed['key']}/actions/approve"
        assert requester_client.post(url, {}, format="json").status_code == 403
        assert admin_client.post(url, {}, format="json").status_code == 200

    def test_finished_request_cannot_be_decided(self, template, service_desk_setup, requester_client, admin_client):
        template.approvers.add(UserFactory(username="boss"))
        filed = _file(requester_client, service_desk_setup, request_template_id=template.id)
        Ticket.objects.update(status=service_desk_setup["status_closed"], closed_at=timezone.now())
        res = admin_client.post(f"{TICKETS}/{filed['key']}/actions/approve", {}, format="json")
        assert _code(res) == (409, "invalid_state_transition")
        assert TicketApproval.objects.get().status == "pending"


def test_requester_edit_never_changes_the_priority(service_desk_setup, requester_client):
    filed = _file(requester_client, service_desk_setup)
    body = {"version": filed["version"], "impact": "1", "urgency": "1"}
    res = requester_client.patch(f"{TICKETS}/{filed['key']}", body, format="json")
    assert res.status_code == 200, res.content
    assert (res.json()["data"]["impact"]["value"], res.json()["data"]["priority"]["name"]) == ("1", "Medium")
    assert "is_priority_derived" not in TicketActivity.objects.filter(event_type="updated").get().payload


class TestWorkspace:
    def test_saved_view_limit_is_per_agent(self, agent_client, agent_user, admin_client):
        TicketSavedView.objects.bulk_create(
            TicketSavedView(user=agent_user, name=f"v{n}", query="") for n in range(49)
        )
        body = {"name": "last", "query": ""}
        assert agent_client.post(f"{API}/saved-views", body, format="json").status_code == 201
        assert agent_client.post(f"{API}/saved-views", {**body, "name": "extra"}, format="json").status_code == 422
        assert admin_client.post(f"{API}/saved-views", body, format="json").status_code == 201

    def test_bulk_rollback_leaves_no_history_or_messages(self, service_desk_setup, agent_client, admin_user):
        ids = [_file(agent_client, service_desk_setup)["id"] for _ in range(2)]
        before = (TicketActivity.objects.count(), NotificationOutbox.objects.count())
        rows = [
            {"action": "assign", "id": ids[0], "data": {"assignee_id": admin_user.pk}},
            {"action": "assign", "id": 999999, "data": {"assignee_id": admin_user.pk}},
        ]
        assert agent_client.post(f"{TICKETS}/bulk", {"operations": rows}, format="json").status_code == 404
        assert (TicketActivity.objects.count(), NotificationOutbox.objects.count()) == before
        res = agent_client.post(f"{TICKETS}/bulk", {"operations": rows, "mode": "partial"}, format="json")
        assert res.json()["data"]["results"][1]["error"]["code"] == "not_found"
        assert TicketActivity.objects.count() == before[0] + 1
        assert NotificationOutbox.objects.count() > before[1]

    def test_bulk_keeps_the_approval_rule_and_takes_100_tickets(self, service_desk_setup, agent_client):
        template = RequestTemplate.objects.create(name="A", code="a")
        template.approvers.add(UserFactory(username="boss"))
        ticket_id = _file(agent_client, service_desk_setup, request_template_id=template.id)["id"]
        data = {"to_status_id": service_desk_setup["status_active"].id}
        rows = [{"action": "transition", "id": n, "data": data} for n in [ticket_id, *range(900001, 900100)]]
        res = agent_client.post(f"{TICKETS}/bulk", {"operations": rows, "mode": "partial"}, format="json")
        assert res.status_code == 200, res.content
        assert res.json()["data"]["failed_count"] == 100
        assert res.json()["data"]["results"][0]["error"]["code"] == "approval_required"
        assert Ticket.objects.get().status == service_desk_setup["status_open"]


class TestReport:
    @pytest.mark.parametrize(("days", "status"), [(6, 400), (7, 200), (365, 200), (366, 400)])
    def test_window_bounds(self, days, status, agent_client):
        assert agent_client.get(f"{API}/reports?days={days}").status_code == status

    def test_team_filter_non_sla_types_and_cancelled_outages(
        self, service_desk_setup, agent_client, ticket, start, act
    ):
        start()
        act("cancel", reason="Wrong unit")
        team = ServiceDeskTeam.objects.create(name="T", code="t")
        now = timezone.now()
        done = {"status": service_desk_setup["status_resolved"], "resolved_at": now}
        for kind in ("incident", "feedback"):
            row = _file(agent_client, service_desk_setup, team_id=team.pk, ticket_type=kind)
            Ticket.objects.filter(pk=row["id"]).update(**done, resolution_due_at=now + timedelta(hours=1))
        everyone = agent_client.get(f"{API}/reports").json()["data"]
        assert everyone["resolution_sla"]["total"] == 1  # feedback has no SLA
        assert everyone["resolved_count"] == 2
        assert [(r["ticket_count"], r["outage_count"]) for r in everyone["problem_resources"]] == [(1, 0)]
        mine = agent_client.get(f"{API}/reports?team_id={team.pk}").json()["data"]
        assert (mine["backlog_count"], mine["resolved_count"], mine["problem_resources"]) == (0, 2, [])
        assert everyone["backlog_count"] == 1
