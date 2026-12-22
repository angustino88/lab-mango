"""Presence, saved views, bulk changes, report and settings."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from core.service_desk.models import ServiceDeskSettings, Ticket, TicketPresence, TicketSavedView
from core.service_desk.tests.conftest import _grant_labs_role
from tests.factories import UserFactory, create_computing_equipment

API = "/api/service-desk"
TICKETS = f"{API}/tickets"
pytestmark = pytest.mark.django_db


def _ticket(client, setup, **extra):
    body = {"subject": "S", "description": "D", "category_id": setup["category"].id, **extra}
    res = client.post(TICKETS, body, format="json")
    assert res.status_code == 201, res.content
    return res.json()["data"]


@pytest.fixture
def second_agent_client(db):
    from rest_framework.test import APIClient

    user = UserFactory(username="agent2")
    _grant_labs_role(user, "coord", 410001)
    client = APIClient()
    client.force_authenticate(user=user)
    return client


class TestPresence:
    def test_agents_see_each_other_until_they_leave(self, service_desk_setup, agent_client, second_agent_client):
        url = f"{TICKETS}/{_ticket(agent_client, service_desk_setup)['key']}/presence"
        assert agent_client.put(url, {}, format="json").json()["data"] == {"viewers": []}
        seen = second_agent_client.put(url, {"is_replying": True}, format="json").json()["data"]["viewers"]
        assert [v["user"]["username"] for v in seen] == ["agent1"]
        seen = agent_client.put(url, {}, format="json").json()["data"]["viewers"]
        assert [(v["user"]["username"], v["is_replying"]) for v in seen] == [("agent2", True)]
        assert TicketPresence.objects.count() == 2
        TicketPresence.objects.update(seen_at=timezone.now() - timedelta(minutes=2))
        assert agent_client.put(url, {}, format="json").json()["data"] == {"viewers": []}

    def test_requesters_are_refused(self, service_desk_setup, requester_client):
        url = f"{TICKETS}/{_ticket(requester_client, service_desk_setup)['key']}/presence"
        assert requester_client.put(url, {}, format="json").status_code == 403


class TestSavedViews:
    def test_views_are_personal(self, agent_client, second_agent_client):
        res = agent_client.post(f"{API}/saved-views", {"name": "Mine", "query": "?scope=mine&page=2"}, format="json")
        assert res.status_code == 201, res.content
        view = res.json()["data"]
        assert view["query"] == "scope=mine&page=2"
        assert res["Location"].endswith(f"/saved-views/{view['id']}")
        clash = agent_client.post(f"{API}/saved-views", {"name": "mine", "query": ""}, format="json")
        assert (clash.status_code, clash.json()["error"]["code"]) == (409, "conflict")
        assert second_agent_client.get(f"{API}/saved-views").json()["data"] == []
        assert second_agent_client.get(f"{API}/saved-views/{view['id']}").status_code == 404
        assert second_agent_client.delete(f"{API}/saved-views/{view['id']}").status_code == 404
        assert agent_client.delete(f"{API}/saved-views/{view['id']}").status_code == 204
        assert not TicketSavedView.objects.exists()

    @pytest.mark.parametrize("query", ["a=<script>", "a=b c", "a#b"])
    def test_bad_query_is_422(self, query, agent_client):
        res = agent_client.post(f"{API}/saved-views", {"name": "x", "query": query}, format="json")
        assert res.status_code == 422

    def test_unknown_query_key_is_400(self, agent_client):
        body = {"name": "x", "query": ""}
        assert agent_client.post(f"{API}/saved-views?nope=1", body, format="json").status_code == 400
        assert not TicketSavedView.objects.exists()

    def test_requester_is_refused(self, requester_client):
        assert requester_client.get(f"{API}/saved-views").status_code == 403


class TestBulk:
    @pytest.fixture
    def tickets(self, service_desk_setup, agent_client):
        return [_ticket(agent_client, service_desk_setup) for _ in range(3)]

    def _post(self, client, operations, **extra):
        return client.post(f"{TICKETS}/bulk", {"operations": operations, **extra}, format="json")

    def test_assign_update_and_transition(self, tickets, service_desk_setup, agent_client, agent_user):
        res = self._post(
            agent_client,
            [
                {"action": "assign", "id": tickets[0]["id"], "data": {"assignee_id": agent_user.pk}},
                {
                    "action": "update",
                    "id": tickets[1]["id"],
                    "data": {"priority_id": service_desk_setup["priority_high"].id},
                },
                {
                    "action": "transition",
                    "id": tickets[2]["id"],
                    "data": {"to_status_id": service_desk_setup["status_active"].id},
                },
            ],
        )
        assert res.status_code == 200, res.content
        assert res.json()["data"]["applied_count"] == 3
        first, second, third = Ticket.objects.order_by("id")
        assert first.assignee == agent_user
        assert second.priority == service_desk_setup["priority_high"]
        assert third.status == service_desk_setup["status_active"]

    @pytest.mark.parametrize("mode", ["atomic", "partial"])
    def test_one_failure(self, mode, tickets, service_desk_setup, agent_client, agent_user):
        operations = [
            {"action": "assign", "id": tickets[0]["id"], "data": {"assignee_id": agent_user.pk}},
            {
                "action": "transition",
                "id": tickets[1]["id"],
                "data": {"to_status_id": service_desk_setup["status_closed"].id},
            },
        ]
        res = self._post(agent_client, operations, mode=mode)
        first = Ticket.objects.get(pk=tickets[0]["id"])
        if mode == "atomic":
            assert res.status_code == 409, res.content
            assert res.json()["error"]["details"][0]["field"] == "operations[1]"
            assert first.assignee is None
        else:
            data = res.json()["data"]
            assert (data["applied_count"], data["failed_count"]) == (1, 1)
            assert data["results"][1]["error"]["code"] == "invalid_state_transition"
            assert first.assignee == agent_user

    def test_input_rules(self, tickets, agent_client, requester_client, agent_user):
        one = {"action": "assign", "id": tickets[0]["id"], "data": {"assignee_id": agent_user.pk}}
        assert self._post(requester_client, [one]).status_code == 403
        repeated = self._post(agent_client, [one, one])
        assert repeated.status_code == 422
        assert "duplicate_operation" in {d["code"] for d in repeated.json()["error"]["details"]}
        for bad in ([], [one] * 101, [{**one, "data": {}}], [{**one, "data": {"priority_id": 1}}], [{**one, "x": 1}]):
            assert self._post(agent_client, bad).status_code == 422, bad
        missing = self._post(agent_client, [{**one, "id": 999999}])
        assert missing.status_code == 404


class TestReport:
    def test_numbers(self, service_desk_setup, agent_client, requester_client):
        equipment = create_computing_equipment(sku="PC-9", name="PC 9")
        links = [{"resource_type": "equipment", "resource_id": str(equipment.pk)}]
        for _ in range(4):
            _ticket(agent_client, service_desk_setup, linked_resources=links)
        now = timezone.now()
        rows = list(Ticket.objects.order_by("id"))
        done = service_desk_setup["status_resolved"]
        for row, due, reopened in ((rows[0], 1, 0), (rows[1], -1, 1)):
            Ticket.objects.filter(pk=row.pk).update(
                status=done, resolved_at=now, resolution_due_at=now + timedelta(hours=due), reopen_count=reopened
            )
        Ticket.objects.filter(pk=rows[2].pk).update(created_at=now - timedelta(days=10))

        assert requester_client.get(f"{API}/reports").status_code == 403
        assert agent_client.get(f"{API}/reports?nope=1").status_code == 400
        data = agent_client.get(f"{API}/reports?days=30").json()["data"]
        assert data["resolution_sla"] == {"total": 2, "met": 1, "breached": 1, "compliance_percent": 50.0}
        assert data["response_sla"]["compliance_percent"] is None
        assert (data["reopened_count"], data["reopen_rate_percent"]) == (1, 50.0)
        assert data["backlog_count"] == 2
        assert [b["count"] for b in data["backlog_age"]] == [1, 0, 1, 0]
        assert sum(w["created"] for w in data["weeks"]) == 4
        assert sum(w["resolved"] for w in data["weeks"]) == 2
        top = data["problem_resources"][0]
        assert (top["resource"]["name"], top["ticket_count"], top["outage_count"]) == ("PC 9", 4, 0)

    def test_query_budget(self, service_desk_setup, agent_client, django_assert_max_num_queries):
        for index in range(3):
            unit = create_computing_equipment(sku=f"PC-{index}", name=f"PC {index}")
            links = [{"resource_type": "equipment", "resource_id": str(unit.pk)}]
            _ticket(agent_client, service_desk_setup, linked_resources=links)
        agent_client.get(f"{API}/reports")
        with django_assert_max_num_queries(12):
            agent_client.get(f"{API}/reports")


class TestSettings:
    URL = f"{API}/admin/settings"

    def test_working_hours_round_trip(self, service_desk_setup, admin_client):
        body = {
            "is_business_hours_enabled": True,
            "business_timezone": "Europe/Berlin",
            "business_hours": [{"weekday": 0, "open_time": "07:30", "close_time": "16:00"}],
            "holidays": [{"holiday_date": "2027-01-01", "name": "New Year"}],
            "is_repair_verification_required": True,
        }
        res = admin_client.patch(self.URL, body, format="json")
        assert res.status_code == 200, res.content
        data = res.json()["data"]
        assert {key: data[key] for key in body} == body

    @pytest.mark.parametrize(
        ("body", "field"),
        [
            ({"business_timezone": "Mars/Base"}, "business_timezone"),
            ({"business_hours": []}, "business_hours"),
            ({"holidays": [{"holiday_date": "2027-02-30"}]}, "holidays.0.holiday_date"),
            ({"sla_at_risk_percent": 80, "sla_escalation_percent": 50}, "sla_escalation_percent"),
        ],
    )
    def test_invalid_values_name_the_field(self, body, field, service_desk_setup, admin_client):
        res = admin_client.patch(self.URL, body, format="json")
        assert res.status_code == 422, res.content
        assert res.json()["error"]["details"][0]["field"] == field

    def test_django_admin_saves_and_validates(self, service_desk_setup, admin_user, client):
        admin_user.is_superuser = True
        admin_user.save()
        client.force_login(admin_user)
        pk = ServiceDeskSettings.get_solo().pk
        url = reverse("admin:service_desk_servicedesksettings_change", args=[pk])
        body = {
            "sla_enabled": "on",
            "sla_at_risk_percent": 70,
            "sla_escalation_percent": 95,
            "business_hours_enabled": "on",
            "business_timezone": "Asia/Ho_Chi_Minh",
            "business_hours": '[{"weekday": 0, "open_time": "08:00", "close_time": "17:00"}]',
            "holidays": "[]",
        }
        assert client.post(url, body).status_code == 302
        assert ServiceDeskSettings.get_solo().sla_at_risk_percent == 70
        bad = client.post(url, {**body, "business_timezone": "Mars/Base"})
        assert bad.status_code == 200
        assert "not a known time zone" in bad.content.decode()

        add = reverse("admin:service_desk_requesttemplate_add")
        body = {
            "name": "T",
            "code": "t",
            "ticket_type": "service_request",
            "fields": '[{"key": "a", "label": "A", "type": "text"}]',
            "checklist": '["One"]',
            "is_active": "on",
            "sort_order": 0,
        }
        assert client.post(add, body).status_code == 302
        assert client.post(add, {**body, "code": "u", "fields": '[{"key": "a"}]'}).status_code == 200


def test_ticket_detail_query_count_does_not_grow(service_desk_setup, agent_client, django_assert_num_queries):
    from core.service_desk.models import TicketChecklistItem

    ticket = _ticket(agent_client, service_desk_setup)
    url = f"{TICKETS}/{ticket['key']}"
    TicketChecklistItem.objects.create(ticket_id=ticket["id"], position=1, text="one")
    agent_client.get(url)
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    with CaptureQueriesContext(connection) as before:
        agent_client.get(url)
    TicketChecklistItem.objects.bulk_create(
        TicketChecklistItem(ticket_id=ticket["id"], position=n, text="x") for n in range(2, 6)
    )
    with django_assert_num_queries(len(before)):
        agent_client.get(url)
