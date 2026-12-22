"""API tests for the helpdesk additions (visibility scoping, watchers, links, CSAT, teams, stats)."""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.service_desk.models.ticket import Ticket


def _create(client, setup, **extra):
    res = client.post(
        "/api/service-desk/tickets",
        {
            "subject": "API helpdesk ticket",
            "description": "Desc",
            "category_id": setup["category"].id,
            "priority_id": setup["priority_med"].id,
            **extra,
        },
        format="json",
    )
    assert res.status_code == 201, res.content
    return res.json()["data"]


@pytest.mark.django_db
class TestTicketScopingAPI:
    def test_requester_cannot_list_or_read_foreign_tickets(self, service_desk_setup, requester_client, agent_client):
        foreign = _create(agent_client, service_desk_setup)  # created by the agent for themselves
        listing = requester_client.get("/api/service-desk/tickets").json()["data"]
        assert all(t["key"] != foreign["key"] for t in listing)
        assert requester_client.get(f"/api/service-desk/tickets/{foreign['key']}").status_code == 404
        assert requester_client.get(f"/api/service-desk/tickets/{foreign['key']}/comments").status_code == 404
        assert requester_client.get(f"/api/service-desk/tickets/{foreign['key']}/activity").status_code == 404

    def test_foreign_attachment_download_is_not_found(self, service_desk_setup, requester_client, agent_client):
        from django.core.files.uploadedfile import SimpleUploadedFile

        foreign = _create(agent_client, service_desk_setup)
        up = agent_client.post(
            f"/api/service-desk/tickets/{foreign['key']}/attachments",
            {"file": SimpleUploadedFile("a.txt", b"secret", content_type="text/plain")},
            format="multipart",
        )
        att_id = up.json()["data"]["id"]
        assert requester_client.get(f"/api/service-desk/attachments/{att_id}/download").status_code == 404


@pytest.mark.django_db
class TestHelpdeskEndpoints:
    def test_create_with_new_fields_and_priority_derivation(self, service_desk_setup, requester_client):
        res = requester_client.post(
            "/api/service-desk/tickets",
            {
                "subject": "Scope dead",
                "description": "Desc",
                "category_id": service_desk_setup["category"].id,
                "ticket_type": "incident",
                "impact": "1",
                "urgency": "2",
                "external_reference": "VENDOR-9",
            },
            format="json",
        )
        assert res.status_code == 201
        data = res.json()["data"]
        assert data["ticket_type"]["value"] == "incident" and data["external_reference"] == "VENDOR-9"
        assert data["sla"]["state"]["value"] in {"none", "ok"}

    def test_watch_link_and_csat_flow(self, service_desk_setup, requester_client, agent_client, agent_user):
        a = _create(requester_client, service_desk_setup)
        b = _create(requester_client, service_desk_setup)

        assert (
            requester_client.post(f"/api/service-desk/tickets/{a['key']}/watchers", {}, format="json").status_code
            == 201
        )
        detail = requester_client.get(f"/api/service-desk/tickets/{a['key']}").json()["data"]
        assert detail["is_watching"] is True

        res = agent_client.post(
            f"/api/service-desk/tickets/{a['key']}/links",
            {"target_key": b["key"], "link_type": "blocks"},
            format="json",
        )
        assert res.status_code == 201
        dup = agent_client.post(
            f"/api/service-desk/tickets/{a['key']}/links",
            {"target_key": b["key"], "link_type": "blocks"},
            format="json",
        )
        assert dup.status_code == 409
        denied = requester_client.post(
            f"/api/service-desk/tickets/{a['key']}/links",
            {"target_key": b["key"], "link_type": "relates_to"},
            format="json",
        )
        assert denied.status_code == 403

        # CSAT is refused until resolved
        early = requester_client.post(
            f"/api/service-desk/tickets/{a['key']}/actions/submit-csat", {"score": 5}, format="json"
        )
        assert early.status_code == 422

    def test_stats_and_canned_responses_are_agent_only(self, service_desk_setup, requester_client, agent_client):
        assert requester_client.get("/api/service-desk/tickets/stats").status_code == 403
        res = agent_client.get("/api/service-desk/tickets/stats")
        assert res.status_code == 200 and "open_total" in res.json()["data"]
        assert requester_client.get("/api/service-desk/canned-responses").status_code == 403
        assert agent_client.get("/api/service-desk/canned-responses").status_code == 200

    def test_admin_team_label_canned_response_crud(
        self, service_desk_setup, requester_client, admin_client, agent_user
    ):
        assert requester_client.post("/api/service-desk/teams", {"name": "X"}, format="json").status_code == 403
        team = admin_client.post(
            "/api/service-desk/teams",
            {"name": "CAN Tooling", "member_ids": [agent_user.pk]},
            format="json",
        )
        assert team.status_code == 201
        team_id = team.json()["data"]["id"]
        assert admin_client.get("/api/service-desk/teams/options").json()["data"][0]["name"] == "CAN Tooling"

        label = admin_client.post("/api/service-desk/labels", {"name": "Calibration"}, format="json")
        assert label.status_code == 201 and label.json()["data"]["name"] == "calibration"

        canned = admin_client.post(
            "/api/service-desk/admin/canned-responses",
            {"title": "Ack", "body": "Hi {{requester_name}}, we are on {{ticket_key}}."},
            format="json",
        )
        assert canned.status_code == 201
        assert admin_client.delete(f"/api/service-desk/teams/{team_id}").status_code == 204

    def test_priority_sla_targets_validated(self, service_desk_setup, admin_client):
        bad = admin_client.post(
            "/api/service-desk/priorities",
            {"name": "Bad", "rank": 9, "response_target_minutes": 100, "resolution_target_minutes": 50},
            format="json",
        )
        assert bad.status_code == 422
        ok = admin_client.post(
            "/api/service-desk/priorities",
            {"name": "SLA", "rank": 8, "response_target_minutes": 15, "resolution_target_minutes": 120},
            format="json",
        )
        assert ok.status_code == 201


