"""Integration tests for laboratory dashboard API views."""

import uuid
from datetime import timedelta
from pathlib import Path

import pytest
import yaml
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.models import (
    BenchBooking,
    BenchFavorite,
    BookingStatus,
    ComputingActivity,
    ComputingActivityStatus,
    ComputingProfile,
    Equipment,
    LicenseAssignment,
)
from core.labs.models.resource.equipment.assignment import EquipmentAssignment
from core.labs.models.resource.equipment.sample import SampleCustomer
from core.labs.models.resource.license.license import (
    License,
    LicenseCategory,
    LicenseProduct,
    LicenseType,
    LicenseVendor,
)
from tests.factories import (
    BenchFactory,
    BenchGroupFactory,
    ComputingEquipmentFactory,
    EquipmentCategoryFactory,
    EquipmentKindFactory,
    UserFactory,
    grant_labs_role,
    set_condition,
)


def make_bench(**kwargs):
    kwargs.setdefault("sku", f"B-{uuid.uuid4().hex[:10]}")
    kwargs.setdefault("name", f"Bench-{uuid.uuid4().hex[:6]}")
    return BenchFactory(**kwargs)


def make_bench_group(**kwargs):
    kwargs.setdefault("name", f"Group-{uuid.uuid4().hex[:6]}")
    return BenchGroupFactory(**kwargs)


def make_license(**kwargs):
    kwargs.setdefault("sku", f"LIC-{uuid.uuid4().hex[:6]}")
    kwargs.setdefault("name", f"License-{uuid.uuid4().hex[:4]}")
    if "product" not in kwargs:
        kwargs["product"] = LicenseProduct.objects.create(name=f"Product-{uuid.uuid4().hex[:6]}")
    if "vendor" not in kwargs:
        kwargs["vendor"] = LicenseVendor.objects.create(name=f"Vendor-{uuid.uuid4().hex[:6]}")
    if "type" not in kwargs:
        kwargs["type"] = LicenseType.objects.create(name=f"Type-{uuid.uuid4().hex[:6]}")
    if "category" not in kwargs:
        kwargs["category"] = LicenseCategory.objects.create(name=f"Category-{uuid.uuid4().hex[:6]}")
    return License.objects.create(**kwargs)


@pytest.fixture()
def client_and_user(db):
    user = UserFactory()
    client = APIClient()
    grant_labs_role(user, "member")
    client.force_authenticate(user=user)
    return client, user


