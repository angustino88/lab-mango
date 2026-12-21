"""Admin API for automatic assignment settings: team strategy and cap, category delegate."""

import pytest

from core.service_desk.models.category import TicketCategory
from core.service_desk.models.team import ServiceDeskTeam

TEAMS = "/api/service-desk/teams"
CATEGORIES = "/api/service-desk/categories"


@pytest.mark.django_db
class TestTeamAssignmentSettings:
    def test_admin_creates_and_patches_strategy_and_cap(self, service_desk_setup, admin_client, agent_user):
        created = admin_client.post(
            TEAMS,
            {
                "name": "Lab Ops",
                "member_ids": [agent_user.pk],
                "assignment_strategy": "load_balanced",
                "max_open_tickets_per_member": 5,
            },
            format="json",
        )
        assert created.status_code == 201
        data = created.json()["data"]
        assert data["assignment_strategy"] == {"value": "load_balanced", "label": "Load Balanced"}
        assert data["max_open_tickets_per_member"] == 5
        team_id = data["id"]

        patched = admin_client.patch(f"{TEAMS}/{team_id}", {"assignment_strategy": "round_robin"}, format="json")
        assert patched.status_code == 200
        # Omitted key leaves the cap unchanged (WRT-3).
        assert patched.json()["data"]["max_open_tickets_per_member"] == 5

        cleared = admin_client.patch(f"{TEAMS}/{team_id}", {"max_open_tickets_per_member": None}, format="json")
        assert cleared.status_code == 200
        assert cleared.json()["data"]["max_open_tickets_per_member"] is None
        assert ServiceDeskTeam.objects.get(pk=team_id).assignment_strategy == "round_robin"

    def test_new_team_defaults_to_manual(self, service_desk_setup, admin_client):
        res = admin_client.post(TEAMS, {"name": "Quiet"}, format="json")
        assert res.status_code == 201
        assert res.json()["data"]["assignment_strategy"]["value"] == "manual"
        assert res.json()["data"]["max_open_tickets_per_member"] is None

    @pytest.mark.parametrize(
        "body",
        [
            {"name": "X", "assignment_strategy": "random"},
            {"name": "X", "max_open_tickets_per_member": 0},
        ],
    )
    def test_invalid_values_rejected(self, service_desk_setup, admin_client, body):
        res = admin_client.post(TEAMS, body, format="json")
        assert res.status_code in (400, 422)
        assert "error" in res.json()
        assert not ServiceDeskTeam.objects.filter(name="X").exists()

    def test_patch_null_strategy_is_rejected(self, service_desk_setup, admin_client):
        team_id = admin_client.post(TEAMS, {"name": "Lab Ops"}, format="json").json()["data"]["id"]
        res = admin_client.patch(f"{TEAMS}/{team_id}", {"assignment_strategy": None}, format="json")
        assert res.status_code in (400, 422)
        assert "error" in res.json()
        assert ServiceDeskTeam.objects.get(pk=team_id).assignment_strategy == "manual"

    def test_agent_cannot_change_assignment_settings(self, service_desk_setup, admin_client, agent_client):
        team_id = admin_client.post(TEAMS, {"name": "Lab Ops"}, format="json").json()["data"]["id"]
        res = agent_client.patch(f"{TEAMS}/{team_id}", {"assignment_strategy": "round_robin"}, format="json")
        assert res.status_code == 403
        assert ServiceDeskTeam.objects.get(pk=team_id).assignment_strategy == "manual"


@pytest.mark.django_db
class TestCategoryDelegate:
    def test_admin_sets_and_clears_delegate(self, service_desk_setup, admin_client, agent_user):
        cat_id = service_desk_setup["category"].id

        res = admin_client.patch(f"{CATEGORIES}/{cat_id}", {"default_assignee_id": agent_user.pk}, format="json")
        assert res.status_code == 200
        assert res.json()["data"]["default_assignee"]["id"] == agent_user.pk

        kept = admin_client.patch(f"{CATEGORIES}/{cat_id}", {"description": "x"}, format="json")
        assert kept.json()["data"]["default_assignee"]["id"] == agent_user.pk

        cleared = admin_client.patch(f"{CATEGORIES}/{cat_id}", {"default_assignee_id": None}, format="json")
        assert cleared.status_code == 200
        assert cleared.json()["data"]["default_assignee"] is None

    def test_create_with_delegate(self, service_desk_setup, admin_client, agent_user):
        res = admin_client.post(CATEGORIES, {"name": "Licenses", "default_assignee_id": agent_user.pk}, format="json")
        assert res.status_code == 201
        assert TicketCategory.objects.get(pk=res.json()["data"]["id"]).default_assignee_id == agent_user.pk

    def test_delegate_must_be_a_service_desk_agent(self, service_desk_setup, admin_client, requester_user):
        cat_id = service_desk_setup["category"].id
        res = admin_client.patch(f"{CATEGORIES}/{cat_id}", {"default_assignee_id": requester_user.pk}, format="json")
        assert res.status_code in (400, 422)
        assert "error" in res.json()
        assert TicketCategory.objects.get(pk=cat_id).default_assignee_id is None

    def test_unknown_delegate_is_not_found(self, service_desk_setup, admin_client):
        cat_id = service_desk_setup["category"].id
        res = admin_client.patch(f"{CATEGORIES}/{cat_id}", {"default_assignee_id": 999999}, format="json")
        assert res.status_code == 404
        assert res.json()["error"]["code"] == "not_found"

    def test_category_list_query_count_does_not_grow_with_delegates(self, service_desk_setup, admin_client):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from core.service_desk.tests.conftest import _grant_labs_role
        from tests.factories import UserFactory

        def add_categories(start: int, count: int) -> None:
            for n in range(start, start + count):
                delegate = UserFactory(username=f"delegate{n}")
                _grant_labs_role(delegate, "coord", 410001)
                TicketCategory.objects.create(name=f"C{n}", default_assignee=delegate)

        def list_queries() -> int:
            with CaptureQueriesContext(connection) as ctx:
                assert admin_client.get(CATEGORIES).status_code == 200
            return len(ctx.captured_queries)

        add_categories(0, 2)
        list_queries()  # the admin-only read check caches the caller's permissions on the first request
        few = list_queries()
        add_categories(2, 4)
        assert list_queries() == few
