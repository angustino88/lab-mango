"""Comprehensive tests for Scoped & Hierarchical Audit Sessions (container trees, filters, custom picks, scans, close)."""

from __future__ import annotations

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.models import (
    AuditSession,
    Bench,
    BenchGroup,
    Building,
    Department,
    Equipment,
    EquipmentAssignment,
    EquipmentCategory,
    EquipmentKind,
    EquipmentLifecycleState,
    Group,
    License,
    LicenseAssignment,
    ResourceAudit,
    Room,
    RoomSlot,
    Station,
)
from core.labs.models.resource.license.license import (
    LicenseCategory,
    LicenseProduct,
    LicenseType,
    LicenseVendor,
)
from tests.factories import UserFactory, grant_labs_role

SESSIONS_URL = "/api/labs/audit-sessions"
PREVIEW_URL = "/api/labs/audit-sessions/preview"


@pytest.fixture()
def lab_world(db):
    """Build a realistic multi-room lab hierarchy with stations, benches, equipment, and licenses."""
    coord = grant_labs_role(UserFactory(username="lead_auditor", display_name="Alex Chen"), "coord")
    other_coord = grant_labs_role(UserFactory(username="peer_auditor", display_name="Maya Patel"), "coord")

    dept_adas = Department.objects.create(name="ADAS Validation")
    grp_hil = Group.objects.create(name="HIL Core", department=dept_adas)
    dept_emc = Department.objects.create(name="EMC Lab")
    grp_meas = Group.objects.create(name="Measurement", department=dept_emc)

    building = Building.objects.create(name="Building 4")
    room_a = Room.objects.create(
        sku="RM-A102", name="Lab A102", building=building, floor="1", department=dept_adas, group=grp_hil
    )
    room_b = Room.objects.create(
        sku="RM-B204", name="Lab B204", building=building, floor="2", department=dept_emc, group=grp_meas
    )
    slot_a = RoomSlot.objects.create(room=room_a, row_index=1, col_index=1, slot_code="R1C1")
    station_a = Station.objects.create(
        sku="STN-A1", name="Station North", room=room_a, slot=slot_a, department=dept_adas, group=grp_hil
    )
    bg_radar = BenchGroup.objects.create(name="Radar")
    bench_a1 = Bench.objects.create(
        sku="BCH-A1",
        name="ADAS HIL Bench 01",
        setup_location=station_a,
        bench_group=bg_radar,
        department=dept_adas,
        group=grp_hil,
    )
    bench_a2 = Bench.objects.create(
        sku="BCH-A2",
        name="ADAS HIL Bench 02",
        setup_location=station_a,
        department=dept_adas,
        group=grp_hil,
    )

    cat_comp = EquipmentCategory.objects.create(name="Computing", definition="Compute units")
    kind_ws = EquipmentKind.objects.create(category=cat_comp, name="Workstation")
    cat_inst = EquipmentCategory.objects.create(name="Instrument", definition="Measurement instruments")
    kind_scope = EquipmentKind.objects.create(category=cat_inst, name="Oscilloscope")

    now = timezone.now()
    eq_bench1 = Equipment.objects.create(
        sku="CMP-01",
        name="PC-ADAS-01",
        kind=kind_ws,
        serial_number="SN-PC-01",
        department=dept_adas,
        group=grp_hil,
        owner=coord,
    )
    EquipmentAssignment.all_placements.create(equipment=eq_bench1, bench=bench_a1, assigned_at=now)

    eq_station = Equipment.objects.create(
        sku="PDU-01",
        name="Rack PDU",
        kind=kind_ws,
        serial_number="SN-PDU-01",
        department=dept_adas,
        group=grp_hil,
    )
    EquipmentAssignment.all_placements.create(equipment=eq_station, station=station_a, assigned_at=now)

    eq_room_b = Equipment.objects.create(
        sku="OSC-01",
        name="Keysight Scope",
        kind=kind_scope,
        serial_number="SN-OSC-01",
        department=dept_emc,
        group=grp_meas,
        owner=other_coord,
    )
    EquipmentAssignment.all_placements.create(equipment=eq_room_b, room=room_b, assigned_at=now)

    eq_retired = Equipment.objects.create(
        sku="OSC-OLD",
        name="Retired Scope",
        kind=kind_scope,
        lifecycle_state=EquipmentLifecycleState.RETIRED,
        department=dept_emc,
        group=grp_meas,
    )
    EquipmentAssignment.all_placements.create(equipment=eq_retired, bench=bench_a1, assigned_at=now)

    lic_cat = LicenseCategory.objects.create(name="Simulation")
    lic_prod = LicenseProduct.objects.create(name="MATLAB")
    lic_vendor = LicenseVendor.objects.create(name="MathWorks")
    lic_type = LicenseType.objects.create(name="Floating")
    lic_bench1 = License.objects.create(
        sku="LIC-01",
        name="MATLAB Embedded Coder",
        product=lic_prod,
        vendor=lic_vendor,
        type=lic_type,
        category=lic_cat,
        identifier="TOP-SECRET-KEY",
        seats=5,
        department=dept_adas,
        group=grp_hil,
    )
    LicenseAssignment.objects.create(license=lic_bench1, equipment=eq_bench1)

    client = APIClient()
    client.force_authenticate(user=coord)

    return {
        "client": client,
        "coord": coord,
        "other_coord": other_coord,
        "building": building,
        "room_a": room_a,
        "room_b": room_b,
        "station_a": station_a,
        "bench_a1": bench_a1,
        "bench_a2": bench_a2,
        "eq_bench1": eq_bench1,
        "eq_station": eq_station,
        "eq_room_b": eq_room_b,
        "eq_retired": eq_retired,
        "lic_bench1": lic_bench1,
        "dept_adas": dept_adas,
        "grp_hil": grp_hil,
        "dept_emc": dept_emc,
        "cat_comp": cat_comp,
        "cat_inst": cat_inst,
        "kind_scope": kind_scope,
        "bg_radar": bg_radar,
        "lic_cat": lic_cat,
    }


