"""Integration tests for canonical UID Resource Audit and global Audit Log API endpoints."""

import pytest
from rest_framework.test import APIClient

from tests.factories import BenchFactory, LabComputerFactory, UserFactory, grant_labs_role


@pytest.fixture
def auditor_client(db):
    user = UserFactory(username="auditor_bob", email="auditor_bob@example.com")
    client = APIClient()
    grant_labs_role(user, "coord")
    client.force_authenticate(user=user)
    return client, user


@pytest.mark.django_db
class TestResourceAuditAPI:
    def test_audit_by_uid_crud_lifecycle(self, auditor_client):
        client, user = auditor_client
        bench = BenchFactory(sku="BENCH-API-UID-01", name="API Bench UID 01")

        # 1. Initially empty
        res_empty = client.get(f"/api/labs/resources/uid/{bench.uid}/audits")
        assert res_empty.status_code == 200
        assert res_empty.json()["data"] == []

        # 2. Record audit by UID
        res_create = client.post(
            f"/api/labs/resources/uid/{bench.uid}/audits",
            {"result": "FAIL", "remarks": "Safety switch defective."},
            format="json",
        )
        assert res_create.status_code == 201
        data = res_create.json()["data"]
        audit_id = data["id"]
        assert data["result"]["value"] == "FAIL"
        assert data["resource"]["uid"] == str(bench.uid)
        assert data["resource"]["type"] == "bench"
        assert data["session"] is None
        assert data["auditor"]["id"] == user.id

        # 3. List shows newly created audit
        res_list = client.get(f"/api/labs/resources/uid/{bench.uid}/audits")
        assert res_list.status_code == 200
        items = res_list.json()["data"]
        assert len(items) == 1
        assert items[0]["id"] == audit_id

        # 4. Detail + Patch (including MISSING result)
        res_detail = client.get(f"/api/labs/audits/{audit_id}")
        assert res_detail.status_code == 200
        assert res_detail.json()["data"]["id"] == audit_id

        res_patch = client.patch(
            f"/api/labs/audits/{audit_id}",
            {"result": "MISSING", "remarks": "Could not locate on re-check."},
            format="json",
        )
        assert res_patch.status_code == 200
        assert res_patch.json()["data"]["result"]["value"] == "MISSING"

        # 5. Delete + 404
        res_del = client.delete(f"/api/labs/audits/{audit_id}")
        assert res_del.status_code == 204
        assert client.get(f"/api/labs/audits/{audit_id}").status_code == 404

        # 6. Unknown UID returns 404
        res_unknown = client.get("/api/labs/resources/uid/00000000-0000-0000-0000-000000000000/audits")
        assert res_unknown.status_code == 404

    def test_global_audit_list_filters(self, auditor_client):
        client, _ = auditor_client
        comp = LabComputerFactory(sku="COMP-API-GLOBAL-01")
        res = client.post(
            f"/api/labs/resources/uid/{comp.uid}/audits",
            {"result": "MISSING", "remarks": "Missing during spot check."},
            format="json",
        )
        assert res.status_code == 201

        res_all = client.get("/api/labs/audits")
        assert res_all.status_code == 200
        assert len(res_all.json()["data"]) >= 1

        res_missing = client.get("/api/labs/audits", {"result": "MISSING", "resource_type": "equipment"})
        assert res_missing.status_code == 200
        rows = res_missing.json()["data"]
        assert len(rows) >= 1
        assert all(item["result"]["value"] == "MISSING" for item in rows)

    def test_global_audit_list_audited_at_range_includes_lower_and_excludes_upper(self, auditor_client):
        client, _ = auditor_client
        instants = {
            "before": "2026-03-01T11:59:59Z",
            "at_lower": "2026-03-01T12:00:00Z",
            "inside": "2026-03-02T11:59:59Z",
            "at_upper": "2026-03-02T12:00:00Z",
        }
        ids = {}
        for index, (label, audited_at) in enumerate(instants.items()):
            comp = LabComputerFactory(sku=f"COMP-API-RANGE-{index}")
            res = client.post(
                f"/api/labs/resources/uid/{comp.uid}/audits",
                {"result": "PASS", "audited_at": audited_at},
                format="json",
            )
            assert res.status_code == 201, res.content
            ids[label] = res.json()["data"]["id"]

        res = client.get(
            "/api/labs/audits", {"audited_at_gte": "2026-03-01T12:00:00Z", "audited_at_lt": "2026-03-02T12:00:00Z"}
        )
        assert res.status_code == 200, res.content
        assert {item["id"] for item in res.json()["data"]} == {ids["at_lower"], ids["inside"]}

    def test_global_audit_list_rejects_naive_and_equal_bounds(self, auditor_client):
        client, _ = auditor_client
        naive = client.get("/api/labs/audits", {"audited_at_gte": "2026-03-01T12:00:00"})
        assert naive.status_code == 400
        assert naive.json()["error"]["details"][0]["field"] == "audited_at_gte"

        equal = client.get(
            "/api/labs/audits", {"audited_at_gte": "2026-03-01T12:00:00Z", "audited_at_lt": "2026-03-01T12:00:00Z"}
        )
        assert equal.status_code == 400
        assert equal.json()["error"]["details"] == [
            {"field": "audited_at_lt", "code": "invalid_range", "message": "Must be later than audited_at_gte."}
        ]

    @pytest.mark.parametrize("old_name", ["date" + "_from", "date" + "_to"])
    def test_global_audit_list_removed_range_names_are_unknown_query_keys(self, auditor_client, old_name):
        client, _ = auditor_client
        res = client.get("/api/labs/audits", {old_name: "2026-03-01T12:00:00Z"})
        assert res.status_code == 400
        assert res.json()["error"]["code"] == "invalid_query"
        assert res.json()["error"]["details"][0]["field"] == old_name

    def test_legacy_ambiguous_routes_are_removed(self, auditor_client):
        client, _ = auditor_client
        bench = BenchFactory(sku="BENCH-API-LEGACY-01")
        assert client.get(f"/api/labs/resources/id/{bench.id}/audits").status_code == 404
        assert client.get(f"/api/labs/resources/sku/{bench.sku}/audits").status_code == 404