@pytest.mark.django_db
class TestDashboardOverviewAPI:
    def test_unauthenticated_returns_401_or_403(self):
        client = APIClient()
        response = client.get("/api/labs/dashboard")
        assert response.status_code in (401, 403)

    def test_authenticated_returns_paginated_envelope(self, client_and_user):
        client, _ = client_and_user
        make_bench()
        make_bench()

        response = client.get("/api/labs/dashboard")
        assert response.status_code == 200
        body = response.json()

        assert "data" in body
        assert isinstance(body["data"], list)
        assert len(body["data"]) >= 2
        assert "meta" in body
        assert "pagination" in body["meta"]
        assert body["meta"]["pagination"]["count"] >= 2

    def test_bench_item_structure_and_fields(self, client_and_user):
        client, user = client_and_user
        group = make_bench_group(description="Robotics testbeds")
        bench = make_bench(
            bench_group=group,
            lifecycle_status="in_service",
        )
        BenchFavorite.objects.create(user=user, bench=bench)

        response = client.get(f"/api/labs/dashboard?bench_group={group.id}")
        assert response.status_code == 200
        items = response.json()["data"]
        assert len(items) == 1

        item = items[0]
        assert item["id"] == bench.id
        assert item["name"] == bench.name
        assert item["sku"] == bench.sku
        assert item["lifecycle_status"]["value"] == "in_service"
        assert item["condition"]["value"] == "operational"
        assert item["bench_group"]["id"] == group.id
        assert item["bench_group"]["name"] == group.name
        assert item["is_favorite"] is True
        assert item["current_booking"] is None
        assert item["computing"] is None
        assert item["assigned_equipment_count"] == 0

    def test_active_booking_serialized(self, client_and_user):
        client, user = client_and_user
        now = timezone.now()
        bench = make_bench()

        booking_code = f"BK-{uuid.uuid4().hex[:6]}"
        BenchBooking.objects.create(
            bench=bench,
            booking_code=booking_code,
            starts_at=now - timedelta(hours=1),
            ends_at=now + timedelta(hours=2),
            status=BookingStatus.IN_PROGRESS,
            creator=user,
        )

        response = client.get(f"/api/labs/dashboard?q={bench.sku}")
        assert response.status_code == 200
        items = response.json()["data"]
        assert len(items) >= 1
        item = next(i for i in items if i["id"] == bench.id)

        assert item["current_booking"] is not None
        assert item["current_booking"]["booking_code"] == booking_code
        assert item["current_booking"]["status"] == BookingStatus.IN_PROGRESS
        assert item["current_booking"]["user"]["id"] == user.id

    @pytest.mark.parametrize("viewer_role, sees_code", [("member", False), ("coord", True)])
    def test_booking_code_shown_only_to_creator_and_coordinators(self, client_and_user, viewer_role, sees_code):
        # D-01: the booking code is the agent login credential; other Members must not read it here.
        _, owner = client_and_user
        now = timezone.now()
        bench = make_bench()
        booking_code = f"BK-{uuid.uuid4().hex[:6]}"
        BenchBooking.objects.create(
            bench=bench,
            booking_code=booking_code,
            starts_at=now - timedelta(hours=1),
            ends_at=now + timedelta(hours=2),
            status=BookingStatus.IN_PROGRESS,
            creator=owner,
        )
        viewer = grant_labs_role(grant_labs_role(UserFactory(), "member"), viewer_role)
        client = APIClient()
        client.force_authenticate(user=viewer)

        response = client.get(f"/api/labs/dashboard?q={bench.sku}")

        assert response.status_code == 200
        item = next(i for i in response.json()["data"] if i["id"] == bench.id)
        assert item["current_booking"]["id"] is not None
        assert item["current_booking"]["booking_code"] == (booking_code if sees_code else "")
        assert booking_code not in response.content.decode() or sees_code

    def test_computing_equipment_serialized(self, client_and_user):
        client, _ = client_and_user
        now = timezone.now()
        bench = make_bench()

        comp = ComputingEquipmentFactory(
            name=f"Host-{uuid.uuid4().hex[:4]}",
            sku=f"COMP-{uuid.uuid4().hex[:8]}",
            ip_address="192.168.1.50",
            os_name="Ubuntu 22.04 LTS",
        )
        ComputingActivity.objects.create(
            computing=comp,
            status=ComputingActivityStatus.ACTIVE,
            remote_user="dev_user",
            remote_user_display_name="Developer User",
            remote_computer="LT-DEV-01",
        )
        EquipmentAssignment.objects.create(
            bench=bench,
            equipment=comp,
            assigned_at=now,
        )

        response = client.get(f"/api/labs/dashboard?q={bench.sku}")
        assert response.status_code == 200
        item = next(i for i in response.json()["data"] if i["id"] == bench.id)

        assert item["computing"] is not None
        assert item["computing"]["id"] == comp.id
        assert item["computing"]["sku"] == comp.sku
        assert item["computing"]["name"] == comp.name
        assert item["computing"]["ip_address"] == "192.168.1.50"
        assert item["computing"]["os_name"] == "Ubuntu 22.04 LTS"
        assert item["computing"]["activity_status"] == ComputingActivityStatus.ACTIVE
        assert item["computing"]["remote_user"] == "dev_user"
        assert item["computing"]["remote_user_display_name"] == "Developer User"
        assert item["computing"]["remote_computer"] == "LT-DEV-01"
        assert item["computing"]["status_started_at"] is None  # only offline and inactive have a start time
        assert item["samples"] == []
        assert item["licenses"] == []
        assert item["assigned_equipment_count"] == 1

    @pytest.mark.parametrize(
        ("status", "field"),
        [(ComputingActivityStatus.OFFLINE, "offline_at"), (ComputingActivityStatus.INACTIVE, "inactive_at")],
    )
    def test_status_started_at_reports_start_of_offline_or_inactive(self, client_and_user, status, field):
        client, _ = client_and_user
        since = timezone.now() - timedelta(hours=3)
        bench = make_bench()
        comp = ComputingEquipmentFactory()
        ComputingActivity.objects.create(computing=comp, status=status, **{field: since})
        EquipmentAssignment.objects.create(bench=bench, equipment=comp, assigned_at=timezone.now())

        listed = next(
            i for i in client.get(f"/api/labs/dashboard?q={bench.sku}").json()["data"] if i["id"] == bench.id
        )
        detail = client.get(f"/api/labs/dashboard/benches/{bench.id}").json()["data"]

        for computing in (listed["computing"], detail["computing"]):
            assert computing["activity_status"] == status
            assert computing["status_started_at"] is not None
            assert abs(timezone.datetime.fromisoformat(computing["status_started_at"]) - since) < timedelta(seconds=1)

    def test_dashboard_benches_samples_and_licenses_serialized(self, client_and_user):
        client, _ = client_and_user
        now = timezone.now()
        bench = make_bench()

        sample_cat = EquipmentCategoryFactory(name="Sample")
        sample_kind = EquipmentKindFactory(category=sample_cat, name="Sample DUT")
        customer = SampleCustomer.objects.create(name=f"Customer-{uuid.uuid4().hex[:6]}")
        sample = Equipment.objects.create(
            name="Sample Radar v2",
            sku=f"SMP-{uuid.uuid4().hex[:6]}",
            customer=customer,
            kind=sample_kind,
        )
        EquipmentAssignment.objects.create(
            bench=bench,
            equipment=sample,
            role="DUT",
            position=1,
            assigned_at=now,
        )

        comp = ComputingEquipmentFactory(name="Rig Host", sku=f"PC-{uuid.uuid4().hex[:6]}")
        EquipmentAssignment.objects.create(
            bench=bench,
            equipment=comp,
            role="Host",
            position=2,
            assigned_at=now,
        )

        lic = make_license(name="CANoe Pro 16")
        LicenseAssignment.objects.create(
            equipment=comp,
            license=lic,
            assigned_at=now,
        )

        response = client.get(f"/api/labs/dashboard?q={bench.sku}")
        assert response.status_code == 200
        item = next(i for i in response.json()["data"] if i["id"] == bench.id)

        assert item["assigned_equipment_count"] == 2
        assert len(item["samples"]) == 1
        assert item["samples"][0] == {"id": sample.id, "sku": sample.sku, "name": sample.name}

        assert len(item["licenses"]) == 1
        assert item["licenses"][0] == {"id": lic.id, "sku": lic.sku, "name": lic.name}

        assert item["computing"] is not None
        assert item["computing"]["id"] == comp.id
        assert item["computing"]["sku"] == comp.sku
        assert item["computing"]["name"] == comp.name

    def test_filter_by_bench_group(self, client_and_user):
        client, _ = client_and_user
        group_a = make_bench_group()
        group_b = make_bench_group()

        bench_a = make_bench(bench_group=group_a)
        make_bench(bench_group=group_b)

        response = client.get(f"/api/labs/dashboard?bench_group={group_a.id}")
        assert response.status_code == 200
        items = response.json()["data"]
        assert len(items) == 1
        assert items[0]["id"] == bench_a.id

    def test_filter_by_is_favorite(self, client_and_user):
        client, user = client_and_user
        fav_bench = make_bench()
        other_bench = make_bench()

        BenchFavorite.objects.create(user=user, bench=fav_bench)

        resp_fav = client.get(f"/api/labs/dashboard?is_favorite=true&q={fav_bench.sku}")
        assert resp_fav.status_code == 200
        fav_items = resp_fav.json()["data"]
        assert len(fav_items) == 1
        assert fav_items[0]["id"] == fav_bench.id

        resp_non_fav = client.get(f"/api/labs/dashboard?is_favorite=false&q={other_bench.sku}")
        assert resp_non_fav.status_code == 200
        non_fav_items = resp_non_fav.json()["data"]
        assert other_bench.id in [i["id"] for i in non_fav_items]
        assert fav_bench.id not in [i["id"] for i in non_fav_items]

    def test_filter_by_is_booked(self, client_and_user):
        client, _ = client_and_user
        now = timezone.now()
        booked = make_bench()
        free = make_bench()

        BenchBooking.objects.create(
            bench=booked,
            booking_code=f"BK-{uuid.uuid4().hex[:6]}",
            starts_at=now - timedelta(minutes=30),
            ends_at=now + timedelta(minutes=30),
            status=BookingStatus.RESERVED,
        )

        resp_booked = client.get(f"/api/labs/dashboard?is_booked=true&q={booked.sku}")
        assert resp_booked.status_code == 200
        assert [i["id"] for i in resp_booked.json()["data"]] == [booked.id]

        resp_free = client.get(f"/api/labs/dashboard?is_booked=false&q={free.sku}")
        assert resp_free.status_code == 200
        assert [i["id"] for i in resp_free.json()["data"]] == [free.id]

    def test_search_filter(self, client_and_user):
        client, _ = client_and_user
        target_name = f"Automotive CAN Bench {uuid.uuid4().hex[:6]}"
        bench_match = make_bench(name=target_name)
        other_name = f"Audio Lab {uuid.uuid4().hex[:6]}"
        make_bench(name=other_name)

        response = client.get(f"/api/labs/dashboard?q={bench_match.sku}")
        assert response.status_code == 200
        items = response.json()["data"]
        assert len(items) == 1
        assert items[0]["id"] == bench_match.id

    def test_filter_by_has_computing(self, client_and_user):
        client, _ = client_and_user
        now = timezone.now()
        bench_comp = make_bench()
        bench_plain = make_bench()

        comp = ComputingEquipmentFactory()
        EquipmentAssignment.objects.create(bench=bench_comp, equipment=comp, assigned_at=now)

        resp_with = client.get(f"/api/labs/dashboard?has_computing=true&q={bench_comp.sku}")
        assert resp_with.status_code == 200
        assert [i["id"] for i in resp_with.json()["data"]] == [bench_comp.id]

        resp_without = client.get(f"/api/labs/dashboard?has_computing=false&q={bench_plain.sku}")
        assert resp_without.status_code == 200
        assert [i["id"] for i in resp_without.json()["data"]] == [bench_plain.id]

    def test_filter_by_is_mapped(self, client_and_user):
        client, _ = client_and_user
        bench_unmapped = make_bench()
        bench_mapped = make_bench()

        from core.labs.models import Station

        station = Station.objects.create(
            name=f"Station-{uuid.uuid4().hex[:6]}",
            sku=f"ST-{uuid.uuid4().hex[:8]}",
        )
        bench_mapped.setup_location = station
        bench_mapped.save(update_fields=["setup_location"])

        resp_mapped = client.get(f"/api/labs/dashboard?is_mapped=true&q={bench_mapped.sku}")
        assert resp_mapped.status_code == 200
        assert [i["id"] for i in resp_mapped.json()["data"]] == [bench_mapped.id]

        resp_unmapped = client.get(f"/api/labs/dashboard?is_mapped=false&q={bench_unmapped.sku}")
        assert resp_unmapped.status_code == 200
        assert [i["id"] for i in resp_unmapped.json()["data"]] == [bench_unmapped.id]

    def test_unknown_query_parameter_returns_400(self, client_and_user):
        client, _ = client_and_user
        response = client.get("/api/labs/dashboard?invalid_param=123")
        assert response.status_code == 400
        body = response.json()
        assert body["error"]["code"] == "invalid_query"

    def test_query_budget_bounded(self, client_and_user, django_assert_num_queries):
        client, _ = client_and_user
        for _ in range(5):
            make_bench()
        # Warm the per-user Labs role cache (one query on the first request) before measuring.
        client.get("/api/labs/dashboard/summary")

        with django_assert_num_queries(4):
            # 1: count query for pagination
            # 2: bench list query with select_related
            # 3: prefetch active bookings
            # 4: prefetch active equipment assignments
            response = client.get("/api/labs/dashboard")
            assert response.status_code == 200
            assert len(response.json()["data"]) >= 5


