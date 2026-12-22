"""Authorization matrix of the repair, approval, checklist, workspace and report endpoints."""

import pytest
from rest_framework.test import APIClient

from core.labs.models import ResourceDowntime
from core.service_desk.models import (
    RequestTemplate,
    Ticket,
    TicketChecklistItem,
    TicketPresence,
    TicketResourceOutage,
    TicketSavedView,
)
from tests.factories import UserFactory, create_computing_equipment

API = "/api/service-desk"
TICKETS = f"{API}/tickets"
pytestmark = pytest.mark.django_db


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def scene(service_desk_setup, requester_client, agent_client, agent_user):
    """The requester's ticket with a pending approval, a step and an outage, and a view of agent1."""
    equipment = create_computing_equipment(sku="PC-1", name="PC 1")
    template = RequestTemplate.objects.create(name="Access", code="access", checklist=["Grant"])
    template.approvers.add(UserFactory(username="boss"))
    body = {
        "subject": "S",
        "description": "D",
        "category_id": service_desk_setup["category"].id,
        "request_template_id": template.id,
    }
    created = requester_client.post(TICKETS, body, format="json")
    assert created.status_code == 201, created.content
    key = created.json()["data"]["key"]
    resource = {"resource_type": "equipment", "resource_id": str(equipment.pk)}
    assert agent_client.post(f"{TICKETS}/{key}/resources", resource, format="json").status_code < 300
    started = agent_client.post(f"{TICKETS}/{key}/actions/start-outage", {**resource, "reason": "x"}, format="json")
    assert started.status_code == 200, started.content
    view = TicketSavedView.objects.create(user=agent_user, name="Mine", query="")
    outages = f"tickets/{key}/outages/{TicketResourceOutage.objects.get().pk}/actions"
    return {
        "key": key,
        "approve": ("post", f"tickets/{key}/actions/approve", {}),
        "reject": ("post", f"tickets/{key}/actions/reject", {"comment": "no"}),
        "start-outage": ("post", f"tickets/{key}/actions/start-outage", {**resource, "reason": "x"}),
        "record-repair": ("post", f"{outages}/record-repair", {"notes": "x"}),
        "verify": ("post", f"{outages}/verify", {"is_passed": True}),
        "cancel": ("post", f"{outages}/cancel", {"reason": "x"}),
        "checklist": (
            "patch",
            f"tickets/{key}/checklist-items/{TicketChecklistItem.objects.get().pk}",
            {"is_done": True},
        ),
        "presence": ("put", f"tickets/{key}/presence", {}),
        "views-list": ("get", "saved-views", None),
        "views-create": ("post", "saved-views", {"name": "x", "query": ""}),
        "views-read": ("get", f"saved-views/{view.pk}", None),
        "views-delete": ("delete", f"saved-views/{view.pk}", None),
        "bulk": (
            "post",
            "tickets/bulk",
            {
                "operations": [
                    {"action": "assign", "id": Ticket.objects.get().pk, "data": {"assignee_id": agent_user.pk}}
                ]
            },
        ),
        "reports": ("get", "reports", None),
        "templates": ("get", "request-templates", None),
    }


def _state():
    ticket = Ticket.objects.select_related("approval").get()
    return (
        ticket.version,
        ticket.assignee_id,
        ticket.approval.status,
        ticket.activities.count(),
        TicketResourceOutage.objects.get().status,
        ResourceDowntime.objects.count(),
        TicketChecklistItem.objects.get().done_at,
        TicketPresence.objects.count(),
        TicketSavedView.objects.count(),
    )


TICKET_ACTIONS = ["approve", "reject", "start-outage", "record-repair", "verify", "cancel", "checklist"]
AGENT_ONLY = ["presence", "views-list", "views-create", "views-read", "views-delete", "bulk", "reports"]


@pytest.mark.parametrize("role", ["anonymous", "outsider", "requester", "approver"])
@pytest.mark.parametrize("name", [*TICKET_ACTIONS, *AGENT_ONLY, "templates"])
def test_everyone_but_staff_is_refused_without_side_effects(role, name, scene, requester_client):
    from core.users.models import User

    clients = {
        "anonymous": lambda: APIClient(),
        "outsider": lambda: client_for(UserFactory(username="outsider")),
        "requester": lambda: requester_client,
        "approver": lambda: client_for(User.objects.get(username="boss")),
    }
    if role == "anonymous":
        expected = (401, 403)
    elif name == "templates" or (role == "approver" and name in ("approve", "reject")):
        expected = (200,)
    elif role == "outsider" and name in TICKET_ACTIONS:
        expected = (404,)  # a hidden ticket looks missing
    else:
        expected = (403,)
    before = _state()
    method, path, body = scene[name]
    res = getattr(clients[role](), method)(f"{API}/{path}", body, format="json")
    assert res.status_code in expected, res.content
    if expected != (200,):
        assert res.json()["error"]["code"]
        assert _state() == before


def test_plain_agent_cannot_decide_but_administrator_can(scene, agent_client, admin_client):
    _, path, body = scene["approve"]
    assert agent_client.post(f"{API}/{path}", body, format="json").status_code == 403
    assert admin_client.post(f"{API}/{path}", body, format="json").json()["data"]["approval"]["status"]["value"] == (
        "approved"
    )


def test_child_ids_of_another_ticket_are_404(scene, service_desk_setup, agent_client):
    body = {"subject": "Other", "description": "D", "category_id": service_desk_setup["category"].id}
    other = agent_client.post(TICKETS, body, format="json").json()["data"]["key"]
    for name in ("record-repair", "verify", "cancel", "checklist"):
        method, path, payload = scene[name]
        res = getattr(agent_client, method)(f"{API}/{path.replace(scene['key'], other)}", payload, format="json")
        assert res.status_code == 404, (name, res.content)
    assert TicketResourceOutage.objects.get().status == "out_of_service"
    assert TicketChecklistItem.objects.get().done_at is None
