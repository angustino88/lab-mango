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

    def test_legacy_ambiguous_routes_are_removed(self, auditor_client):
        client, _ = auditor_client
        bench = BenchFactory(sku="BENCH-API-LEGACY-01")
        assert client.get(f"/api/labs/resources/id/{bench.id}/audits").status_code == 404
        assert client.get(f"/api/labs/resources/sku/{bench.sku}/audits").status_code == 404