@pytest.mark.django_db
class TestDashboardSummaryAPI:
    def test_unauthenticated_returns_401_or_403(self):
        client = APIClient()
        response = client.get("/api/labs/dashboard/summary")
        assert response.status_code in (401, 403)

    def test_authenticated_returns_summary_metrics(self, client_and_user):
        client, user = client_and_user
        now = timezone.now()

        bench_1 = make_bench(lifecycle_status="in_service")
        bench_2 = make_bench(lifecycle_status="in_service")

        for bench in (bench_1, bench_2):  # the summary counts only benches with computing assigned
            EquipmentAssignment.objects.create(bench=bench, equipment=ComputingEquipmentFactory(), assigned_at=now)
        BenchFavorite.objects.create(user=user, bench=bench_1)

        BenchBooking.objects.create(
            bench=bench_2,
            booking_code=f"BK-{uuid.uuid4().hex[:6]}",
            starts_at=now - timedelta(minutes=15),
            ends_at=now + timedelta(minutes=45),
            status=BookingStatus.IN_PROGRESS,
        )

        response = client.get("/api/labs/dashboard/summary")
        assert response.status_code == 200
        body = response.json()

        assert "data" in body
        data = body["data"]
        assert data["total_benches"] >= 2
        assert data["active_bookings_count"] >= 1
        assert data["favorited_benches_count"] >= 1
        assert set(data["lifecycle_distribution"]) == {"planned", "in_service", "retired"}
        assert isinstance(data["utilization_rate"], float)


