"""Request templates, answers, checklist and approval."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from django.db import close_old_connections
from django.utils import timezone
from freezegun import freeze_time

from core.service_desk.exceptions import ApprovalAlreadyDecidedError
from core.service_desk.features.tickets.application.approvals import DecideApprovalInput, decide_approval
from core.service_desk.features.tickets.defaults import DEFAULT_REQUEST_TEMPLATES, provision_service_desk_defaults
from core.service_desk.features.tickets.public import clean_checklist, clean_template_fields
from core.service_desk.models import (
    NotificationOutbox,
    RequestTemplate,
    Ticket,
    TicketActivity,
    TicketStatus,
    TicketStatusTransition,
)
from tests.factories import UserFactory

API = "/api/service-desk"
TICKETS = f"{API}/tickets"
pytestmark = pytest.mark.django_db


@pytest.fixture
def approver(db):
    return UserFactory(username="boss", email="boss@example.com")


@pytest.fixture
def approver_client(approver):
    from rest_framework.test import APIClient

    client = APIClient()
    client.force_authenticate(user=approver)
    return client


@pytest.fixture
def template(service_desk_setup):
    priority = service_desk_setup["priority_high"]
    priority.resolution_target_minutes = 240
    priority.save()
    return RequestTemplate.objects.create(
        name="Access",
        code="access",
        priority=priority,
        fields=clean_template_fields(
            [
                {"key": "why", "label": "Why?", "type": "textarea", "is_required": True},
                {"key": "site", "label": "Site", "type": "select", "options": ["A", "B"]},
                {"key": "from_date", "label": "From", "type": "date"},
                {"key": "seats", "label": "Seats", "type": "number"},
                {"key": "agreed", "label": "Agreed", "type": "checkbox", "is_required": True},
            ]
        ),
        checklist=["Grant", "Tell"],
    )


def _file(client, setup, template, answers=None, **extra):
    body = {
        "subject": "Need access",
        "description": "d",
        "category_id": setup["category"].id,
        "request_template_id": template.id,
        "form_answers": {"why": "work", "agreed": True} if answers is None else answers,
        **extra,
    }
    return client.post(TICKETS, body, format="json")


def _move(client, ticket, status, **extra):
    body = {"to_status_id": status.id, "version": ticket["version"], **extra}
    return client.post(f"{TICKETS}/{ticket['key']}/actions/transition", body, format="json")


class TestTemplates:
    def test_list_shows_questions(self, template, requester_client, django_assert_num_queries):
        RequestTemplate.objects.create(name="Old", code="old", is_active=False)
        RequestTemplate.objects.create(name="B", code="b")
        RequestTemplate.objects.create(name="C", code="c")
        requester_client.get(f"{API}/request-templates")
        with django_assert_num_queries(2):
            res = requester_client.get(f"{API}/request-templates")
        rows = res.json()["data"]
        assert [row["code"] for row in rows] == ["access", "b", "c"]
        assert rows[0]["questions"][1]["options"] == ["A", "B"]
        assert rows[0]["is_approval_required"] is False
        assert requester_client.get(f"{API}/request-templates?x=1").status_code == 400

    def test_ticket_takes_template_values_and_a_snapshot(
        self, template, service_desk_setup, requester_client, agent_client
    ):
        answers = {"why": "work", "site": "A", "from_date": "2027-01-04", "seats": 2, "agreed": True}
        res = _file(requester_client, service_desk_setup, template, answers)
        assert res.status_code == 201, res.content
        data = res.json()["data"]
        assert data["ticket_type"]["value"] == "service_request"
        assert data["priority"]["name"] == "High"
        assert data["request_template"]["name"] == "Access"
        assert [a["value"] for a in data["form_answers"]] == ["work", "A", "2027-01-04", "2", "Yes"]
        assert data["checklist_items"] == []
        full = agent_client.get(f"{TICKETS}/{data['key']}").json()["data"]
        assert [i["text"] for i in full["checklist_items"]] == ["Grant", "Tell"]
        assert data["approval"] is None

    @pytest.mark.parametrize(
        ("answers", "field", "code"),
        [
            ({"agreed": True}, "form_answers.why", "required"),
            ({"why": "x", "agreed": False}, "form_answers.agreed", "required"),
            ({"why": "x", "agreed": True, "site": "C"}, "form_answers.site", "invalid_choice"),
            ({"why": "x", "agreed": True, "seats": "2"}, "form_answers.seats", "invalid_type"),
            ({"why": "x", "agreed": True, "from_date": "soon"}, "form_answers.from_date", "invalid"),
            ({"why": "x", "agreed": True, "zzz": 1}, "form_answers.zzz", "unknown_field"),
            ({"why": {"a": 1}, "agreed": True}, "form_answers.why", "invalid_type"),
        ],
    )
    def test_answers_are_validated_per_question(
        self, answers, field, code, template, service_desk_setup, requester_client
    ):
        res = _file(requester_client, service_desk_setup, template, answers)
        assert res.status_code == 422, res.content
        assert (field, code) in {(d["field"], d["code"]) for d in res.json()["error"]["details"]}
        assert not Ticket.objects.exists()

    def test_inactive_template_and_orphan_answers_are_422(self, template, service_desk_setup, requester_client):
        template.is_active = False
        template.save()
        assert _file(requester_client, service_desk_setup, template).status_code == 422
        body = {"subject": "s", "description": "d", "form_answers": {"why": "x"}}
        assert requester_client.post(TICKETS, body, format="json").status_code == 422

    def test_checklist_is_agent_only_and_idempotent(
        self, template, service_desk_setup, requester_client, agent_client
    ):
        ticket = _file(requester_client, service_desk_setup, template).json()["data"]
        url = f"{TICKETS}/{ticket['key']}/checklist-items/{Ticket.objects.get().checklist_items.first().pk}"
        assert requester_client.patch(url, {"is_done": True}, format="json").status_code == 403
        for _ in range(2):
            res = agent_client.patch(url, {"is_done": True}, format="json")
            assert res.status_code == 200, res.content
            assert res.json()["data"]["done_by"]["username"] == "agent1"
        assert Ticket.objects.get().activities.filter(event_type="checklist_updated").count() == 1
        assert agent_client.patch(url, {}, format="json").status_code == 422
        assert agent_client.patch(f"{url}9", {"is_done": True}, format="json").status_code == 404

    @pytest.mark.parametrize(
        "rows",
        [
            "x",
            [{"key": "A b", "label": "x", "type": "text"}],
            [{"key": "a", "label": "", "type": "text"}],
            [{"key": "a", "label": "x", "type": "file"}],
            [{"key": "a", "label": "x", "type": "select"}],
            [{"key": "a", "label": "x", "type": "text", "options": ["b"]}],
            [{"key": "a", "label": "x", "type": "text"}] * 2,
        ],
    )
    def test_bad_configuration_is_refused(self, rows):
        with pytest.raises(ValueError):
            clean_template_fields(rows)

    def test_default_templates_are_valid_and_created_once(self):
        provision_service_desk_defaults(using="default")
        RequestTemplate.objects.filter(code="software").delete()
        provision_service_desk_defaults(using="default")
        assert RequestTemplate.objects.count() == len(DEFAULT_REQUEST_TEMPLATES) - 1
        for row in DEFAULT_REQUEST_TEMPLATES:
            assert clean_template_fields(row["fields"]) == row["fields"]
            assert clean_checklist(row["checklist"]) == row["checklist"]


class TestApproval:
    @pytest.fixture
    def pending(self, template, approver, service_desk_setup, requester_client):
        template.approvers.add(approver)
        return _file(requester_client, service_desk_setup, template).json()["data"]

    def test_approver_sees_and_approves_and_clock_starts(self, pending, approver_client, requester_client):
        key = pending["key"]
        assert pending["approval"]["status"]["value"] == "pending"
        assert pending["approval"]["can_decide"] is False
        assert pending["sla"]["is_paused"] is True
        assert NotificationOutbox.objects.filter(
            recipient__username="boss", payload__event_name="approval_requested"
        ).exists()
        assert key in [t["key"] for t in approver_client.get(TICKETS).json()["data"]]
        due = Ticket.objects.get().resolution_due_at
        assert requester_client.post(f"{TICKETS}/{key}/actions/approve", {}, format="json").status_code == 403
        with freeze_time(timezone.now() + timedelta(hours=5)):
            res = approver_client.post(f"{TICKETS}/{key}/actions/approve", {"comment": "ok"}, format="json")
        assert res.status_code == 200, res.content
        data = res.json()["data"]
        assert data["approval"]["status"]["value"] == "approved"
        assert data["approval"]["decided_by"]["username"] == "boss"
        assert data["sla"]["is_paused"] is False
        moved = Ticket.objects.get().resolution_due_at - due
        assert timedelta(hours=4, minutes=59) < moved < timedelta(hours=5, minutes=1)
        assert approver_client.post(f"{TICKETS}/{key}/actions/approve", {}, format="json").status_code == 200
        late = approver_client.post(f"{TICKETS}/{key}/actions/reject", {"comment": "no"}, format="json")
        assert (late.status_code, late.json()["error"]["code"]) == (409, "invalid_state_transition")

    def test_work_cannot_start_before_approval(self, pending, service_desk_setup, agent_client, approver_client):
        detail = agent_client.get(f"{TICKETS}/{pending['key']}").json()["data"]
        assert "In Progress" not in [t["status"]["name"] for t in detail["available_transitions"]]
        res = _move(agent_client, pending, service_desk_setup["status_active"])
        assert (res.status_code, res.json()["error"]["code"]) == (409, "approval_required")
        # Agents are not approvers.
        url = f"{TICKETS}/{pending['key']}/actions/approve"
        assert agent_client.post(url, {}, format="json").status_code == 403
        version = approver_client.post(url, {}, format="json").json()["data"]["version"]
        res = _move(agent_client, {**pending, "version": version}, service_desk_setup["status_active"])
        assert res.status_code == 200, res.content

    def test_rejected_request_can_only_be_declined(self, pending, service_desk_setup, agent_client, approver_client):
        TicketStatusTransition.objects.create(
            from_status=service_desk_setup["status_open"],
            to_status=service_desk_setup["status_resolved"],
            allowed_roles=["agent"],
        )
        url = f"{TICKETS}/{pending['key']}/actions/reject"
        assert approver_client.post(url, {}, format="json").status_code == 422
        version = approver_client.post(url, {"comment": "no budget"}, format="json").json()["data"]["version"]
        ticket = {**pending, "version": version}
        done = service_desk_setup["status_resolved"]
        assert _move(agent_client, ticket, done, resolution_code="fixed").status_code == 409
        res = _move(agent_client, ticket, done, resolution_code="declined", resolution_summary="Rejected")
        assert res.status_code == 200, res.content

    def test_requester_reply_does_not_start_unapproved_work(
        self, pending, service_desk_setup, agent_client, requester_client
    ):
        waiting = TicketStatus.objects.create(name="Waiting", system_state="waiting", pauses_sla=True, sort_order=8)
        TicketStatusTransition.objects.create(
            from_status=service_desk_setup["status_open"], to_status=waiting, allowed_roles=["agent"]
        )
        assert _move(agent_client, pending, waiting).status_code == 200
        url = f"{TICKETS}/{pending['key']}/comments"
        assert requester_client.post(url, {"body": "hello"}, format="json").status_code == 201
        assert Ticket.objects.get().status == waiting

    def test_nobody_approves_their_own_request(self, template, service_desk_setup, admin_client, admin_user):
        template.approvers.add(admin_user)
        ticket = _file(admin_client, service_desk_setup, template).json()["data"]
        assert ticket["approval"]["approvers"] == []
        url = f"{TICKETS}/{ticket['key']}/actions/approve"
        assert admin_client.post(url, {}, format="json").status_code == 403

    def test_outsider_gets_404_and_plain_ticket_has_no_approval(self, pending, service_desk_setup, agent_client):
        from rest_framework.test import APIClient

        outsider = APIClient()
        outsider.force_authenticate(user=UserFactory(username="outsider"))
        url = f"{TICKETS}/{pending['key']}/actions/approve"
        assert outsider.post(url, {}, format="json").status_code == 404
        body = {"subject": "s", "description": "d", "category_id": service_desk_setup["category"].id}
        plain = agent_client.post(TICKETS, body, format="json").json()["data"]
        assert agent_client.post(f"{TICKETS}/{plain['key']}/actions/approve", {}, format="json").status_code == 404


@pytest.mark.django_db(transaction=True)
def test_concurrent_opposite_decisions_keep_the_first(template, approver, service_desk_setup, requester_client):
    template.approvers.add(approver)
    key = _file(requester_client, service_desk_setup, template).json()["data"]["key"]
    barrier = threading.Barrier(2)

    def run(is_approved):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            decide_approval(DecideApprovalInput(key, is_approved, "why"), actor=approver)
            return "ok"
        except ApprovalAlreadyDecidedError:
            return "decided"
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(run, [True, False])) == ["decided", "ok"]
    decisions = TicketActivity.objects.filter(event_type__in=["approval_granted", "approval_rejected"])
    assert decisions.count() == 1
