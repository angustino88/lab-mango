"""Strict request input (audit F09, F12, F13).

- JSON writes parse strictly: form bodies are 415, duplicate keys and non-objects are 400 (F12).
- Query parameters are allowlisted per operation on reads and writes: unknown ones are 400 (F13).
- Removing a watcher or a resource takes its target from the path; ``GET`` and ``DELETE`` carry no
  body. The old body/query routes keep working for one release and are marked deprecated (F09).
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
class TestStrictJSON:
    def test_form_bodies_are_415_on_json_writes(self, service_desk_setup, agent_client, admin_client):
        key = _ticket(agent_client, service_desk_setup)["key"]
        for res in (
            agent_client.post(TICKETS, {"subject": "Form", "description": "x"}),
            agent_client.post(f"{TICKETS}/{key}/comments", {"body": "Form"}),
            admin_client.post(f"{API}/labels", {"name": "Form"}),
        ):
            _error(res, 415, "unsupported_media_type")

    def test_duplicate_keys_and_non_objects_are_400(self, service_desk_setup, agent_client):
        key = _ticket(agent_client, service_desk_setup)["key"]
        for body in ('{"body": "a", "body": "b"}', '["body"]', '{"body": NaN}'):
            res = agent_client.post(f"{TICKETS}/{key}/comments", body, content_type="application/json")
            assert res.status_code == 400, (body, res.content)

    def test_merge_patch_is_accepted_on_patch(self, service_desk_setup, agent_client):
        key = _ticket(agent_client, service_desk_setup)["key"]
        res = agent_client.patch(
            f"{TICKETS}/{key}",
            '{"subject": "Merged"}',
            content_type="application/merge-patch+json",
            HTTP_IF_MATCH="*",
        )
        assert res.status_code == 200, res.content
        assert res.json()["data"]["subject"] == "Merged"

    def test_unknown_body_fields_are_422(self, service_desk_setup, agent_client):
        key = _ticket(agent_client, service_desk_setup)["key"]
        res = agent_client.patch(f"{TICKETS}/{key}", {"subject": "x", "bogus": 1}, format="json", HTTP_IF_MATCH="*")
        body = _error(res, 422, "validation_failed")
        assert ("bogus", "unknown_field") in [(d["field"], d["code"]) for d in body["details"]]


@pytest.mark.django_db
class TestUnknownQueryParameters:
    def test_reads_and_writes_refuse_unknown_parameters(self, service_desk_setup, agent_client, admin_client):
        key = _ticket(agent_client, service_desk_setup)["key"]
        for res in (
            agent_client.get(f"{TICKETS}/{key}?expand=all"),
            agent_client.get(f"{TICKETS}/{key}/comments?expand=all"),
            admin_client.get(f"{API}/categories?bogus=1"),
            agent_client.post(f"{TICKETS}/{key}/comments?notify=false", {"body": "x"}, format="json"),
            agent_client.patch(f"{TICKETS}/{key}?force=1", {"subject": "x"}, format="json", HTTP_IF_MATCH="*"),
        ):
            body = _error(res, 400, "invalid_query")
            assert body["details"] and all(d["code"] == "invalid_query" for d in body["details"])

    def test_documented_parameters_still_work(self, service_desk_setup, agent_client):
        key = _ticket(agent_client, service_desk_setup)["key"]
        assert agent_client.get(f"{API}/canned-responses?ticket={key}").status_code == 200
        _error(agent_client.get(f"{API}/canned-responses?tickets={key}"), 400, "invalid_query")
        # The web app pages the activity list already.
        assert agent_client.get(f"{TICKETS}/{key}/activity?page=1").status_code == 200
        assert agent_client.get(f"{TICKETS}?page=1&page_size=10").status_code == 200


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

    def test_deprecated_routes_still_work(self, service_desk_setup, agent_client, agent_user):
        key = _ticket(agent_client, service_desk_setup)["key"]
        agent_client.post(f"{TICKETS}/{key}/watchers", {}, format="json")
        assert agent_client.delete(f"{TICKETS}/{key}/watchers?user_id={agent_user.id}").status_code == 204
        agent_client.post(f"{TICKETS}/{key}/watchers", {}, format="json")
        assert (
            agent_client.delete(f"{TICKETS}/{key}/watchers", {"user_id": agent_user.id}, format="json").status_code
            == 204
        )