@pytest.mark.django_db
class TestAuditSessionHierarchyAndScopes:
    def test_bench_setup_audit_expands_bench_equipment_and_assigned_licenses(self, lab_world):
        client = lab_world["client"]
        bench = lab_world["bench_a1"]

        # Preview first
        prev = client.get(PREVIEW_URL, {"scope_kind": "container", "root_bench_id": bench.id})
        assert prev.status_code == 200, prev.content
        pdata = prev.json()["data"]
        # Includes bench_a1 + eq_bench1 + lic_bench1 (excludes eq_retired by default!)
        assert pdata["total_count"] == 3
        assert pdata["by_type"] == {"room": 0, "station": 0, "bench": 1, "equipment": 1, "license": 1}
        assert pdata["is_over_limit"] is False

        # Create session
        created = client.post(
            SESSIONS_URL,
            {"scope_kind": "container", "root_bench_id": bench.id},
            format="json",
        )
        assert created.status_code == 201, created.content
        session = created.json()["data"]
        assert session["status"]["value"] == "in_progress"
        assert session["expected_count"] == 3
        assert session["pending_count"] == 3
        assert session["is_descendants_included"] is True
        assert session["is_licenses_included"] is True
        assert "ADAS HIL Bench 01" in session["title"]

        # Verify tree parent pointers on items
        items = client.get(f"{SESSIONS_URL}/{session['id']}/items").json()["data"]
        by_uid = {item["resource_uid"]: item for item in items}
        assert by_uid[str(bench.uid)]["expected_parent_uid"] is None
        assert by_uid[str(lab_world["eq_bench1"].uid)]["expected_parent_uid"] == str(bench.uid)
        assert by_uid[str(lab_world["lic_bench1"].uid)]["expected_parent_uid"] == str(lab_world["eq_bench1"].uid)
        assert str(lab_world["eq_retired"].uid) not in by_uid

        # Preview again detects overlapping open session
        prev2 = client.get(PREVIEW_URL, {"scope_kind": "container", "root_bench_id": bench.id}).json()["data"]
        assert len(prev2["overlapping_sessions"]) == 1
        assert prev2["overlapping_sessions"][0]["id"] == session["id"]

    def test_station_and_room_and_building_expansion(self, lab_world):
        client = lab_world["client"]

        # Station North: station_a + bench_a1 + bench_a2 + eq_station + eq_bench1 + lic_bench1 = 6
        st_prev = client.get(
            PREVIEW_URL,
            {"scope_kind": "container", "root_station_id": lab_world["station_a"].id},
        ).json()["data"]
        assert st_prev["total_count"] == 6
        assert st_prev["by_type"] == {"room": 0, "station": 1, "bench": 2, "equipment": 2, "license": 1}

        # Room A102: room_a + Station North subtree = 7 (without licenses = 6)
        rm_prev = client.get(
            PREVIEW_URL,
            {
                "scope_kind": "container",
                "root_room_id": lab_world["room_a"].id,
                "include_licenses": "false",
            },
        ).json()["data"]
        assert rm_prev["total_count"] == 6
        assert rm_prev["by_type"]["license"] == 0

        # Building 4: Room A subtree (7) + Room B (room_b + eq_room_b = 2) = 9
        bld_prev = client.get(
            PREVIEW_URL,
            {"scope_kind": "container", "root_building_id": lab_world["building"].id},
        ).json()["data"]
        assert bld_prev["total_count"] == 9

    def test_category_and_group_filter_sessions(self, lab_world):
        client = lab_world["client"]

        # Equipment category = Instrument (only active OSC-01, excludes retired OSC-OLD unless include_inactive=true)
        res_active = client.get(
            PREVIEW_URL,
            {"scope_kind": "filter", "equipment_category_id": lab_world["cat_inst"].id},
        ).json()["data"]
        assert res_active["total_count"] == 1

        res_with_retired = client.get(
            PREVIEW_URL,
            {
                "scope_kind": "filter",
                "equipment_category_id": lab_world["cat_inst"].id,
                "include_inactive": "true",
            },
        ).json()["data"]
        assert res_with_retired["total_count"] == 2

        # Group = HIL Core across all 5 resource types: room_a + station_a + bench_a1 + bench_a2 + eq_bench1 + eq_station + lic_bench1 = 7
        res_grp = client.get(
            PREVIEW_URL,
            {"scope_kind": "filter", "group_id": lab_world["grp_hil"].id},
        ).json()["data"]
        assert res_grp["total_count"] == 7

    def test_custom_selected_resources_exact_and_expanded(self, lab_world):
        client = lab_world["client"]
        bench = lab_world["bench_a1"]
        osc = lab_world["eq_room_b"]

        # Exact picks only (include_descendants=False): just bench_a1 + eq_room_b = 2
        exact = client.post(
            SESSIONS_URL,
            {
                "scope_kind": "custom",
                "resource_uids": [str(bench.uid), str(osc.uid)],
                "include_descendants": False,
                "include_licenses": False,
            },
            format="json",
        )
        assert exact.status_code == 201
        assert exact.json()["data"]["expected_count"] == 2

        # Expanded selected resources (include_descendants=True): bench_a1 + eq_bench1 + lic_bench1 + eq_room_b = 4
        expanded = client.post(
            SESSIONS_URL,
            {
                "scope_kind": "custom",
                "resource_uids": [str(bench.uid), str(osc.uid)],
                "include_descendants": True,
                "include_licenses": True,
            },
            format="json",
        )
        assert expanded.status_code == 201
        assert expanded.json()["data"]["expected_count"] == 4