@pytest.mark.django_db
class TestDashboardBenchDetailAPI:
    def test_unauthenticated_returns_401_or_403(self):
        client = APIClient()
        response = client.get("/api/labs/dashboard/benches/1")
        assert response.status_code in (401, 403)

    def test_authenticated_returns_full_bench_detail(self, client_and_user):
        client, user = client_and_user
        now = timezone.now()
        bench = make_bench(description="Detailed testing rig")

        booking_code = f"BK-{uuid.uuid4().hex[:6]}"
        BenchBooking.objects.create(
            bench=bench,
            booking_code=booking_code,
            starts_at=now + timedelta(hours=1),
            ends_at=now + timedelta(hours=3),
            status=BookingStatus.RESERVED,
            creator=user,
        )

        comp = ComputingEquipmentFactory(name="Rig PC", sku=f"PC-{uuid.uuid4().hex[:8]}")
        EquipmentAssignment.objects.create(
            bench=bench,
            equipment=comp,
            role="primary",
            position=1,
            assigned_at=now,
        )

        response = client.get(f"/api/labs/dashboard/benches/{bench.id}")
        assert response.status_code == 200
        data = response.json()["data"]

        assert data["id"] == bench.id
        assert data["name"] == bench.name
        assert data["description"] == "Detailed testing rig"
        assert len(data["equipment_by_category"]) == 1
        assert data["equipment_by_category"][0]["equipment"][0]["sku"] == comp.sku
        assert data["equipment_by_category"][0]["equipment"][0]["category"] == {
            "id": comp.kind.category_id,
            "name": comp.kind.category.name,
        }
        assert data["equipment_by_category"][0]["equipment"][0]["computing_activity"] == {
            "status": "offline",
            "last_agent_report_at": None,
            "is_stale": None,
        }
        assert data["equipment_by_category"][0]["equipment"][0]["licenses"] == []
        assert len(data["upcoming_bookings"]) == 1
        assert data["upcoming_bookings"][0]["booking_code"] == booking_code
        assert set(data["upcoming_bookings"][0]) == {"id", "booking_code", "starts_at", "ends_at", "status"}
        assert "user" not in data["upcoming_bookings"][0]
        assert data["current_booking"] is None
        assert data["computing"] == {
            "id": comp.id,
            "sku": comp.sku,
            "name": comp.name,
            "activity_status": "offline",
            "last_agent_report_at": None,
            "is_stale": None,
            "status_started_at": None,
        }

    @pytest.mark.parametrize("viewer_role, sees_code", [("member", False), ("coord", True)])
    def test_detail_hides_booking_codes_from_other_members(self, client_and_user, viewer_role, sees_code):
        # D-01: current and upcoming booking codes follow the bench-booking rule on the detail page too.
        _, owner = client_and_user
        now = timezone.now()
        bench = make_bench()
        current_code = f"BK-{uuid.uuid4().hex[:6]}"
        upcoming_code = f"BK-{uuid.uuid4().hex[:6]}"
        for code, starts_at, ends_at, status in (
            (current_code, now - timedelta(hours=1), now + timedelta(hours=1), BookingStatus.IN_PROGRESS),
            (upcoming_code, now + timedelta(hours=2), now + timedelta(hours=3), BookingStatus.RESERVED),
        ):
            BenchBooking.objects.create(
                bench=bench, booking_code=code, starts_at=starts_at, ends_at=ends_at, status=status, creator=owner
            )
        viewer = grant_labs_role(grant_labs_role(UserFactory(), "member"), viewer_role)
        client = APIClient()
        client.force_authenticate(user=viewer)

        response = client.get(f"/api/labs/dashboard/benches/{bench.id}")

        assert response.status_code == 200
        data = response.json()["data"]
        assert data["current_booking"]["booking_code"] == (current_code if sees_code else "")
        # The in-progress booking is listed among the upcoming ones too.
        expected = {current_code, upcoming_code} if sees_code else {""}
        assert {b["booking_code"] for b in data["upcoming_bookings"]} == expected
        body = response.content.decode()
        assert sees_code or (current_code not in body and upcoming_code not in body)

    def test_category_groups_include_per_equipment_licenses_and_safe_activity(self, client_and_user):
        client, user = client_and_user
        now = timezone.now()
        bench = make_bench()
        sample_category = EquipmentCategoryFactory(name="Computing")
        sample_kind = EquipmentKindFactory(category=sample_category, name="Sample DUT")
        sample = ComputingEquipmentFactory(
            name="Mapped sample host",
            sku=f"PC-{uuid.uuid4().hex[:8]}",
            kind=sample_kind,
        )
        EquipmentAssignment.objects.create(bench=bench, equipment=sample, role="DUT", position=2, assigned_at=now)
        heartbeat = now - timedelta(minutes=11)
        ComputingActivity.objects.create(
            computing=sample,
            status=ComputingActivityStatus.ACTIVE,
            last_agent_report_at=heartbeat,
        )
        lic = make_license(name="Safe dashboard license")
        LicenseAssignment.objects.create(equipment=sample, license=lic, assigned_at=now)
        current_booking = BenchBooking.objects.create(
            bench=bench,
            booking_code=f"BK-{uuid.uuid4().hex[:6]}",
            starts_at=now - timedelta(minutes=5),
            ends_at=now + timedelta(minutes=30),
            status=BookingStatus.IN_PROGRESS,
            creator=user,
        )
        future_booking = BenchBooking.objects.create(
            bench=bench,
            booking_code=f"BK-{uuid.uuid4().hex[:6]}",
            starts_at=now + timedelta(hours=1),
            ends_at=now + timedelta(hours=2),
            status=BookingStatus.RESERVED,
            creator=user,
        )

        response = client.get(f"/api/labs/dashboard/benches/{bench.pk}")
        assert response.status_code == 200
        groups = response.json()["data"]["equipment_by_category"]
        group = next(item for item in groups if item["id"] == sample_category.pk)
        item = group["equipment"][0]
        assert item["id"] == sample.pk
        assert item["role"] == "DUT"
        assert item["position"] == 2
        assert item["computing_activity"] == {
            "status": "active",
            "last_agent_report_at": heartbeat.isoformat().replace("+00:00", "Z"),
            "is_stale": True,
        }
        assert item["licenses"] == [{"id": lic.pk, "sku": lic.sku, "name": lic.name}]
        assert "remote_user" not in item["computing_activity"]
        assert "remote_ip" not in item["computing_activity"]
        data = response.json()["data"]
        assert data["computing"] == {
            "id": sample.id,
            "sku": sample.sku,
            "name": sample.name,
            "activity_status": ComputingActivityStatus.ACTIVE,
            "last_agent_report_at": heartbeat.isoformat().replace("+00:00", "Z"),
            "is_stale": True,
            "status_started_at": None,
        }
        assert not {
            "ip_address",
            "rdp_file_url",
            "remote_user",
            "remote_user_display_name",
            "remote_computer",
            "remote_ip",
        } & set(data["computing"])
        assert data["current_booking"]["id"] == current_booking.pk
        assert "user" not in data["current_booking"]
        assert [item["id"] for item in data["upcoming_bookings"]] == [current_booking.pk, future_booking.pk]
        assert all("user" not in booking for booking in data["upcoming_bookings"])

        def nested_keys(value):
            if isinstance(value, dict):
                for key, nested in value.items():
                    yield key
                    yield from nested_keys(nested)
            elif isinstance(value, list):
                for nested in value:
                    yield from nested_keys(nested)

        assert not {"user", "remote_user", "ip_address", "remote_ip", "rdp_file_url"} & set(nested_keys(data))
        schema = yaml.safe_load(Path("openapi/labs-dashboard.yml").read_text(encoding="utf-8"))
        detail_schema = schema["components"]["schemas"]["DashboardBenchDetail"]["properties"]
        booking_ref = detail_schema["current_booking"]["allOf"][0]["$ref"].rsplit("/", 1)[1]
        computing_ref = detail_schema["computing"]["allOf"][0]["$ref"].rsplit("/", 1)[1]
        assert booking_ref == "DashboardBookingDetail"
        assert computing_ref == "DashboardComputingDetail"
        assert "user" not in schema["components"]["schemas"][booking_ref]["properties"]
        assert not {
            "ip_address",
            "rdp_file_url",
            "remote_user",
            "remote_user_display_name",
            "remote_computer",
            "remote_ip",
        } & set(schema["components"]["schemas"][computing_ref]["properties"])

    def test_dashboard_list_payload_remains_unchanged(self, client_and_user):
        client, user = client_and_user
        now = timezone.now()
        bench = make_bench()
        computer = ComputingEquipmentFactory(
            name="Dashboard list host",
            sku=f"PC-{uuid.uuid4().hex[:8]}",
            ip_address="192.0.2.20",
        )
        ComputingActivity.objects.create(
            computing=computer,
            status=ComputingActivityStatus.ACTIVE,
            remote_user="synthetic_user",
            remote_user_display_name="Synthetic User",
        )
        EquipmentAssignment.objects.create(bench=bench, equipment=computer, assigned_at=now)
        BenchBooking.objects.create(
            bench=bench,
            booking_code=f"BK-{uuid.uuid4().hex[:6]}",
            starts_at=now - timedelta(minutes=1),
            ends_at=now + timedelta(minutes=20),
            status=BookingStatus.IN_PROGRESS,
            creator=user,
        )

        response = client.get(f"/api/labs/dashboard?q={bench.sku}")
        assert response.status_code == 200
        item = next(row for row in response.json()["data"] if row["id"] == bench.pk)
        assert item["computing"]["ip_address"] == "192.0.2.20"
        assert item["computing"]["remote_user"] == "synthetic_user"
        assert item["current_booking"]["user"]["id"] == user.id

    def test_nonexistent_bench_returns_404(self, client_and_user):
        client, _ = client_and_user
        response = client.get("/api/labs/dashboard/benches/999999")
        assert response.status_code == 404
        body = response.json()
        assert body["error"]["code"] == "not_found"