@pytest.mark.django_db
class TestTicketLinkStatus:
    """A ticket link carries the linked ticket's status, so a client can show it without another request."""

    def test_link_shows_the_other_tickets_status_in_both_directions(self, service_desk_setup, agent_client):
        a = _create(agent_client, service_desk_setup)
        b = _create(agent_client, service_desk_setup)
        Ticket.objects.filter(key=b["key"]).update(status=service_desk_setup["status_active"])

        created = agent_client.post(
            f"/api/service-desk/tickets/{a['key']}/links",
            {"target_key": b["key"], "link_type": "blocks"},
            format="json",
        )
        assert created.status_code == 201, created.content
        active = service_desk_setup["status_active"]
        expected_b = {"id": active.id, "name": "In Progress"}
        assert created.json()["data"]["ticket_status"] == expected_b
        assert created.json()["data"]["ticket_system_state"] == {"value": "active", "label": "Active"}

        from_a = agent_client.get(f"/api/service-desk/tickets/{a['key']}").json()["data"]["ticket_links"]
        assert [(link["direction"], link["ticket_status"]) for link in from_a] == [("outgoing", expected_b)]

        opened = service_desk_setup["status_open"]
        for path in (f"/api/service-desk/tickets/{b['key']}", f"/api/service-desk/tickets/{b['key']}/links"):
            body = agent_client.get(path).json()["data"]
            links = body["ticket_links"] if "ticket_links" in body else body
            assert [
                (link["direction"], link["ticket_status"], link["ticket_system_state"]["value"]) for link in links
            ] == [("incoming", {"id": opened.id, "name": "Open"}, "open")]

    def test_detail_query_count_does_not_grow_with_links(self, service_desk_setup, agent_client):
        a = _create(agent_client, service_desk_setup)

        def link_and_count(target_key, link_type, source_key=None):
            source = source_key or a["key"]
            res = agent_client.post(
                f"/api/service-desk/tickets/{source}/links",
                {"target_key": target_key, "link_type": link_type},
                format="json",
            )
            assert res.status_code == 201, res.content
            # Measured right after a write, so every read is a cold one.
            with CaptureQueriesContext(connection) as queries:
                detail = agent_client.get(f"/api/service-desk/tickets/{a['key']}")
            assert detail.status_code == 200
            return len(queries.captured_queries), len(detail.json()["data"]["ticket_links"])

        one = link_and_count(_create(agent_client, service_desk_setup)["key"], "blocks")
        link_and_count(_create(agent_client, service_desk_setup)["key"], "relates_to")
        other = _create(agent_client, service_desk_setup)
        many = link_and_count(a["key"], "caused_by", source_key=other["key"])
        assert one[1] == 1 and many[1] == 3
        assert many[0] == one[0], f"{one[0]} queries with one link, {many[0]} with three"