@pytest.mark.django_db
class TestAuditSessionScanCompleteCancelAndIdempotency:
    def test_full_scan_unexpected_complete_and_followup_workflow(self, lab_world):
        client = lab_world["client"]
        bench = lab_world["bench_a1"]
        eq_expected = lab_world["eq_bench1"]
        lic_expected = lab_world["lic_bench1"]
        eq_unexpected = lab_world["eq_room_b"]

        # 1. Start bench setup session with Idempotency-Key (and verify replay)
        sess_res = client.post(
            SESSIONS_URL,
            {"scope_kind": "container", "root_bench_id": bench.id},
            format="json",
            HTTP_IDEMPOTENCY_KEY="sess-create-key-1",
        )
        assert sess_res.status_code == 201
        session_id = sess_res.json()["data"]["id"]

        replay_res = client.post(
            SESSIONS_URL,
            {"scope_kind": "container", "root_bench_id": bench.id},
            format="json",
            HTTP_IDEMPOTENCY_KEY="sess-create-key-1",
        )
        assert replay_res.status_code == 201
        assert replay_res.headers.get("Idempotency-Replayed") == "true"
        assert replay_res.json()["data"]["id"] == session_id

        # Mismatched body with same Idempotency-Key -> 422
        reuse_res = client.post(
            SESSIONS_URL,
            {"scope_kind": "container", "root_room_id": lab_world["room_a"].id},
            format="json",
            HTTP_IDEMPOTENCY_KEY="sess-create-key-1",
        )
        assert reuse_res.status_code == 422
        assert reuse_res.json()["error"]["code"] == "idempotency_key_reuse"

        # 2. Scan expected bench -> PASS (with Idempotency-Key + replay)
        scan1 = client.post(
            f"{SESSIONS_URL}/{session_id}/scans",
            {"resource_uid": str(bench.uid), "result": "PASS", "remarks": "Bench verified"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="scan-key-1",
        )
        assert scan1.status_code == 201, scan1.content
        s1_data = scan1.json()["data"]
        assert s1_data["item"]["membership"]["value"] == "expected"
        assert s1_data["item"]["status"]["value"] == "pass"
        assert s1_data["summary"]["pass_count"] == 1
        assert s1_data["summary"]["pending_count"] == 2

        scan1_replay = client.post(
            f"{SESSIONS_URL}/{session_id}/scans",
            {"resource_uid": str(bench.uid), "result": "PASS", "remarks": "Bench verified"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="scan-key-1",
        )
        assert scan1_replay.status_code == 201
        assert scan1_replay.headers.get("Idempotency-Replayed") == "true"
        assert scan1_replay.json()["data"]["audit"]["id"] == s1_data["audit"]["id"]

        # 3. Scan expected equipment -> FAIL
        scan2 = client.post(
            f"{SESSIONS_URL}/{session_id}/scans",
            {"resource_uid": str(eq_expected.uid), "result": "FAIL", "remarks": "Damaged cable"},
            format="json",
        )
        assert scan2.status_code == 201
        assert scan2.json()["data"]["summary"]["fail_count"] == 1

        # 4. Scan out-of-scope equipment -> UNEXPECTED (and rejects MISSING on unexpected)
        bad_unexp = client.post(
            f"{SESSIONS_URL}/{session_id}/scans",
            {"resource_uid": str(eq_unexpected.uid), "result": "MISSING"},
            format="json",
        )
        assert bad_unexp.status_code == 422

        scan_unexp = client.post(
            f"{SESSIONS_URL}/{session_id}/scans",
            {"resource_uid": str(eq_unexpected.uid), "result": "PASS", "remarks": "Found sitting on Bench 01"},
            format="json",
        )
        assert scan_unexp.status_code == 201
        unexp_item = scan_unexp.json()["data"]["item"]
        assert unexp_item["membership"]["value"] == "unexpected"
        assert unexp_item["expected_location_path"] == "Lab B204"
        assert scan_unexp.json()["data"]["summary"]["unexpected_count"] == 1

        # 5. Complete session -> remaining pending license becomes MISSING + writes ResourceAudit(MISSING)
        complete_res = client.post(
            f"{SESSIONS_URL}/{session_id}/actions/complete",
            {"notes": "Sweep complete"},
            format="json",
        )
        assert complete_res.status_code == 200, complete_res.content
        done = complete_res.json()["data"]
        assert done["status"]["value"] == "completed"
        assert done["pass_count"] == 1
        assert done["fail_count"] == 1
        assert done["missing_count"] == 1
        assert done["pending_count"] == 0
        assert done["unexpected_count"] == 1
        assert done["progress_pct"] == 100

        # Verify ResourceAudit(MISSING) was written for lic_expected without altering lifecycle state
        lic_audit = ResourceAudit.objects.filter(resource_uid=lic_expected.uid, session_id=session_id).first()
        assert lic_audit is not None
        assert lic_audit.result == "MISSING"
        eq_expected.refresh_from_db()
        assert eq_expected.lifecycle_state == EquipmentLifecycleState.IN_SERVICE

        # Idempotent second complete returns 200; cancel after complete returns 409
        assert client.post(f"{SESSIONS_URL}/{session_id}/actions/complete", {}, format="json").status_code == 200
        assert client.post(f"{SESSIONS_URL}/{session_id}/actions/cancel", {}, format="json").status_code == 409

        # Scanning or editing audits inside a closed session returns 409
        closed_scan = client.post(
            f"{SESSIONS_URL}/{session_id}/scans",
            {"resource_uid": str(bench.uid), "result": "PASS"},
            format="json",
        )
        assert closed_scan.status_code == 409
        assert closed_scan.json()["error"]["code"] == "audit_session_closed"

        edit_closed = client.patch(
            f"/api/labs/audits/{s1_data['audit']['id']}",
            {"remarks": "Should fail"},
            format="json",
        )
        assert edit_closed.status_code == 409

        # 6. Follow-up session from source_session_id automatically targets FAIL + MISSING items (eq_expected + lic_expected)
        followup = client.post(
            SESSIONS_URL,
            {"scope_kind": "custom", "source_session_id": session_id, "include_descendants": False},
            format="json",
        )
        assert followup.status_code == 201
        f_data = followup.json()["data"]
        assert f_data["expected_count"] == 2
        assert f_data["source_session"]["id"] == session_id

    def test_cancel_session_preserves_recorded_audits(self, lab_world):
        client = lab_world["client"]
        created = client.post(
            SESSIONS_URL,
            {"scope_kind": "container", "root_bench_id": lab_world["bench_a1"].id},
            format="json",
        ).json()["data"]
        sid = created["id"]
        scan = client.post(
            f"{SESSIONS_URL}/{sid}/scans",
            {"resource_uid": str(lab_world["bench_a1"].uid), "result": "PASS"},
            format="json",
        )
        audit_id = scan.json()["data"]["audit"]["id"]

        cancel = client.post(f"{SESSIONS_URL}/{sid}/actions/cancel", {"notes": "Wrong room"}, format="json")
        assert cancel.status_code == 200
        assert cancel.json()["data"]["status"]["value"] == "cancelled"
        assert ResourceAudit.objects.filter(pk=audit_id).exists()
        assert AuditSession.objects.get(pk=sid).items.filter(status="pending").count() == 2

    def test_query_budgets_are_bounded(self, lab_world, django_assert_max_num_queries):
        client = lab_world["client"]
        s1 = client.post(
            SESSIONS_URL,
            {"scope_kind": "container", "root_room_id": lab_world["room_a"].id},
            format="json",
        ).json()["data"]["id"]
        client.post(
            SESSIONS_URL,
            {"scope_kind": "container", "root_bench_id": lab_world["bench_a1"].id},
            format="json",
        )
        client.post(
            SESSIONS_URL,
            {"scope_kind": "filter", "group_id": lab_world["grp_hil"].id},
            format="json",
        )

        # Auth/role + list sessions (annotated single SQL query + count)
        with django_assert_max_num_queries(8):
            assert client.get(SESSIONS_URL).status_code == 200

        with django_assert_max_num_queries(7):
            assert client.get(f"{SESSIONS_URL}/{s1}").status_code == 200

        with django_assert_max_num_queries(8):
            assert client.get(f"{SESSIONS_URL}/{s1}/items").status_code == 200


@pytest.mark.django_db
class TestAuditSessionCompletionHistory:
    def test_complete_writes_change_log_and_touches_missing_items(self, lab_world):
        from core.labs.models import ResourceChangeLog

        client = lab_world["client"]
        created = client.post(
            SESSIONS_URL,
            {"scope_kind": "container", "root_bench_id": lab_world["bench_a1"].id},
            format="json",
        ).json()["data"]
        sid = created["id"]
        session = AuditSession.objects.get(pk=sid)
        before_modified = {item.pk: item.modified for item in session.items.all()}

        done = client.post(f"{SESSIONS_URL}/{sid}/actions/complete", {}, format="json")
        assert done.status_code == 200, done.content
        assert done.json()["data"]["missing_count"] == 3

        missing_audits = list(ResourceAudit.objects.filter(session_id=sid, result="MISSING"))
        assert len(missing_audits) == 3
        for audit in missing_audits:
            log = ResourceChangeLog.objects.filter(
                resource_content_type_id=audit.resource_content_type_id,
                resource_object_id=str(audit.resource_object_id),
                field_name="audit",
                action=ResourceChangeLog.Action.CREATE,
            ).get()
            assert log.new_value["audit_id"] == audit.id
            assert log.new_value["session_id"] == sid
            assert log.new_value["result"] == "MISSING"
            assert log.creator_id == lab_world["coord"].id

        for item in session.items.all():
            assert item.status == "missing"
            assert item.modified > before_modified[item.pk]

    def test_summary_by_type_follows_hierarchy_order(self, lab_world):
        client = lab_world["client"]
        created = client.post(
            SESSIONS_URL,
            {"scope_kind": "container", "root_room_id": lab_world["room_a"].id},
            format="json",
        ).json()["data"]
        summary = client.get(f"{SESSIONS_URL}/{created['id']}/summary").json()["data"]
        types = [row["resource_type"]["value"] for row in summary["by_type"]]
        assert types == ["room", "station", "bench", "equipment", "license"]
