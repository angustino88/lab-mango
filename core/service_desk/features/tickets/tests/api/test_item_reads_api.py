"""One record of each service desk collection can be read, so every create's Location resolves (HTTP-4, audit F11).

A record the reader may not see (an internal note, a restricted file, a link to a hidden ticket) is 404,
the same as a missing one (ERR-5).
"""

from urllib.parse import urlsplit

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from core.service_desk.models import TicketWatcher
from tests.factories import UserFactory

API = "/api/service-desk"
TICKETS = f"{API}/tickets"


def _resolves(client, res):
    assert res.status_code == 201, res.content
    path = urlsplit(res["Location"]).path
    read = client.get(path)
    assert read.status_code == 200, (path, read.content)
    assert read.json()["data"]["id"] == res.json()["data"]["id"]
    return path


def _ticket(client, setup, subject="Item reads"):
    res = client.post(
        TICKETS, {"subject": subject, "description": "Desc", "category_id": setup["category"].id}, format="json"
    )
    assert res.status_code == 201, res.content
    return res.json()["data"]["key"]


@pytest.mark.django_db
class TestTicketChildReads:
    def test_comment_attachment_and_link_locations_resolve(self, service_desk_setup, agent_client):
        key = _ticket(agent_client, service_desk_setup)
        other = _ticket(agent_client, service_desk_setup, "Other")

        comment = agent_client.post(f"{TICKETS}/{key}/comments", {"body": "Hello"}, format="json")
        assert _resolves(agent_client, comment) == f"{TICKETS}/{key}/comments/{comment.json()['data']['id']}"

        upload = SimpleUploadedFile("notes.txt", b"hello", content_type="text/plain")
        attachment = agent_client.post(f"{TICKETS}/{key}/attachments", {"file": upload}, format="multipart")
        _resolves(agent_client, attachment)

        link = agent_client.post(
            f"{TICKETS}/{key}/links", {"target_key": other, "link_type": "relates_to"}, format="json"
        )
        _resolves(agent_client, link)
        # The same link reads from the other ticket too, seen from that side.
        seen_from_other = agent_client.get(f"{TICKETS}/{other}/links/{link.json()['data']['id']}")
        assert seen_from_other.status_code == 200

    def test_hidden_children_are_404(self, service_desk_setup, requester_client, agent_client):
        key = _ticket(requester_client, service_desk_setup)
        internal = agent_client.post(
            f"{TICKETS}/{key}/comments", {"body": "Agents only", "visibility": "internal"}, format="json"
        ).json()["data"]
        upload = SimpleUploadedFile("secret.txt", b"x", content_type="text/plain")
        restricted = agent_client.post(
            f"{TICKETS}/{key}/attachments", {"file": upload, "is_restricted": "true"}, format="multipart"
        ).json()["data"]

        assert agent_client.get(f"{TICKETS}/{key}/comments/{internal['id']}").status_code == 200
        assert requester_client.get(f"{TICKETS}/{key}/comments/{internal['id']}").status_code == 404
        assert requester_client.get(f"{TICKETS}/{key}/attachments/{restricted['id']}").status_code == 404

    def test_children_of_another_requesters_ticket_are_404(self, service_desk_setup, requester_client):
        key = _ticket(requester_client, service_desk_setup)
        comment = requester_client.post(f"{TICKETS}/{key}/comments", {"body": "Mine"}, format="json").json()["data"]
        upload = SimpleUploadedFile("mine.txt", b"x", content_type="text/plain")
        attachment = requester_client.post(
            f"{TICKETS}/{key}/attachments", {"file": upload}, format="multipart"
        ).json()["data"]

        stranger = APIClient()
        stranger.force_authenticate(user=UserFactory(username="requester2", email="requester2@example.com"))
        assert stranger.get(f"{TICKETS}/{key}/comments/{comment['id']}").status_code == 404
        assert stranger.get(f"{TICKETS}/{key}/attachments/{attachment['id']}").status_code == 404

    def test_link_to_a_hidden_ticket_is_404(self, service_desk_setup, requester_client, agent_client):
        key = _ticket(requester_client, service_desk_setup)
        hidden = _ticket(agent_client, service_desk_setup, "Not the requester's")
        link = agent_client.post(
            f"{TICKETS}/{key}/links", {"target_key": hidden, "link_type": "relates_to"}, format="json"
        ).json()["data"]

        assert agent_client.get(f"{TICKETS}/{key}/links/{link['id']}").status_code == 200
        assert requester_client.get(f"{TICKETS}/{key}/links/{link['id']}").status_code == 404

    @pytest.mark.parametrize("target", ["agent", "zero"])
    def test_requester_cannot_remove_another_watcher(self, target, service_desk_setup, requester_client, agent_user):
        """A requester manages only their own subscription; ``0`` is not a shorthand for "me"."""
        key = _ticket(requester_client, service_desk_setup)
        user_id = agent_user.pk if target == "agent" else 0
        watchers_before = set(TicketWatcher.objects.filter(ticket__key=key).values_list("user_id", flat=True))
        res = requester_client.delete(f"{TICKETS}/{key}/watchers/{user_id}")
        assert res.status_code == 403, res.content
        assert set(TicketWatcher.objects.filter(ticket__key=key).values_list("user_id", flat=True)) == watchers_before

    def test_deleted_comment_and_wrong_ticket_are_404(self, service_desk_setup, agent_client):
        key = _ticket(agent_client, service_desk_setup)
        other = _ticket(agent_client, service_desk_setup, "Other")
        comment = agent_client.post(f"{TICKETS}/{key}/comments", {"body": "Bye"}, format="json").json()["data"]

        assert agent_client.get(f"{TICKETS}/{other}/comments/{comment['id']}").status_code == 404
        assert agent_client.delete(f"{TICKETS}/{key}/comments/{comment['id']}").status_code == 204
        assert agent_client.get(f"{TICKETS}/{key}/comments/{comment['id']}").status_code == 404


