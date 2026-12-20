"""Admin-only configuration reads (audit F02) and a client error instead of a server error (F06)."""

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
        for path in ("categories", "priorities", "statuses", "teams", "labels"):
            assert requester_client.get(f"/api/service-desk/{path}/options").status_code == 200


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
