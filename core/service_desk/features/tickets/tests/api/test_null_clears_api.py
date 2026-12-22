"""Admin PATCH endpoints clear optional values with null (WRT-3); the removed clear_* flags do nothing."""

import pytest

from core.service_desk.models.canned_response import CannedResponse
from core.service_desk.models.category import TicketCategory
from core.service_desk.models.priority import TicketPriority
from core.service_desk.models.team import ServiceDeskTeam

BASE = "/api/service-desk"


@pytest.fixture
def team(db, agent_user):
    team = ServiceDeskTeam.objects.create(name="Lab Ops", code="lab-ops", lead=agent_user)
    team.members.add(agent_user)
    return team


@pytest.mark.django_db
class TestNullClears:
    def test_category_default_team(self, service_desk_setup, admin_client, team):
        cat = service_desk_setup["category"]
        cat.default_team = team
        cat.save()

        kept = admin_client.patch(f"{BASE}/categories/{cat.pk}", {"description": "x"}, format="json")
        assert kept.status_code == 200 and kept.json()["data"]["default_team"]["id"] == team.pk

        res = admin_client.patch(f"{BASE}/categories/{cat.pk}", {"default_team_id": None}, format="json")
        assert res.status_code == 200
        assert res.json()["data"]["default_team"] is None
        assert TicketCategory.objects.get(pk=cat.pk).default_team_id is None

    def test_team_lead(self, service_desk_setup, admin_client, team):
        res = admin_client.patch(f"{BASE}/teams/{team.pk}", {"lead_id": None}, format="json")
        assert res.status_code == 200
        assert res.json()["data"]["lead"] is None
        assert ServiceDeskTeam.objects.get(pk=team.pk).lead_id is None

    def test_priority_targets(self, service_desk_setup, admin_client):
        pri = TicketPriority.objects.create(
            name="Urgent", rank=9, response_target_minutes=30, resolution_target_minutes=120
        )
        res = admin_client.patch(
            f"{BASE}/priorities/{pri.pk}",
            {"response_target_minutes": None, "resolution_target_minutes": None},
            format="json",
        )
        assert res.status_code == 200
        pri.refresh_from_db()
        assert pri.response_target_minutes is None and pri.resolution_target_minutes is None

    def test_canned_response_team(self, service_desk_setup, admin_client, admin_user, team):
        canned = CannedResponse.objects.create(title="Ack", body="Hi", team=team, created_by=admin_user)
        res = admin_client.patch(f"{BASE}/admin/canned-responses/{canned.pk}", {"team_id": None}, format="json")
        assert res.status_code == 200
        assert CannedResponse.objects.get(pk=canned.pk).team_id is None

    def test_canned_response_title_is_unique_without_a_team_too(self, service_desk_setup, admin_client):
        body = {"title": "Ack", "body": "Hi"}
        assert admin_client.post(f"{BASE}/admin/canned-responses", body, format="json").status_code == 201
        assert admin_client.post(f"{BASE}/admin/canned-responses", body, format="json").status_code == 409

    def test_legacy_clear_flag_is_ignored(self, service_desk_setup, admin_client, team):
        res = admin_client.patch(f"{BASE}/teams/{team.pk}", {"clear_lead": True}, format="json")
        assert res.status_code in (200, 400, 422)
        assert ServiceDeskTeam.objects.get(pk=team.pk).lead_id is not None