@pytest.mark.django_db
class TestDashboardComputerThatNeverReported:
    """A computer without an activity row reads the same in the list, the filter and the summary."""

    @staticmethod
    def _bench_with_silent_computer():
        bench, comp = make_bench(), ComputingEquipmentFactory()
        ComputingActivity.objects.filter(computing=comp).delete()
        EquipmentAssignment.objects.create(bench=bench, equipment=comp, assigned_at=timezone.now())
        return bench, comp

    @staticmethod
    def _filtered_ids(client, status):
        return [i["id"] for i in client.get(f"/api/labs/dashboard?activity_status={status}").json()["data"]]

    def test_list_filter_and_summary_all_say_offline(self, client_and_user):
        client, _ = client_and_user
        bench, _comp = self._bench_with_silent_computer()

        listed = client.get(f"/api/labs/dashboard?q={bench.sku}").json()["data"][0]
        distribution = client.get("/api/labs/dashboard/summary").json()["data"]["activity_distribution"]

        assert listed["computing"]["activity_status"] == ComputingActivityStatus.OFFLINE
        assert self._filtered_ids(client, "offline") == [bench.id]
        assert self._filtered_ids(client, "free") == []
        assert distribution == {"free": 0, "active": 0, "inactive": 0, "maintaining": 0, "offline": 1}

    def test_maintenance_still_overrides_a_silent_computer(self, client_and_user):
        client, _ = client_and_user
        bench, comp = self._bench_with_silent_computer()
        set_condition(comp, "in_maintenance")

        distribution = client.get("/api/labs/dashboard/summary").json()["data"]["activity_distribution"]

        assert self._filtered_ids(client, "maintaining") == [bench.id]
        assert self._filtered_ids(client, "offline") == []
        assert (distribution["maintaining"], distribution["offline"]) == (1, 0)

    def test_deleted_unassigned_and_non_computing_equipment_do_not_count(self, client_and_user):
        client, _ = client_and_user
        now = timezone.now()
        _bench, deleted = self._bench_with_silent_computer()
        Equipment.objects.filter(pk=deleted.pk).update(deleted_at=now)
        _bench, moved = self._bench_with_silent_computer()
        EquipmentAssignment.objects.filter(equipment=moved).update(unassigned_at=now + timedelta(minutes=1))
        other = ComputingEquipmentFactory()
        other.computing_profile.delete()
        EquipmentAssignment.objects.create(bench=make_bench(), equipment=other, assigned_at=now)
        # An activity row does not bring them back.
        for computer in (deleted, moved, other):
            ComputingActivity.objects.update_or_create(
                computing=computer, defaults={"status": ComputingActivityStatus.FREE}
            )

        distribution = client.get("/api/labs/dashboard/summary").json()["data"]["activity_distribution"]

        assert self._filtered_ids(client, "offline") == []
        assert sum(distribution.values()) == 0

    def test_a_moved_computer_counts_once_on_its_current_bench(self, client_and_user):
        client, _ = client_and_user
        now = timezone.now()
        bench, comp = self._bench_with_silent_computer()
        for days in (3, 2):
            EquipmentAssignment.objects.create(
                bench=make_bench(),
                equipment=comp,
                assigned_at=now - timedelta(days=days),
                unassigned_at=now - timedelta(days=days - 1),
            )

        distribution = client.get("/api/labs/dashboard/summary").json()["data"]["activity_distribution"]

        assert self._filtered_ids(client, "offline") == [bench.id]
        assert distribution["offline"] == 1


