"""Error statuses and codes (audit F08, F22, F28).

- A relation id that points to nothing, or to something the caller cannot use, is 422 with
  ``does_not_exist`` on that field (REL-10, VAL-6), never 403 or 404.
- A disallowed transition is 409 ``invalid_state_transition`` (ACT-3); a duplicate label is 409
  ``already_exists`` with ``details[].field`` (VAL-7).
- A ticket, comment or attachment the caller cannot see answers 404 before any role check (ERR-5).
"""

import re
from typing import Any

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


def _assert_does_not_exist(res, field):
    assert res.status_code == 422, res.content
    error = res.json()["error"]
    assert error["code"] == "validation_failed"
    assert {"field": field, "code": "does_not_exist"} in [
        {"field": d["field"], "code": d["code"]} for d in error["details"]
    ], error


@pytest.mark.django_db
class TestRelationIdsThatPointToNothing:
    def test_ticket_create(self, service_desk_setup, agent_client, requester_user):
        cases: dict[str, dict[str, Any]] = {
            "category_id": {"category_id": MISSING_ID},
            "priority_id": {"priority_id": MISSING_ID},
            "on_behalf_of_id": {"on_behalf_of_id": MISSING_ID},
            "assignee_id": {"assignee_id": MISSING_ID},
            "team_id": {"team_id": MISSING_ID},
            "parent_key": {"parent_key": "SUP-999999"},
            "watcher_ids": {"watcher_ids": [requester_user.id, MISSING_ID]},
        }
        for field, extra in cases.items():
            body = {"subject": "Codes", "description": "Desc", "category_id": service_desk_setup["category"].id}
            _assert_does_not_exist(agent_client.post(TICKETS, {**body, **extra}, format="json"), field)

    def test_ticket_update_assign_and_transition(self, service_desk_setup, agent_client):
        key = _ticket(agent_client, service_desk_setup)["key"]
        for field, body in {
            "category_id": {"category_id": MISSING_ID},
            "priority_id": {"priority_id": MISSING_ID},
            "team_id": {"team_id": MISSING_ID},
            "parent_key": {"parent_key": "SUP-999999"},
        }.items():
            _assert_does_not_exist(
                agent_client.patch(f"{TICKETS}/{key}", body, format="json", HTTP_IF_MATCH="*"), field
            )
        _assert_does_not_exist(
            agent_client.post(f"{TICKETS}/{key}/actions/assign", {"assignee_id": MISSING_ID}, format="json"),
            "assignee_id",
        )
        _assert_does_not_exist(
            agent_client.post(
                f"{TICKETS}/{key}/actions/transition", {"to_status_id": MISSING_ID}, format="json", HTTP_IF_MATCH="*"
            ),
            "to_status_id",
        )

    def test_link_target(self, service_desk_setup, agent_client):
        key = _ticket(agent_client, service_desk_setup)["key"]
        _assert_does_not_exist(
            agent_client.post(
                f"{TICKETS}/{key}/links", {"target_key": "SUP-999999", "link_type": "relates_to"}, format="json"
            ),
            "target_key",
        )

    def test_admin_relations(self, service_desk_setup, admin_client):
        _assert_does_not_exist(
            admin_client.post(
                f"{API}/admin/transitions",
                {"from_status_id": MISSING_ID, "to_status_id": service_desk_setup["status_open"].id},
                format="json",
            ),
            "from_status_id",
        )
        _assert_does_not_exist(
            admin_client.post(f"{API}/teams", {"name": "Ops", "member_ids": [MISSING_ID]}, format="json"),
            "member_ids",
        )


@pytest.mark.django_db
class TestConflictCodes:
    def test_disallowed_transition_is_409_invalid_state_transition(self, service_desk_setup, agent_client):
        key = _ticket(agent_client, service_desk_setup)["key"]
        # Open -> Closed has no configured transition.
        res = agent_client.post(
            f"{TICKETS}/{key}/actions/transition",
            {"to_status_id": service_desk_setup["status_closed"].id},
            format="json",
            HTTP_IF_MATCH="*",
        )
        assert res.status_code == 409, res.content
        assert res.json()["error"]["code"] == "invalid_state_transition"

    def test_duplicate_label_is_409_already_exists(self, service_desk_setup, admin_client):
        assert admin_client.post(f"{API}/labels", {"name": "Calibration"}, format="json").status_code == 201
        other = admin_client.post(f"{API}/labels", {"name": "Other"}, format="json").json()["data"]
        for res in (
            admin_client.post(f"{API}/labels", {"name": "calibration"}, format="json"),
            admin_client.patch(f"{API}/labels/{other['id']}", {"name": "Calibration"}, format="json"),
        ):
            assert res.status_code == 409, res.content
            error = res.json()["error"]
            assert error["code"] == "already_exists"
            assert [(d["field"], d["code"]) for d in error["details"]] == [("name", "already_exists")]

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
            requester_client.delete(f"{TICKETS}/{key}/resources?resource_type=room&resource_id=1"),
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
