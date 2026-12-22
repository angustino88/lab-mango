"""Requesters never see agent-only content through history or related-ticket fields (audit F01, F03)."""

import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from core.service_desk.contracts import ActivityEventType
from core.service_desk.features.tickets.application.adapters import BenchAdapter
from core.service_desk.models.activity import TicketActivity
from core.service_desk.models.attachment import TicketAttachment
from core.service_desk.models.comment import TicketComment
from core.service_desk.models.ticket import Ticket
from tests.factories import BenchFactory

SECRET = "internal-secret-text"
SECRET_FILE = "restricted-secret-name.txt"


def _create(client, setup, subject="Visibility ticket"):
    res = client.post(
        "/api/service-desk/tickets",
        {
            "subject": subject,
            "description": "Desc",
            "category_id": setup["category"].id,
            "priority_id": setup["priority_med"].id,
        },
        format="json",
    )
    assert res.status_code == 201, res.content
    return res.json()["data"]


def _comment(client, key, body, visibility):
    res = client.post(
        f"/api/service-desk/tickets/{key}/comments", {"body": body, "visibility": visibility}, format="json"
    )
    assert res.status_code == 201, res.content
    return res.json()["data"]["id"]


def _requester_views(client, key):
    """Every requester response that embeds the ticket's history."""
    activity = client.get(f"/api/service-desk/tickets/{key}/activity")
    detail = client.get(f"/api/service-desk/tickets/{key}")
    assert activity.status_code == 200 and detail.status_code == 200
    return activity.json()["data"], detail.json()["data"]["activities"]


@pytest.mark.django_db
class TestInternalNoteHistory:
    def test_edited_and_deleted_internal_notes_stay_hidden(self, service_desk_setup, requester_client, agent_client):
        key = _create(requester_client, service_desk_setup)["key"]
        edited = _comment(agent_client, key, f"{SECRET} draft", "internal")
        res = agent_client.patch(
            f"/api/service-desk/tickets/{key}/comments/{edited}", {"body": f"{SECRET} final"}, format="json"
        )
        assert res.status_code == 200, res.content
        removed = _comment(agent_client, key, f"{SECRET} to delete", "internal")
        assert agent_client.delete(f"/api/service-desk/tickets/{key}/comments/{removed}").status_code == 204

        public = _comment(agent_client, key, "public reply", "public")
        res = agent_client.patch(
            f"/api/service-desk/tickets/{key}/comments/{public}", {"body": "public reply, edited"}, format="json"
        )
        assert res.status_code == 200

        for rows in _requester_views(requester_client, key):
            assert SECRET not in json.dumps(rows)
            events = [row["event_type"]["value"] for row in rows]
            assert events.count("comment_edited") == 1  # the public edit is still shown

        agent_rows = agent_client.get(f"/api/service-desk/tickets/{key}/activity").json()["data"]
        assert SECRET in json.dumps(agent_rows)

    def test_history_written_before_the_fix_is_hidden(self, service_desk_setup, requester_client, agent_client):
        """Rows from before this change carry no visibility key; the comment itself decides."""
        key = _create(requester_client, service_desk_setup)["key"]
        ticket = Ticket.objects.get(key=key)
        note_id = _comment(agent_client, key, "note", "internal")
        TicketActivity.objects.create(
            ticket=ticket,
            event_type=ActivityEventType.COMMENT_EDITED.value,
            actor_name="Agent",
            payload={"comment_id": note_id, "old_body": SECRET, "new_body": "note"},
        )
        TicketComment.objects.filter(pk=note_id).update(deleted_at=timezone.now())
        TicketActivity.objects.create(
            ticket=ticket,
            event_type=ActivityEventType.COMMENT_DELETED.value,
            actor_name="Agent",
            payload={"comment_id": note_id, "deleted_body": SECRET},
        )
        TicketActivity.objects.create(
            ticket=ticket,
            event_type=ActivityEventType.COMMENT_EDITED.value,
            actor_name="Agent",
            payload={"comment_id": 987654321, "old_body": SECRET, "new_body": "gone"},
        )

        for rows in _requester_views(requester_client, key):
            assert SECRET not in json.dumps(rows)


@pytest.mark.django_db
class TestRestrictedAttachmentHistory:
    def test_restricted_file_names_stay_hidden(self, service_desk_setup, requester_client, agent_client):
        key = _create(requester_client, service_desk_setup)["key"]
        up = agent_client.post(
            f"/api/service-desk/tickets/{key}/attachments",
            {"file": SimpleUploadedFile(SECRET_FILE, b"x", content_type="text/plain"), "is_restricted": "true"},
            format="multipart",
        )
        assert up.status_code == 201, up.content
        att_id = up.json()["data"]["id"]
        assert agent_client.delete(f"/api/service-desk/tickets/{key}/attachments/{att_id}").status_code == 204

        # A row written before this change: attachment_removed had no is_restricted key.
        TicketActivity.objects.create(
            ticket=Ticket.objects.get(key=key),
            event_type=ActivityEventType.ATTACHMENT_REMOVED.value,
            actor_name="Agent",
            payload={"attachment_id": att_id, "filename": SECRET_FILE},
        )

        for rows in _requester_views(requester_client, key):
            assert SECRET_FILE not in json.dumps(rows)
        agent_rows = agent_client.get(f"/api/service-desk/tickets/{key}/activity").json()["data"]
        assert SECRET_FILE in json.dumps(agent_rows)
        assert TicketAttachment.objects.filter(pk=att_id, is_restricted=True).exists()