@pytest.mark.django_db
class TestDashboardBenchWithSeveralComputers:
    """The list and the detail show every computer; the summary counts such a bench once per status."""

    REMOTE_FIELDS = frozenset(
        {
            "ip_address",
            "os_name",
            "rdp_file_url",
            "remote_user",
            "remote_user_display_name",
            "remote_computer",
            "remote_ip",
        }
    )

    @staticmethod
    def _bench(*statuses):
        """A bench with one computer per status, placed in reverse so that only ``position`` gives the order."""
        bench, now = make_bench(), timezone.now()
        computers = []
        for position, status in reversed(list(enumerate(statuses, start=1))):
            comp = ComputingEquipmentFactory(ip_address=f"192.0.2.{position}")
            started = {f"{status}_at": now} if status in ("offline", "inactive") else {}
            ComputingActivity.objects.create(computing=comp, status=status, remote_user=f"user_{position}", **started)
            EquipmentAssignment.objects.create(bench=bench, equipment=comp, position=position, assigned_at=now)
            computers.insert(0, comp)
        return bench, computers

    @staticmethod
    def _listed(client, bench):
        return client.get(f"/api/labs/dashboard?q={bench.sku}").json()["data"][0]

    @staticmethod
    def _summary(client):
        return client.get("/api/labs/dashboard/summary").json()["data"]

    def test_list_returns_every_computer_in_position_order(self, client_and_user):
        client, _ = client_and_user
        bench, computers = self._bench("active", "offline")

        listed = self._listed(client, bench)

        assert [c["id"] for c in listed["computers"]] == [c.id for c in computers]
        assert [c["activity_status"] for c in listed["computers"]] == ["active", "offline"]
        assert [c["ip_address"] for c in listed["computers"]] == ["192.0.2.1", "192.0.2.2"]
        assert [c["remote_user"] for c in listed["computers"]] == ["user_1", "user_2"]
        assert listed["computing"] == listed["computers"][0]

    def test_detail_returns_every_computer_without_remote_access_data(self, client_and_user):
        client, _ = client_and_user
        bench, computers = self._bench("active", "offline")

        detail = client.get(f"/api/labs/dashboard/benches/{bench.id}").json()["data"]

        assert [c["id"] for c in detail["computers"]] == [c.id for c in computers]
        assert detail["computing"] == detail["computers"][0]
        for computer in detail["computers"]:
            assert not self.REMOTE_FIELDS & set(computer)

    def test_bench_without_a_computer_has_an_empty_list(self, client_and_user):
        client, _ = client_and_user
        bench = make_bench()

        listed = self._listed(client, bench)
        detail = client.get(f"/api/labs/dashboard/benches/{bench.id}").json()["data"]

        assert (listed["computers"], listed["computing"]) == ([], None)
        assert (detail["computers"], detail["computing"]) == ([], None)

    def test_removed_and_deleted_computers_are_left_out(self, client_and_user):
        client, _ = client_and_user
        now = timezone.now()
        bench, (kept, removed, deleted) = self._bench("free", "free", "free")
        EquipmentAssignment.objects.filter(equipment=removed).update(unassigned_at=now + timedelta(minutes=1))
        Equipment.objects.filter(pk=deleted.pk).update(deleted_at=now)

        detail = client.get(f"/api/labs/dashboard/benches/{bench.id}").json()["data"]
        assert [c["id"] for c in self._listed(client, bench)["computers"]] == [kept.id]
        assert [c["id"] for c in detail["computers"]] == [kept.id]

    def test_maintenance_of_one_computer_leaves_the_other_alone(self, client_and_user):
        client, _ = client_and_user
        bench, (_first, second) = self._bench("active", "free")
        set_condition(second, "in_maintenance")

        assert [c["activity_status"] for c in self._listed(client, bench)["computers"]] == ["active", "maintaining"]

    def test_summary_counts_a_bench_once_per_status_and_matches_the_filter(self, client_and_user):
        client, _ = client_and_user
        now = timezone.now()
        self._bench("free", "free")
        self._bench("free", "offline")
        _bench, (moved,) = self._bench("active")
        # Earlier benches of a computer do not count.
        EquipmentAssignment.objects.create(
            bench=make_bench(),
            equipment=moved,
            assigned_at=now - timedelta(days=2),
            unassigned_at=now - timedelta(days=1),
        )

        summary = self._summary(client)

        assert summary["total_benches"] == 3
        assert summary["bench_activity_distribution"] == {
            "free": 2,
            "active": 1,
            "inactive": 0,
            "offline": 1,
            "maintaining": 0,
        }
        assert summary["activity_distribution"] == {
            "free": 3,
            "active": 1,
            "inactive": 0,
            "offline": 1,
            "maintaining": 0,
        }
        for status, count in summary["bench_activity_distribution"].items():
            filtered = client.get(f"/api/labs/dashboard?activity_status={status}").json()["data"]
            assert len(filtered) == count, status

    def test_each_computer_has_its_own_rdp_link_on_the_list_only(self, client_and_user):
        client, _ = client_and_user
        bench, computers = self._bench("free", "free")
        for comp in computers:
            ComputingProfile.objects.filter(equipment=comp).update(rdp_file=f"rdp/{comp.sku}.rdp")

        listed = self._listed(client, bench)["computers"]
        detail = client.get(f"/api/labs/dashboard/benches/{bench.id}")

        for entry, comp in zip(listed, computers, strict=True):
            assert entry["rdp_file_url"].endswith(f"/rdp/{comp.sku}.rdp")
        assert ".rdp" not in detail.content.decode()

    def test_computers_at_the_same_position_keep_the_order_they_were_assigned(self, client_and_user):
        client, _ = client_and_user
        bench, computers = self._bench("free", "free", "free")
        EquipmentAssignment.objects.filter(bench=bench).update(position=1)
        by_assignment = list(
            EquipmentAssignment.objects.filter(bench=bench).order_by("pk").values_list("equipment_id", flat=True)
        )

        # Rewriting the first row moves it on disk, so only an explicit order still returns it first.
        EquipmentAssignment.objects.filter(equipment_id=by_assignment[0]).update(role="primary")

        detail = client.get(f"/api/labs/dashboard/benches/{bench.id}").json()["data"]
        assert by_assignment == [c.id for c in reversed(computers)]
        assert [c["id"] for c in self._listed(client, bench)["computers"]] == by_assignment
        assert [c["id"] for c in detail["computers"]] == by_assignment

    @pytest.mark.parametrize("path", ["/api/labs/dashboard/benches/{bench}", "/api/labs/dashboard/summary"])
    def test_detail_and_summary_queries_do_not_grow_with_the_computers(self, client_and_user, path):
        client, _ = client_and_user
        one, _computers = self._bench("free")
        client.get(path.format(bench=one.id))  # warm the role cache

        with CaptureQueriesContext(connection) as with_one:
            assert client.get(path.format(bench=one.id)).status_code == 200
        several, _computers = self._bench("free", "active", "offline")
        with CaptureQueriesContext(connection) as with_several:
            assert client.get(path.format(bench=several.id)).status_code == 200

        assert len(with_several) == len(with_one)

    def test_more_computers_cost_no_more_queries(self, client_and_user, django_assert_num_queries):
        client, _ = client_and_user
        for _ in range(3):
            self._bench("free", "active", "offline")
        client.get("/api/labs/dashboard/summary")  # warm the role cache

        with django_assert_num_queries(5):  # the four of the list, plus the licenses of the equipment
            assert len(client.get("/api/labs/dashboard").json()["data"]) == 3


