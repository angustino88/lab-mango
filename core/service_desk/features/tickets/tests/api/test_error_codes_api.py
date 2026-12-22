"""Error statuses and codes (audit F08, F22, F28).

- A disallowed transition is 409 ``invalid_state_transition`` (ACT-3); a target status that does not exist
  stays 422, because it is not a state conflict.
- Configuration cross-field rules are 422 ``validation_failed`` naming the field (VAL-5).
- A ticket, comment or attachment the caller cannot see answers 404 before any role check (ERR-5).

Not covered here, by owner decision: REL-10 ``does_not_exist`` for body ids that match nothing and the
field-level 409 ``already_exists`` (both marked missing in docs/api/mechanisms.md).
"""

import re

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core.service_desk.models import TicketComment

API = "/api/service-desk"
TICKETS = f"{API}/tickets"
MISSING_ID = 987654


def _ticket(client, setup, **extra):
    res = client.post(
        TICKETS,
        {"subject": "Codes", "description": "Desc", "category_id": setup["category"].id, **extra},
        format="json",
    )
    assert res.status_code == 201, res.content
    return res.json()["data"]


@pytest.mark.django_db
class TestConflictCodes:
    def test_disallowed_transition_is_409_invalid_state_transition(self, service_desk_setup, agent_client):
        ticket = _ticket(agent_client, service_desk_setup)
        # Open -> Closed has no configured transition.
        res = agent_client.post(
            f"{TICKETS}/{ticket['key']}/actions/transition",
            {"to_status_id": service_desk_setup["status_closed"].id, "version": ticket["version"]},
            format="json",
        )
        assert res.status_code == 409, res.content
        assert res.json()["error"]["code"] == "invalid_state_transition"

    def test_missing_target_status_is_not_a_state_conflict(self, service_desk_setup, agent_client):
        ticket = _ticket(agent_client, service_desk_setup)
        res = agent_client.post(
            f"{TICKETS}/{ticket['key']}/actions/transition",
            {"to_status_id": MISSING_ID, "version": ticket["version"]},
            format="json",
        )
        assert res.status_code == 422, res.content
        assert res.json()["error"]["code"] == "invalid_field_value"

    def test_configuration_rules_name_the_field(self, service_desk_setup, admin_client):
        res = admin_client.post(
            f"{API}/statuses", {"name": "Odd", "system_state": "open", "is_final": True}, format="json"
        )
        assert res.status_code == 422, res.content
        error = res.json()["error"]
        assert error["code"] == "validation_failed"
        assert [d["field"] for d in error["details"]] == ["is_final"]


@pytest.mark.django_db
class TestHiddenRecordsAre404:
    def test_outsider_gets_404_before_any_role_check(self, service_desk_setup, agent_client, requester_client):
        key = _ticket(agent_client, service_desk_setup)["key"]
        comment = agent_client.post(f"{TICKETS}/{key}/comments", {"body": "hi"}, format="json").json()["data"]
        upload = SimpleUploadedFile("a.txt", b"abc", content_type="text/plain")
        attachment = agent_client.post(f"{TICKETS}/{key}/attachments", {"file": upload}, format="multipart")
        assert attachment.status_code == 201, attachment.content
        attachment_id = attachment.json()["data"]["id"]
        for res in (
            requester_client.post(f"{TICKETS}/{key}/actions/assign", {"assignee_id": None}, format="json"),
            requester_client.delete(f"{TICKETS}/{key}/resources/room/1"),
            requester_client.patch(f"{TICKETS}/{key}/comments/{comment['id']}", {"body": "x"}, format="json"),
            requester_client.delete(f"{TICKETS}/{key}/comments/{comment['id']}"),
            requester_client.delete(f"{TICKETS}/{key}/attachments/{attachment_id}"),
            requester_client.post(
                f"{TICKETS}/{key}/links", {"target_key": key, "link_type": "relates_to"}, format="json"
            ),
            requester_client.delete(f"{TICKETS}/{key}/links/1"),
        ):
            assert res.status_code == 404, (res.request["PATH_INFO"], res.content)
            assert res.json()["error"]["code"] == "not_found"

    def test_comment_and_attachment_must_belong_to_the_ticket_in_the_url(self, service_desk_setup, agent_client):
        first = _ticket(agent_client, service_desk_setup)["key"]
        second = _ticket(agent_client, service_desk_setup)["key"]
        comment = agent_client.post(f"{TICKETS}/{first}/comments", {"body": "hi"}, format="json").json()["data"]
        res = agent_client.patch(f"{TICKETS}/{second}/comments/{comment['id']}", {"body": "moved"}, format="json")
        assert res.status_code == 404, res.content
        assert TicketComment.objects.get(pk=comment["id"]).body == "hi"

    def test_internal_note_is_404_to_its_requester(
        self, service_desk_setup, agent_client, requester_client, requester_user
    ):
        key = _ticket(agent_client, service_desk_setup, on_behalf_of_id=requester_user.id)["key"]
        note = agent_client.post(
            f"{TICKETS}/{key}/comments", {"body": "internal", "visibility": "internal"}, format="json"
        ).json()["data"]
        assert requester_client.get(f"{TICKETS}/{key}").status_code == 200
        assert requester_client.delete(f"{TICKETS}/{key}/comments/{note['id']}").status_code == 404

    def test_not_found_on_sub_resource_reads_carries_code_and_request_id(self, service_desk_setup, requester_client):
        for path in ("comments", "links", "activity"):
            res = requester_client.get(f"{TICKETS}/SUP-999999/{path}")
            assert res.status_code == 404
            error = res.json()["error"]
            assert error["code"] == "not_found"
            assert re.fullmatch(r"[0-9a-f]{32}", error["request_id"]), error
