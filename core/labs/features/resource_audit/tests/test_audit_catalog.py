"""Audit catalog v2: cursor-paged offline list with hierarchy, taxonomy, owner, and latest audit."""

from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.models import (
    Bench,
    Building,
    Department,
    Equipment,
    EquipmentAssignment,
    EquipmentCategory,
    EquipmentKind,
    Group,
    License,
    LicenseAssignment,
    Room,
    RoomSlot,
    Station,
)
from core.labs.models.resource.license.license import (
    LicenseCategory,
    LicenseProduct,
    LicenseStatusRecord,
    LicenseType,
    LicenseVendor,
)
from tests.factories import UserFactory, grant_labs_role, set_condition

URL = "/api/labs/audit-catalog"


@pytest.fixture()
def client(db):
    api_client = APIClient()
    api_client.force_authenticate(user=grant_labs_role(UserFactory(), "coord"))
    return api_client


@pytest.fixture()
def resources(db):
    owner = UserFactory(username="cat_owner", display_name="Maya Patel")
    dept = Department.objects.create(name="ADAS Validation")
    grp = Group.objects.create(name="HIL Core", department=dept)
    building = Building.objects.create(name="Building 4")
    room = Room.objects.create(
        sku="CAT-R-1",
        name="Lab A102",
        building=building,
        floor="2",
        layout_rows=2,
        layout_columns=3,
        department=dept,
        group=grp,
        owner=owner,
    )
    slot = RoomSlot.objects.create(room=room, row_index=1, col_index=2, slot_code="R1C2")
    station = Station.objects.create(
        sku="CAT-S-1",
        name="Station North",
        room=room,
        slot=slot,
        department=dept,
        group=grp,
        owner=owner,
    )
    bench = Bench.objects.create(
        sku="CAT-B-1",
        name="ADAS HIL Bench 01",
        setup_location=station,
        department=dept,
        group=grp,
        owner=owner,
    )
    cat = EquipmentCategory.objects.create(name="Instrument", definition="Catalog fixture")
    kind = EquipmentKind.objects.create(category=cat, name="Oscilloscope")
    equipment = Equipment.objects.create(
        sku="CAT-E-1",
        name="Keysight Scope",
        kind=kind,
        serial_number="SN-001",
        log_label="LOG-E-1",
        department=dept,
        group=grp,
        owner=owner,
    )
    EquipmentAssignment.all_placements.create(
        equipment=equipment,
        bench=bench,
        assigned_at=timezone.now(),
    )
    license_item = License.objects.create(
        sku="CAT-L-1",
        name="MATLAB Floating",
        product=LicenseProduct.objects.create(name="MATLAB"),
        vendor=LicenseVendor.objects.create(name="MathWorks"),
        type=LicenseType.objects.create(name="Floating"),
        category=LicenseCategory.objects.create(name="Simulation"),
        identifier="SECRET-LICENSE-KEY",
        serial_number="LIC-SN-1",
        department=dept,
        group=grp,
        owner=owner,
    )
    LicenseAssignment.objects.create(license=license_item, equipment=equipment)
    return {
        "building": building,
        "room": room,
        "station": station,
        "bench": bench,
        "equipment": equipment,
        "license": license_item,
        "owner": owner,
        "department": dept,
        "group": grp,
        "category": cat,
        "kind": kind,
    }


def _all_pages(client, first_query):
    response = client.get(URL, first_query)
    assert response.status_code == 200, response.content
    pages = [response.json()]
    while pages[-1]["meta"]["pagination"]["next_cursor"]:
        response = client.get(URL, {"cursor": pages[-1]["meta"]["pagination"]["next_cursor"]})
        assert response.status_code == 200, response.content
        pages.append(response.json())
    return pages


