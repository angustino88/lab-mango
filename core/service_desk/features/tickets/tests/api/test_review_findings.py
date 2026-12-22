"""Regressions found by the reviews: approved text, visibility, drift from the labs screens, clocks and priority."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from freezegun import freeze_time

from core.labs.features.downtime.public import DowntimeActionInput, end_downtime
from core.labs.models import ResourceDowntime
from core.service_desk.contracts import TicketType
from core.service_desk.features.tickets.application import tasks
from core.service_desk.features.tickets.application.sla import sla_summary
from core.service_desk.features.tickets.public import clean_template_fields
from core.service_desk.models import (
    RequestTemplate,
    Ticket,
    TicketActivity,
    TicketResourceOutage,
    TicketStatusTransition,
)
from tests.factories import UserFactory, create_computing_equipment

TICKETS = "/api/service-desk/tickets"
MONDAY = datetime(2027, 1, 4, 2, 0, tzinfo=UTC)
pytestmark = pytest.mark.django_db


@pytest.fixture
def approver(db):
    return UserFactory(username="boss")


@pytest.fixture
def approver_client(approver):
    from rest_framework.test import APIClient

    client = APIClient()
    client.force_authenticate(user=approver)
    return client


@pytest.fixture
def pending(service_desk_setup, requester_client, approver):
    template = RequestTemplate.objects.create(
        name="Access",
        code="access",
        fields=clean_template_fields([{"key": "why", "label": "Why", "type": "text"}]),
        checklist=["Grant root"],
    )
    template.approvers.add(approver)
    return _file(requester_client, service_desk_setup, request_template_id=template.pk)


def _file(client, setup, **extra):
    body = {"subject": "s", "description": "d", "category_id": setup["category"].id, **extra}
    response = client.post(TICKETS, body, format="json")
    assert response.status_code == 201, response.content
    return response.json()["data"]


def _patch(client, key, **fields):
    body = {"version": Ticket.objects.get(key=key).version, **fields}
    return client.patch(f"{TICKETS}/{key}", body, format="json")


def _outage(client, key, equipment):
    body = {"resource_type": "equipment", "resource_id": str(equipment.pk), "reason": "Secret reason"}
    return client.post(f"{TICKETS}/{key}/actions/start-outage", body, format="json")


@pytest.mark.parametrize("is_decided", [False, True])
@pytest.mark.parametrize(
    "change", [{"subject": "More"}, {"description": "More"}, {"ticket_type": TicketType.INCIDENT.value}]
)
def test_requester_cannot_change_what_the_approver_decides_on(
    change, is_decided, pending, requester_client, agent_client, approver_client
):
    if is_decided:
        assert (
            approver_client.post(f"{TICKETS}/{pending['key']}/actions/approve", {}, format="json").status_code == 200
        )
    if "ticket_type" in change:
        Ticket.objects.filter(pk=pending["id"]).update(ticket_type=TicketType.SERVICE_REQUEST.value)
    refused = _patch(requester_client, pending["key"], **change)
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "request_locked_by_approval")
    assert _patch(requester_client, pending["key"], external_reference="PO-1").status_code == 200
    assert _patch(agent_client, pending["key"], **change).status_code == 200


@pytest.mark.parametrize("decision", ["pending", "rejected"])
def test_unapproved_request_cannot_be_closed_as_done(
    decision, pending, service_desk_setup, agent_client, approver_client
):
    setup = service_desk_setup
    TicketStatusTransition.objects.create(
        from_status=setup["status_open"], to_status=setup["status_closed"], allowed_roles=["agent"]
    )
    key = pending["key"]
    if decision == "rejected":
        body = {"comment": "No budget"}
        assert approver_client.post(f"{TICKETS}/{key}/actions/reject", body, format="json").status_code == 200

    def close(code):
        body = {"to_status_id": setup["status_closed"].id, "version": Ticket.objects.get(key=key).version}
        body |= {"resolution_code": code} if code else {}
        return agent_client.post(f"{TICKETS}/{key}/actions/transition", body, format="json")

    refused = close("fulfilled")
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "approval_required")
    assert close("withdrawn").status_code == 200


def test_null_character_in_an_answer_is_422(service_desk_setup, requester_client, pending):
    body = {
        "subject": "s",
        "description": "d",
        "category_id": service_desk_setup["category"].id,
        "request_template_id": RequestTemplate.objects.get().pk,
        "form_answers": {"why": "a\x00b"},
    }
    response = requester_client.post(TICKETS, body, format="json")
    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "form_answers.why"


def test_requesters_do_not_see_work_notes(service_desk_setup, pending, requester_client, agent_client):
    equipment = create_computing_equipment(sku="PC-1", name="PC 1")
    key = pending["key"]
    link = {"resource_type": "equipment", "resource_id": str(equipment.pk)}
    assert agent_client.post(f"{TICKETS}/{key}/resources", link, format="json").status_code == 201
    detail = _outage(agent_client, key, equipment).json()["data"]
    item, outage = detail["checklist_items"][0], detail["outages"][0]
    agent_client.patch(f"{TICKETS}/{key}/checklist-items/{item['id']}", {"is_done": True}, format="json")
    url = f"{TICKETS}/{key}/outages/{outage['id']}/actions/record-repair"
    agent_client.post(url, {"notes": "Secret repair"}, format="json")

    for path in (f"{TICKETS}/{key}", f"{TICKETS}/{key}/activity"):
        shown = requester_client.get(path).content.decode()
        assert "Secret" not in shown and "Grant root" not in shown, path
        full = agent_client.get(path).content.decode()
        assert "Secret repair" in full and "Grant root" in full, path
    mine = requester_client.get(f"{TICKETS}/{key}").json()["data"]
    assert mine["outages"][0]["status"]["value"] == "repaired"


def test_approver_reads_but_adds_nothing(pending, approver_client):
    from django.core.files.uploadedfile import SimpleUploadedFile

    url = f"{TICKETS}/{pending['key']}"
    assert approver_client.get(url).status_code == 200
    file = SimpleUploadedFile("a.txt", b"hello", content_type="text/plain")
    assert approver_client.post(f"{url}/attachments", {"file": file}, format="multipart").status_code == 403
    assert approver_client.post(f"{url}/watchers", {}, format="json").status_code == 403
    equipment = create_computing_equipment(sku="PC-1", name="PC 1")
    link = {"resource_type": "equipment", "resource_id": str(equipment.pk)}
    assert approver_client.post(f"{url}/resources", link, format="json").status_code == 403
    work = approver_client.post(
        f"{url}/work-logs", {"time_spent_minutes": 5}, format="json", headers={"Idempotency-Key": str(uuid4())}
    )
    assert work.status_code == 403, work.content


def test_approver_cannot_use_a_requester_transition(pending, service_desk_setup, approver_client, requester_client):
    setup = service_desk_setup
    TicketStatusTransition.objects.create(
        from_status=setup["status_open"], to_status=setup["status_closed"], allowed_roles=["requester"]
    )
    url = f"{TICKETS}/{pending['key']}"
    body = {"to_status_id": setup["status_closed"].id, "version": Ticket.objects.get().version}
    assert approver_client.get(url).json()["data"]["available_transitions"] == []
    assert approver_client.post(f"{url}/actions/transition", body, format="json").status_code == 403
    assert requester_client.post(f"{url}/actions/transition", body, format="json").status_code == 200


def test_outage_ended_on_the_lab_screens_does_not_block_the_next_fault(service_desk_setup, agent_client, agent_user):
    equipment = create_computing_equipment(sku="PC-1", name="PC 1")
    links = [{"resource_type": "equipment", "resource_id": str(equipment.pk)}]
    first = _file(agent_client, service_desk_setup, linked_resources=links)
    second = _file(agent_client, service_desk_setup, linked_resources=links)
    assert _outage(agent_client, first["key"], equipment).status_code == 200
    stale = TicketResourceOutage.objects.get()
    end_downtime(DowntimeActionInput(stale.downtime_id), actor=agent_user)

    hour = timedelta(hours=1)
    started = stale.started_at - timedelta(days=20)
    ResourceDowntime.objects.get_queryset().filter(pk=stale.downtime_id).update(
        starts_at=started, ends_at=started + hour
    )
    TicketResourceOutage.objects.filter(pk=stale.pk).update(started_at=started)

    assert _outage(agent_client, second["key"], equipment).status_code == 200
    stale.refresh_from_db()
    assert stale.status == "released" and stale.ended_at - stale.started_at == hour
    assert TicketActivity.objects.filter(ticket_id=first["id"], event_type="outage_released").count() == 1


@pytest.mark.parametrize("condition", ["out_of_service", "in_maintenance"])
def test_repair_is_not_announced_while_another_downtime_covers_it(
    condition, service_desk_setup, agent_client, agent_user
):
    from core.labs.features.downtime.public import ScheduleDowntimeInput, schedule_downtime

    equipment = create_computing_equipment(sku="PC-1", name="PC 1")
    links = [{"resource_type": "equipment", "resource_id": str(equipment.pk)}]
    key = _file(agent_client, service_desk_setup, linked_resources=links)["key"]
    _outage(agent_client, key, equipment)
    outage = TicketResourceOutage.objects.get()
    end_downtime(DowntimeActionInput(outage.downtime_id), actor=agent_user)
    window = ScheduleDowntimeInput(
        resource_type="equipment", resource_id=equipment.pk, condition=condition, reason="fault"
    )
    schedule_downtime(window, actor=agent_user)
    url = f"{TICKETS}/{key}/outages/{outage.pk}/actions"
    assert agent_client.post(f"{url}/record-repair", {"notes": "x"}, format="json").status_code == 200
    refused = agent_client.post(f"{url}/verify", {"is_passed": True}, format="json")
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "invalid_state_transition")


def test_switching_working_hours_on_does_not_distort_open_clocks(service_desk_setup, agent_client, agent_user):
    setup = service_desk_setup
    for name, minutes in (("priority_med", 7200), ("priority_high", 7200)):
        setup[name].resolution_target_minutes = minutes
        setup[name].save()
    with freeze_time(MONDAY):
        data = _file(agent_client, setup, assignee_id=agent_user.pk, priority_id=setup["priority_med"].pk)
        ticket = Ticket.objects.get(pk=data["id"])
    pause = timedelta(days=3)
    Ticket.objects.filter(pk=ticket.pk).update(
        sla_paused_seconds=int(pause.total_seconds()),
        resolution_due_at=ticket.resolution_due_at + pause,
        first_response_at=MONDAY,
    )
    due = ticket.resolution_due_at + pause
    setup["settings"].business_hours_enabled = True
    setup["settings"].save()
    with freeze_time(MONDAY + timedelta(days=3, minutes=5)):
        ticket.refresh_from_db()
        assert sla_summary(ticket)["resolution"]["state"] == "ok"
        assert tasks.send_sla_warnings() == 0
        assert _patch(agent_client, ticket.key, priority_id=setup["priority_high"].pk).status_code == 200
        ticket.refresh_from_db()
        assert ticket.resolution_due_at == due


def test_paused_clock_is_paused_even_after_its_old_deadline(service_desk_setup, agent_client):
    priority = service_desk_setup["priority_med"]
    priority.resolution_target_minutes = 240
    priority.save()
    with freeze_time(MONDAY):
        ticket = Ticket.objects.get(pk=_file(agent_client, service_desk_setup, priority_id=priority.pk)["id"])
    ticket.sla_paused_at = MONDAY + timedelta(hours=1)
    assert sla_summary(ticket, now=MONDAY + timedelta(days=2))["resolution"]["state"] == "paused"
    ticket.sla_paused_at = MONDAY + timedelta(hours=5)
    assert sla_summary(ticket, now=MONDAY + timedelta(days=2))["resolution"]["state"] == "breached"


def test_priority_still_follows_after_a_requester_edit_and_after_clearing(
    service_desk_setup, requester_client, agent_client
):
    def of(response):
        assert response.status_code == 200, response.content
        return response.json()["data"]["priority"]["id"]

    def filed(impact, urgency):
        return _file(agent_client, service_desk_setup, impact=impact, urgency=urgency)["priority"]["id"]

    key = _file(requester_client, service_desk_setup, impact="3", urgency="3")["key"]
    assert of(_patch(requester_client, key, impact="1")) == filed("3", "3")
    assert of(_patch(agent_client, key, urgency="1")) == filed("1", "1")
    default = _file(agent_client, service_desk_setup)["priority"]["id"]
    assert of(_patch(agent_client, key, impact="", urgency="")) == default
    assert of(_patch(agent_client, key, impact="3", urgency="3")) == filed("3", "3")


def test_too_few_working_hours_are_refused(service_desk_setup, admin_client):
    hours = [{"weekday": 0, "open_time": "08:00", "close_time": "08:01"}]
    response = admin_client.patch("/api/service-desk/admin/settings", {"business_hours": hours}, format="json")
    assert response.status_code == 422


def test_report_counts_a_long_outage_only_inside_the_window(service_desk_setup, agent_client):
    equipment = create_computing_equipment(sku="PC-1", name="PC 1")
    links = [{"resource_type": "equipment", "resource_id": str(equipment.pk)}]
    key = _file(agent_client, service_desk_setup, linked_resources=links)["key"]
    _outage(agent_client, key, equipment)
    outage = TicketResourceOutage.objects.get()
    TicketResourceOutage.objects.filter(pk=outage.pk).update(started_at=outage.started_at - timedelta(days=40))
    row = agent_client.get("/api/service-desk/reports?days=30").json()["data"]["problem_resources"][0]
    assert row["outage_count"] == 1
    assert row["out_of_service_hours"] == pytest.approx(720, abs=1)
