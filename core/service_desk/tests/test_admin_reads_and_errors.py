"""Admin-only configuration reads (audit F02) and client errors instead of server errors (F06, F07)."""

import pytest
from rest_framework.test import APIClient

ADMIN_READS = (
    "/api/service-desk/categories",
    "/api/service-desk/priorities",
    "/api/service-desk/statuses",
    "/api/service-desk/teams",
    "/api/service-desk/labels",
    "/api/service-desk/admin/transitions",
    "/api/service-desk/admin/canned-responses",
    "/api/service-desk/admin/settings",
)


@pytest.mark.django_db
class TestAdminReadsAreAdminOnly:
    @pytest.mark.parametrize("path", ADMIN_READS)
    def test_requester_and_agent_are_refused(self, service_desk_setup, requester_client, agent_client, path):
        assert requester_client.get(path).status_code == 403
        assert agent_client.get(path).status_code == 403

    @pytest.mark.parametrize("path", ADMIN_READS)
    def test_anonymous_is_refused(self, service_desk_setup, path):
        assert APIClient().get(path).status_code in (401, 403)

    @pytest.mark.parametrize("path", ADMIN_READS)
    def test_admin_reads(self, service_desk_setup, admin_client, path):
        assert admin_client.get(path).status_code == 200

    def test_option_lists_stay_open_to_requesters(self, service_desk_setup, requester_client):
        for path in ("categories", "priorities", "statuses", "teams"):
            assert requester_client.get(f"/api/service-desk/{path}/options").status_code == 200
        # Labels are a large lookup and need a search (OPT-11, audit F25).
        assert requester_client.get("/api/service-desk/labels/options", {"q": "a"}).status_code == 200


@pytest.mark.django_db
class TestWatcherRemovalInput:
    def _ticket(self, client, setup):
        res = client.post(
            "/api/service-desk/tickets",
            {"subject": "Watchers", "description": "Desc", "category_id": setup["category"].id},
            format="json",
        )
        assert res.status_code == 201
        return res.json()["data"]["key"]

    def test_non_numeric_user_id_is_a_validation_error(self, service_desk_setup, agent_client):
        key = self._ticket(agent_client, service_desk_setup)
        for res in (
            agent_client.delete(f"/api/service-desk/tickets/{key}/watchers?user_id=abc"),
            agent_client.delete(f"/api/service-desk/tickets/{key}/watchers", {"user_id": "abc"}, format="json"),
        ):
            assert res.status_code in (400, 422), res.content
            body = res.json()
            assert body["error"]["code"] == "validation_failed"
            assert [d["field"] for d in body["error"]["details"]] == ["user_id"]

    def test_valid_removals_still_work(self, service_desk_setup, requester_client, agent_client, requester_user):
        key = self._ticket(requester_client, service_desk_setup)
        assert agent_client.post(
            f"/api/service-desk/tickets/{key}/watchers", {"user_id": requester_user.pk}, format="json"
        ).status_code in (200, 201)
        res = agent_client.delete(f"/api/service-desk/tickets/{key}/watchers?user_id={requester_user.pk}")
        assert res.status_code == 204
        assert requester_client.post(f"/api/service-desk/tickets/{key}/watchers", {}, format="json").status_code in (
            200,
            201,
        )
        assert requester_client.delete(f"/api/service-desk/tickets/{key}/watchers").status_code == 204


def _assert_already_exists(res, field):
    assert res.status_code == 409, res.content
    error = res.json()["error"]
    assert error["code"] == "already_exists"
    assert [d["field"] for d in error["details"]] == [field]


@pytest.mark.django_db
class TestDuplicateCatalogNames:
    """Each case hits the database constraint, not an earlier check, so it would be a 500 without the mapping."""

    def test_duplicate_creates(self, service_desk_setup, admin_client):
        cases = [
            ("/api/service-desk/categories", {"name": "General Hardware"}, "name"),
            ("/api/service-desk/priorities", {"name": "Low", "rank": 9}, "name"),
            ("/api/service-desk/statuses", {"name": "Open", "system_state": "open"}, "name"),
            (
                "/api/service-desk/admin/transitions",
                {
                    "from_status_id": service_desk_setup["status_open"].id,
                    "to_status_id": service_desk_setup["status_active"].id,
                },
                "to_status_id",
            ),
        ]
        assert admin_client.post("/api/service-desk/teams", {"name": "Ops"}, format="json").status_code == 201
        cases.append(("/api/service-desk/teams", {"name": "Ops", "code": "other"}, "name"))
        cases.append(("/api/service-desk/teams", {"name": "Other", "code": "ops"}, "code"))
        team_id = admin_client.get("/api/service-desk/teams").json()["data"][0]["id"]
        first = admin_client.post(
            "/api/service-desk/admin/canned-responses",
            {"title": "Ack", "body": "Hi", "team_id": team_id},
            format="json",
        )
        assert first.status_code == 201
        # The constraint is per team, and Postgres treats a missing team as distinct, so both use one team.
        cases.append(
            (
                "/api/service-desk/admin/canned-responses",
                {"title": "Ack", "body": "Again", "team_id": team_id},
                "title",
            )
        )

        for path, body, field in cases:
            _assert_already_exists(admin_client.post(path, body, format="json"), field)

    def test_duplicate_renames(self, service_desk_setup, admin_client):
        other_category = admin_client.post("/api/service-desk/categories", {"name": "Software"}, format="json")
        assert other_category.status_code == 201
        team_a = admin_client.post("/api/service-desk/teams", {"name": "Team A"}, format="json").json()["data"]
        admin_client.post("/api/service-desk/teams", {"name": "Team B"}, format="json")
        canned = admin_client.post(
            "/api/service-desk/admin/canned-responses",
            {"title": "One", "body": "x", "team_id": team_a["id"]},
            format="json",
        )
        admin_client.post(
            "/api/service-desk/admin/canned-responses",
            {"title": "Two", "body": "x", "team_id": team_a["id"]},
            format="json",
        )

        cases = [
            (f"/api/service-desk/categories/{other_category.json()['data']['id']}", {"name": "General Hardware"}),
            (f"/api/service-desk/priorities/{service_desk_setup['priority_low'].id}", {"name": "Medium"}),
            (f"/api/service-desk/statuses/{service_desk_setup['status_active'].id}", {"name": "Open"}),
            (f"/api/service-desk/teams/{team_a['id']}", {"name": "Team B"}),
            (f"/api/service-desk/admin/canned-responses/{canned.json()['data']['id']}", {"title": "Two"}),
        ]
        for path, body in cases:
            _assert_already_exists(admin_client.patch(path, body, format="json"), next(iter(body)))