@pytest.mark.django_db
class TestAuditCatalog:
    def test_full_download_returns_rich_v2_projection_for_all_types(self, client, resources):
        body = client.get(URL).json()

        by_type = {item["resource_type"]["value"]: item for item in body["data"]}
        assert set(by_type) == {"equipment", "bench", "station", "room", "license"}

        equipment = by_type["equipment"]
        assert equipment["id"] == resources["equipment"].id
        assert equipment["uid"] == str(resources["equipment"].uid)
        assert equipment["sku"] == "CAT-E-1"
        assert equipment["serial_number"] == "SN-001"
        assert equipment["log_label"] == "LOG-E-1"
        assert equipment["status"] == resources["equipment"].lifecycle_state
        assert equipment["condition"] == "operational"
        assert equipment["category"] == {"id": resources["category"].id, "name": "Instrument"}
        assert equipment["kind"] == {"id": resources["kind"].id, "name": "Oscilloscope"}
        assert equipment["department"] == {"id": resources["department"].id, "name": "ADAS Validation"}
        assert equipment["group"] == {"id": resources["group"].id, "name": "HIL Core"}
        assert equipment["owner"]["display_name"] == "Maya Patel"
        assert equipment["hierarchy"]["parent_uid"] == str(resources["bench"].uid)
        assert equipment["hierarchy"]["bench"]["uid"] == str(resources["bench"].uid)
        assert equipment["hierarchy"]["station"]["uid"] == str(resources["station"].uid)
        assert equipment["hierarchy"]["room"]["uid"] == str(resources["room"].uid)
        assert equipment["hierarchy"]["building"]["name"] == "Building 4"
        assert "ADAS HIL Bench 01" in equipment["location"]
        assert equipment["last_audit"] is None
        assert equipment["is_deleted"] is False

        assert by_type["bench"]["hierarchy"]["parent_uid"] == str(resources["station"].uid)
        assert by_type["station"]["hierarchy"]["parent_uid"] == str(resources["room"].uid)
        assert by_type["license"]["hierarchy"]["parent_uid"] == str(resources["equipment"].uid)
        assert by_type["license"]["serial_number"] == "LIC-SN-1"
        assert {by_type[t]["log_label"] for t in ("bench", "station", "room", "license")} == {""}

        assert body["meta"]["pagination"] == {
            "count": None,
            "page_size": 500,
            "next_cursor": None,
            "previous_cursor": None,
        }
        assert body["meta"]["sync_started_at"]

    def test_last_audit_is_projected_and_triggers_delta_sync(self, client, resources):
        since = timezone.now()
        res = client.post(
            f"/api/labs/resources/uid/{resources['equipment'].uid}/audits",
            {"result": "PASS", "remarks": "Checked"},
            format="json",
        )
        assert res.status_code == 201

        delta = client.get(URL, {"changed_at_gte": since.isoformat()}).json()["data"]
        eq_row = next(row for row in delta if row["uid"] == str(resources["equipment"].uid))
        assert eq_row["last_audit"]["result"]["value"] == "PASS"
        assert eq_row["last_audit"]["audited_at"]

    def test_license_key_is_never_returned(self, client, resources):
        response = client.get(URL)
        assert b"SECRET-LICENSE-KEY" not in response.content
        assert all("identifier" not in item for item in response.json()["data"])

    def test_cursor_pages_cover_every_row_once_across_types(self, client, resources):
        pages = _all_pages(client, {"page_size": 2})
        uids = [item["uid"] for page in pages for item in page["data"]]
        assert len(uids) == 5 == len(set(uids))
        assert all(len(page["data"]) <= 2 for page in pages)
        assert len({page["meta"]["sync_started_at"] for page in pages}) == 1

    def test_changed_at_gte_returns_changes_and_deletions_only(self, client, resources):
        since = timezone.now() + timedelta(seconds=5)
        Bench.objects.filter(pk=resources["bench"].pk).update(
            name="Renamed bench", modified=since + timedelta(seconds=1)
        )
        Room.all_objects.filter(pk=resources["room"].pk).update(deleted_at=since + timedelta(seconds=1))

        body = client.get(URL, {"changed_at_gte": since.isoformat()}).json()

        by_uid = {item["uid"]: item for item in body["data"]}
        assert str(resources["bench"].uid) in by_uid
        assert str(resources["room"].uid) in by_uid
        assert by_uid[str(resources["bench"].uid)]["name"] == "Renamed bench"
        assert by_uid[str(resources["room"].uid)]["is_deleted"] is True

    def test_changed_at_gte_includes_a_change_at_the_bound_and_excludes_one_before(self, client, resources):
        bound = timezone.now() + timedelta(seconds=5)
        Bench.objects.filter(pk=resources["bench"].pk).update(modified=bound)
        Room.objects.filter(pk=resources["room"].pk).update(modified=bound - timedelta(microseconds=1))

        uids = {item["uid"] for item in client.get(URL, {"changed_at_gte": bound.isoformat()}).json()["data"]}

        assert uids == {str(resources["bench"].uid)}

    @pytest.mark.parametrize("old_name", ["changed" + "_since"])
    def test_removed_range_name_is_an_unknown_query_key(self, client, resources, old_name):
        response = client.get(URL, {old_name: timezone.now().isoformat()})
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invalid_query"
        assert response.json()["error"]["details"][0]["field"] == old_name

    def test_full_download_excludes_deleted_rows(self, client, resources):
        Room.all_objects.filter(pk=resources["room"].pk).update(deleted_at=timezone.now())
        types = {item["resource_type"]["value"] for item in client.get(URL).json()["data"]}
        assert "room" not in types

    @pytest.mark.parametrize(
        "query",
        [
            {"cursor": "not-a-real-cursor"},
            {"page_size": 0},
            {"page_size": 1001},
            {"page": 2},
            {"unknown": "x"},
            {"changed_at_gte": "yesterday"},
            {"changed_at_gte": "2026-03-01T12:00:00"},
        ],
    )
    def test_invalid_queries_return_400(self, client, resources, query):
        assert client.get(URL, query).status_code == 400

    def test_tampered_cursor_returns_invalid_cursor(self, client, resources):
        response = client.get(URL, {"cursor": "abc:def"})
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invalid_cursor"

    def test_cursor_cannot_be_combined_with_filters(self, client, resources):
        cursor = client.get(URL, {"page_size": 1}).json()["meta"]["pagination"]["next_cursor"]
        assert client.get(URL, {"cursor": cursor, "page_size": 5}).status_code == 400

    def test_status_and_condition_delta_updates(self, client, resources):
        since = timezone.now()
        LicenseStatusRecord.objects.create(license=resources["license"], status="expired")
        set_condition(resources["equipment"], "in_maintenance")

        rows = {item["uid"]: item for item in client.get(URL, {"changed_at_gte": since.isoformat()}).json()["data"]}
        assert rows[str(resources["license"].uid)]["status"] == "expired"
        assert rows[str(resources["equipment"].uid)]["condition"] == "in_maintenance"

    def test_query_budget_is_constant_per_type(self, client, resources, django_assert_max_num_queries):
        # Auth/role checks + 5 typed queries (one per resource type).
        with django_assert_max_num_queries(10):
            assert client.get(URL).status_code == 200


@pytest.mark.django_db
@pytest.mark.parametrize("role", [None, "member"])
def test_users_without_coordinator_role_are_denied(role):
    user = UserFactory()
    if role:
        grant_labs_role(user, role)
    api_client = APIClient()
    api_client.force_authenticate(user=user)
    assert api_client.get(URL).status_code == 403
