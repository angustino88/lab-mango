"""Request input rules (audit F09, F13).

- Removing a watcher or a resource takes its target from the path; the old body/query routes are gone (F09).
- ``GET`` and ``DELETE`` carry no body: one is 400 ``unexpected_body`` (F09).
- The canned-response list reads ``ticket`` through its query serializer, and the new item reads and removals take
  no query parameters: any other key is 400 (F13, QRY-1).

Strict JSON parsing and unknown body fields are main's shared mechanisms (``StandardJSONParser``,
``AppAPIView`` strict input) and are covered there.
"""

import pytest

from core.service_desk.models import Ticket, TicketResourceLink, TicketWatcher

API = "/api/service-desk"
TICKETS = f"{API}/tickets"


def _ticket(client, setup):
    res = client.post(
        TICKETS, {"subject": "Strict", "description": "Desc", "category_id": setup["category"].id}, format="json"
    )
    assert res.status_code == 201, res.content
    return res.json()["data"]


def _error(res, status, code):
    assert res.status_code == status, res.content
    body = res.json()["error"]
    assert body["code"] == code, body
    return body


@pytest.mark.django_db
class TestQueryParameters:
    def test_canned_responses_read_ticket_through_the_query_serializer(self, service_desk_setup, agent_client):
        key = _ticket(agent_client, service_desk_setup)["key"]
        assert agent_client.get(f"{API}/canned-responses?ticket={key}").status_code == 200
        body = _error(agent_client.get(f"{API}/canned-responses?tickets={key}"), 400, "invalid_query")
        assert [d["field"] for d in body["details"]] == ["tickets"]

    def test_item_reads_and_removals_refuse_unknown_parameters(
        self, service_desk_setup, agent_client, admin_client, agent_user
    ):
        key = _ticket(agent_client, service_desk_setup)["key"]
        comment = agent_client.post(f"{TICKETS}/{key}/comments", {"body": "x"}, format="json").json()["data"]
        agent_client.post(f"{TICKETS}/{key}/watchers", {}, format="json")
        category_id = service_desk_setup["category"].id
        for res in (
            agent_client.get(f"{TICKETS}/{key}/comments/{comment['id']}?expand=all"),
            admin_client.get(f"{API}/categories/{category_id}?expand=all"),
            agent_client.delete(f"{TICKETS}/{key}/watchers/{agent_user.id}?force=1"),
        ):
            body = _error(res, 400, "invalid_query")
            assert [d["field"] for d in body["details"]] in (["expand"], ["force"])
        assert TicketWatcher.objects.filter(ticket__key=key, user=agent_user).exists()


@pytest.mark.django_db
class TestRemovalByPath:
    def test_watcher_and_resource_removal_by_path(self, service_desk_setup, agent_client, agent_user):
        key = _ticket(agent_client, service_desk_setup)["key"]
        assert agent_client.post(f"{TICKETS}/{key}/watchers", {}, format="json").status_code == 201
        res = agent_client.delete(f"{TICKETS}/{key}/watchers/{agent_user.id}")
        assert res.status_code == 204, res.content
        assert not TicketWatcher.objects.filter(ticket__key=key, user=agent_user).exists()

        TicketResourceLink.objects.create(
            ticket=Ticket.objects.get(key=key), resource_type="room", resource_id="7", linked_by=agent_user
        )
        res = agent_client.delete(f"{TICKETS}/{key}/resources/room/7")
        assert res.status_code == 204, res.content
        assert not TicketResourceLink.objects.filter(ticket__key=key, is_active=True).exists()
        _error(agent_client.delete(f"{TICKETS}/{key}/resources/room/7"), 404, "not_found")

    def test_delete_and_get_carry_no_body(self, service_desk_setup, agent_client, agent_user):
        key = _ticket(agent_client, service_desk_setup)["key"]
        agent_client.post(f"{TICKETS}/{key}/watchers", {}, format="json")
        res = agent_client.delete(f"{TICKETS}/{key}/watchers/{agent_user.id}", {"user_id": 1}, format="json")
        _error(res, 400, "unexpected_body")
        assert TicketWatcher.objects.filter(ticket__key=key, user=agent_user).exists()
        res = agent_client.generic("GET", f"{TICKETS}/{key}", '{"a": 1}', content_type="application/json")
        _error(res, 400, "unexpected_body")

    def test_old_body_and_query_removal_routes_are_gone(self, service_desk_setup, agent_client, agent_user):
        key = _ticket(agent_client, service_desk_setup)["key"]
        agent_client.post(f"{TICKETS}/{key}/watchers", {}, format="json")
        TicketResourceLink.objects.create(
            ticket=Ticket.objects.get(key=key), resource_type="room", resource_id="7", linked_by=agent_user
        )
        for res in (
            agent_client.delete(f"{TICKETS}/{key}/watchers?user_id={agent_user.id}"),
            agent_client.delete(f"{TICKETS}/{key}/resources?resource_type=room&resource_id=7"),
            agent_client.delete(f"{TICKETS}/{key}/watchers", {"user_id": agent_user.id}, format="json"),
            agent_client.delete(
                f"{TICKETS}/{key}/resources", {"resource_type": "room", "resource_id": "7"}, format="json"
            ),
        ):
            assert res.status_code == 405, res.content
        assert TicketWatcher.objects.filter(ticket__key=key, user=agent_user).exists()
        assert TicketResourceLink.objects.filter(ticket__key=key, is_active=True).exists()