@pytest.mark.django_db
class TestDashboardMaintenanceFollowsDowntime:
    """``maintaining`` is derived from Downtime windows, never from what an agent reported."""

    @staticmethod
    def _bench_with_computer(status=ComputingActivityStatus.FREE, **activity_fields):
        bench = make_bench()
        comp = ComputingEquipmentFactory()
        ComputingActivity.objects.create(computing=comp, status=status, **activity_fields)
        EquipmentAssignment.objects.create(bench=bench, equipment=comp, assigned_at=timezone.now())
        return bench, comp

    @staticmethod
    def _listed(client, bench):
        return next(i for i in client.get(f"/api/labs/dashboard?q={bench.sku}").json()["data"] if i["id"] == bench.id)

    def test_bench_in_maintenance_shows_maintaining_regardless_of_the_reported_status(self, client_and_user):
        client, _ = client_and_user
        bench, _comp = self._bench_with_computer(ComputingActivityStatus.ACTIVE)
        set_condition(bench, "in_maintenance")

        listed = self._listed(client, bench)
        detail = client.get(f"/api/labs/dashboard/benches/{bench.id}").json()["data"]

        assert listed["computing"]["activity_status"] == ComputingActivityStatus.MAINTAINING
        assert detail["computing"]["activity_status"] == ComputingActivityStatus.MAINTAINING
        assert detail["equipment_by_category"][0]["equipment"][0]["computing_activity"]["status"] == (
            ComputingActivityStatus.MAINTAINING
        )

    def test_computer_in_maintenance_shows_maintaining_even_while_offline(self, client_and_user):
        client, _ = client_and_user
        bench, comp = self._bench_with_computer(ComputingActivityStatus.OFFLINE, offline_at=timezone.now())
        set_condition(comp, "in_maintenance")

        computing = self._listed(client, bench)["computing"]

        assert computing["activity_status"] == ComputingActivityStatus.MAINTAINING
        assert computing["status_started_at"] is None

    def test_out_of_service_and_operational_keep_the_reported_status(self, client_and_user):
        client, _ = client_and_user
        bench, _comp = self._bench_with_computer(ComputingActivityStatus.INACTIVE, inactive_at=timezone.now())
        assert self._listed(client, bench)["computing"]["activity_status"] == ComputingActivityStatus.INACTIVE

        set_condition(bench, "out_of_service")
        assert self._listed(client, bench)["computing"]["activity_status"] == ComputingActivityStatus.INACTIVE

    def test_without_a_downtime_the_stored_status_is_shown(self, client_and_user):
        """Downtime only overrides while a maintenance window covers the computer or its bench."""
        client, _ = client_and_user
        bench, _comp = self._bench_with_computer(ComputingActivityStatus.FREE)

        assert self._listed(client, bench)["computing"]["activity_status"] == ComputingActivityStatus.FREE

    def test_summary_and_filter_count_maintenance_from_downtime(self, client_and_user):
        client, _ = client_and_user
        bench, _comp = self._bench_with_computer(ComputingActivityStatus.ACTIVE)
        set_condition(bench, "in_maintenance")

        summary = client.get("/api/labs/dashboard/summary").json()["data"]
        by_maintaining = client.get("/api/labs/dashboard?activity_status=maintaining").json()["data"]
        by_active = client.get("/api/labs/dashboard?activity_status=active").json()["data"]

        assert summary["activity_distribution"]["maintaining"] == 1
        assert summary["activity_distribution"]["active"] == 0
        assert [i["id"] for i in by_maintaining] == [bench.id]
        assert bench.id not in [i["id"] for i in by_active]