@pytest.mark.django_db
class TestResourceSnapshotHistory:
    def test_snapshot_is_redacted_like_the_resource_link(
        self, service_desk_setup, requester_client, agent_client, monkeypatch
    ):
        bench = BenchFactory(name="Hidden Bench Name")
        key = _create(requester_client, service_desk_setup)["key"]
        res = agent_client.post(
            f"/api/service-desk/tickets/{key}/resources",
            {"resource_type": "bench", "resource_id": str(bench.id)},
            format="json",
        )
        assert res.status_code == 201, res.content

        monkeypatch.setattr(BenchAdapter, "can_view", lambda self, resource_id, user: False)

        detail = requester_client.get(f"/api/service-desk/tickets/{key}").json()["data"]
        assert detail["resource_links"][0]["snapshot"] == {"name": f"bench #{bench.id}", "restricted": True}
        for rows in _requester_views(requester_client, key):
            linked = [row for row in rows if row["event_type"]["value"] == "resource_linked"]
            assert len(linked) == 1
            assert linked[0]["payload"]["snapshot"] == {"name": f"bench #{bench.id}", "restricted": True}
            assert "Hidden Bench Name" not in json.dumps(rows)


@pytest.mark.django_db
class TestSnapshotLookupCost:
    """Snapshot redaction must not add a lookup per history row (PRF-2)."""

    def _link_benches(self, agent_client, key, count):
        for _ in range(count):
            bench = BenchFactory()
            res = agent_client.post(
                f"/api/service-desk/tickets/{key}/resources",
                {"resource_type": "bench", "resource_id": str(bench.id)},
                format="json",
            )
            assert res.status_code == 201, res.content

    def _activity_queries(self, client, key):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as ctx:
            assert client.get(f"/api/service-desk/tickets/{key}/activity").status_code == 200
        return len(ctx.captured_queries)

    def test_agents_read_history_in_a_fixed_number_of_queries(
        self, service_desk_setup, requester_client, agent_client
    ):
        key = _create(requester_client, service_desk_setup)["key"]
        self._link_benches(agent_client, key, 1)
        self._activity_queries(agent_client, key)  # warm the caller's cached permissions
        few = self._activity_queries(agent_client, key)
        self._link_benches(agent_client, key, 5)
        assert self._activity_queries(agent_client, key) == few

    def test_requesters_look_up_each_resource_once(
        self, service_desk_setup, requester_client, agent_client, monkeypatch
    ):
        bench = BenchFactory()
        key = _create(requester_client, service_desk_setup)["key"]
        path = f"/api/service-desk/tickets/{key}/resources"
        body = {"resource_type": "bench", "resource_id": str(bench.id)}
        for _ in range(3):  # link, unlink, link again: three history rows for one resource
            assert agent_client.post(path, body, format="json").status_code == 201
            assert agent_client.delete(f"{path}/bench/{bench.id}").status_code in (200, 204)
        calls = []
        real = BenchAdapter.can_view
        monkeypatch.setattr(
            BenchAdapter, "can_view", lambda self, rid, user: calls.append(rid) or real(self, rid, user)
        )

        assert requester_client.get(f"/api/service-desk/tickets/{key}/activity").status_code == 200

        assert calls == [str(bench.id)]


@pytest.mark.django_db
class TestRelatedTicketVisibility:
    def test_requester_sees_only_related_tickets_they_can_open(
        self, service_desk_setup, requester_client, agent_client
    ):
        mine = _create(requester_client, service_desk_setup, subject="My ticket")
        my_other = _create(requester_client, service_desk_setup, subject="My other ticket")
        foreign_parent = _create(agent_client, service_desk_setup, subject="Foreign parent secret")
        foreign_link = _create(agent_client, service_desk_setup, subject="Foreign link secret")

        res = agent_client.patch(
            f"/api/service-desk/tickets/{mine['key']}",
            {"version": mine["version"], "parent_key": foreign_parent["key"]},
            format="json",
        )
        assert res.status_code == 200, res.content
        for target in (foreign_link["key"], my_other["key"]):
            res = agent_client.post(
                f"/api/service-desk/tickets/{mine['key']}/links",
                {"target_key": target, "link_type": "relates_to"},
                format="json",
            )
            assert res.status_code == 201, res.content
        # A foreign child under the requester's other ticket.
        foreign_child = _create(agent_client, service_desk_setup, subject="Foreign child secret")
        res = agent_client.patch(
            f"/api/service-desk/tickets/{foreign_child['key']}",
            {"version": foreign_child["version"], "parent_key": my_other["key"]},
            format="json",
        )
        assert res.status_code == 200, res.content

        detail = requester_client.get(f"/api/service-desk/tickets/{mine['key']}").json()["data"]
        assert detail["parent"] is None
        assert [link["ticket"]["id"] for link in detail["ticket_links"]] == [my_other["id"]]
        links = requester_client.get(f"/api/service-desk/tickets/{mine['key']}/links").json()["data"]
        assert [link["ticket"]["id"] for link in links] == [my_other["id"]]
        other = requester_client.get(f"/api/service-desk/tickets/{my_other['key']}").json()["data"]
        assert other["children"] == []
        assert [link["ticket"]["id"] for link in other["ticket_links"]] == [mine["id"]]
        for body in (detail, links, other):
            assert "secret" not in json.dumps(body)

        agent_detail = agent_client.get(f"/api/service-desk/tickets/{mine['key']}").json()["data"]
        assert agent_detail["parent"]["id"] == foreign_parent["id"]
        assert len(agent_detail["ticket_links"]) == 2
        agent_other = agent_client.get(f"/api/service-desk/tickets/{my_other['key']}").json()["data"]
        assert [child["id"] for child in agent_other["children"]] == [foreign_child["id"]]
