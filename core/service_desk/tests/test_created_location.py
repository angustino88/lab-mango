"""Ticket, linked-resource and watcher creates answer 201 with a Location that resolves (HTTP-4, audit F11)."""

from urllib.parse import urlsplit

import pytest

from tests.factories import BenchFactory


def _resolves(client, res):
    assert res.status_code == 201, res.content
    path = urlsplit(res["Location"]).path
    assert client.get(path).status_code == 200, path
    return path


@pytest.mark.django_db
class TestCreatedLocation:
    def test_ticket_and_its_children(self, service_desk_setup, requester_client, agent_client, requester_user):
        res = requester_client.post(
            "/api/service-desk/tickets",
            {"subject": "Location", "description": "Desc", "category_id": service_desk_setup["category"].id},
            format="json",
        )
        key = res.json()["data"]["key"]
        assert _resolves(requester_client, res) == f"/api/service-desk/tickets/{key}"

        bench = BenchFactory(sku="BENCH-LOC-01", name="Location Bench")
        res = requester_client.post(
            f"/api/service-desk/tickets/{key}/resources",
            {"resource_type": "bench", "resource_id": str(bench.id)},
            format="json",
        )
        assert _resolves(requester_client, res) == f"/api/service-desk/tickets/{key}"

        res = agent_client.post(
            f"/api/service-desk/tickets/{key}/watchers", {"user_id": requester_user.pk}, format="json"
        )
        assert _resolves(agent_client, res) == f"/api/service-desk/tickets/{key}"