@pytest.mark.django_db
class TestConfigurationReads:
    def test_admin_create_locations_resolve(self, service_desk_setup, admin_client):
        _resolves(admin_client, admin_client.post(f"{API}/categories", {"name": "Software"}, format="json"))
        _resolves(
            admin_client,
            admin_client.post(
                f"{API}/priorities",
                {"name": "Urgent", "rank": 9, "response_target_minutes": 15, "resolution_target_minutes": 120},
                format="json",
            ),
        )
        _resolves(
            admin_client,
            admin_client.post(f"{API}/statuses", {"name": "Waiting", "system_state": "active"}, format="json"),
        )
        _resolves(
            admin_client,
            admin_client.post(
                f"{API}/admin/transitions",
                {
                    "from_status_id": service_desk_setup["status_open"].id,
                    "to_status_id": service_desk_setup["status_closed"].id,
                },
                format="json",
            ),
        )
        _resolves(admin_client, admin_client.post(f"{API}/teams", {"name": "Ops"}, format="json"))
        _resolves(admin_client, admin_client.post(f"{API}/labels", {"name": "Vendor"}, format="json"))
        _resolves(
            admin_client,
            admin_client.post(f"{API}/admin/canned-responses", {"title": "Ack", "body": "Hi"}, format="json"),
        )

    def test_missing_record_is_404_and_requesters_cannot_read(
        self, service_desk_setup, admin_client, requester_client
    ):
        assert admin_client.get(f"{API}/categories/999999").status_code == 404
        category_id = service_desk_setup["category"].id
        assert requester_client.get(f"{API}/categories/{category_id}").status_code == 403


@pytest.mark.django_db
class TestCannedResponseTitles:
    def test_title_for_every_agent_is_unique_too(self, service_desk_setup, admin_client):
        path = f"{API}/admin/canned-responses"
        assert admin_client.post(path, {"title": "Ack", "body": "Hi"}, format="json").status_code == 201
        dup = admin_client.post(path, {"title": "Ack", "body": "Again"}, format="json")
        assert dup.status_code == 409, dup.content
        assert dup.json()["error"]["code"] == "conflict"
