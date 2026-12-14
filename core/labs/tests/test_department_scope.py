"""Department scope through the Labs API (docs/proposals/department-scope-within-a-workspace.md)."""

import uuid
from datetime import date
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from rest_framework.test import APIClient

from core.labs.models import BookingApprovalStatus, Department, Expense, Room
from core.labs.models.resource.base.generic_links import resource_content_type
from core.users.models import DepartmentAssignment
from tests.factories import BenchBookingFactory, BenchFactory, UserFactory, grant_labs_role

pytestmark = pytest.mark.django_db


@pytest.fixture()
def world(settings):
    settings.LABS_DEPARTMENT_SCOPE_ENFORCED = True
    settings.MIDDLEWARE = [item for item in settings.MIDDLEWARE if not item.startswith("allauth.")]
    alpha = Department.objects.create(name="Alpha")
    beta = Department.objects.create(name="Beta")
    coordinator = grant_labs_role(UserFactory(username="coord_alpha"), "coord")
    DepartmentAssignment.objects.create(user=coordinator, department=alpha)
    return {
        "alpha": alpha,
        "beta": beta,
        "coordinator": coordinator,
        "alpha_bench": BenchFactory(department=alpha),
        "beta_bench": BenchFactory(department=beta),
    }


def _client(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def _patch_bench(user, bench, **values):
    return _client(user).patch(f"/api/labs/benches/{bench.pk}", values or {"name": "Renamed"}, format="json")


def test_coordinator_changes_benches_of_own_department_only(world):
    own = _patch_bench(world["coordinator"], world["alpha_bench"])
    other = _patch_bench(world["coordinator"], world["beta_bench"])

    assert own.status_code == 200, own.content
    assert other.status_code == 403
    assert other.json()["error"]["code"] == "department_scope"
    world["beta_bench"].refresh_from_db()
    assert world["beta_bench"].name != "Renamed"


def test_moving_a_room_to_another_department_needs_both(world):
    room = Room.objects.create(sku="SCOPE-ROOM-1", name="Alpha room", department=world["alpha"])
    client = _client(world["coordinator"])

    moved = client.patch(f"/api/labs/rooms/{room.pk}", {"department_id": world["beta"].pk}, format="json")
    renamed = client.patch(f"/api/labs/rooms/{room.pk}", {"name": "Still Alpha"}, format="json")

    assert moved.status_code == 403
    assert moved.json()["error"]["code"] == "department_scope"
    assert renamed.status_code == 200, renamed.content
    room.refresh_from_db()
    assert room.department_id == world["alpha"].pk


def test_bench_without_department_is_for_administrators(world):
    orphan = BenchFactory()
    admin = grant_labs_role(UserFactory(), "admin")

    assert _patch_bench(world["coordinator"], orphan).status_code == 403
    assert _patch_bench(admin, orphan).status_code == 200
    assert _patch_bench(admin, world["beta_bench"]).status_code == 200


def test_reads_are_not_scoped(world):
    response = _client(world["coordinator"]).get(f"/api/labs/benches/{world['beta_bench'].pk}")

    assert response.status_code == 200


def test_nothing_is_refused_while_enforcement_is_off(world, settings):
    settings.LABS_DEPARTMENT_SCOPE_ENFORCED = False

    assert _patch_bench(world["coordinator"], world["beta_bench"]).status_code == 200


def test_booking_decisions_follow_the_bench_department(world):
    requester = grant_labs_role(UserFactory(), "member")
    pending = {"approval_status": BookingApprovalStatus.PENDING, "requester": requester, "creator": requester}
    other = BenchBookingFactory(bench=world["beta_bench"], **pending)
    own = BenchBookingFactory(bench=world["alpha_bench"], **pending)
    client = _client(world["coordinator"])

    refused = client.post(
        f"/api/labs/bench-bookings/{other.pk}/actions/approve",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
    )
    approved = client.post(
        f"/api/labs/bench-bookings/{own.pk}/actions/approve",
        {},
        format="json",
        HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
    )

    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "department_scope"
    assert approved.status_code == 200, approved.content


def test_bookings_name_the_bench_department(world):
    """The frontend hides approval and edit actions with it."""
    requester = grant_labs_role(UserFactory(), "member")
    booking = BenchBookingFactory(bench=world["alpha_bench"], requester=requester, creator=requester)
    no_department = BenchBookingFactory(bench=BenchFactory(department=None), requester=requester, creator=requester)
    client = _client(world["coordinator"])

    detail = client.get(f"/api/labs/bench-bookings/{booking.pk}")
    listed = client.get("/api/labs/bench-bookings", {"page_size": 50})

    assert detail.status_code == 200, detail.content
    assert detail.json()["data"]["department"] == {"id": world["alpha"].pk, "name": "Alpha"}
    rows = {row["id"]: row for row in listed.json()["data"]}
    assert rows[booking.pk]["department"] == {"id": world["alpha"].pk, "name": "Alpha"}
    assert rows[no_department.pk]["department"] is None


def _expense(bench, name):
    return Expense.objects.create(
        resource_type=resource_content_type(bench),
        resource_id=bench.pk,
        name=name,
        expense_type="service",
        amount=Decimal("10.00"),
        valid_from=date(2026, 1, 1),
    )


def test_finance_reads_and_writes_are_limited_to_own_departments(world):
    own = _expense(world["alpha_bench"], "Alpha service")
    other = _expense(world["beta_bench"], "Beta service")
    client = _client(world["coordinator"])

    listed = client.get("/api/labs/expenses")
    hidden_payments = client.get(f"/api/labs/expenses/{other.pk}/payments")
    payment = client.post(
        f"/api/labs/expenses/{other.pk}/payments",
        {"transaction_type": "payment", "total": {"amount": "5.00", "currency": "EUR"}, "paid_date": "2026-02-01"},
        format="json",
    )

    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()["data"]] == [own.pk]
    assert hidden_payments.status_code == 404
    assert payment.status_code == 403

    admin_listed = _client(grant_labs_role(UserFactory(), "admin")).get("/api/labs/expenses")
    assert {row["id"] for row in admin_listed.json()["data"]} == {own.pk, other.pk}


def test_readiness_report_lists_gaps(world):
    BenchFactory(sku="NO-DEPT-1")
    grant_labs_role(UserFactory(username="coord_unassigned"), "coord")
    out = StringIO()

    with pytest.raises(CommandError):
        call_command("department_scope_report", "--check", stdout=out)

    text = out.getvalue()
    assert "bench: 1 (NO-DEPT-1)" in text
    assert "coord_unassigned" in text
    assert "coord_alpha" not in text
