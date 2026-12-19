"""Tests for financial reporting queries and API endpoints."""

from __future__ import annotations

import itertools
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.features.expense import public
from core.labs.models import (
    Expense,
    ExpensePayment,
    ExpenseType,
    PaymentTransactionType,
    Room,
)
from core.users.models import User

_PATCH_APIKEY = "rest_framework_api_key.permissions.HasAPIKey.has_permission"
_ROOM_SEQ = itertools.count(1)


def _make_room(name="Testing Room"):
    n = next(_ROOM_SEQ)
    return Room.objects.create(sku=f"RM-REP-{n:04d}", name=name)


@pytest.fixture
def room(db):
    return _make_room("Testing Room")


@pytest.fixture
def room2(db):
    return _make_room("Second Room")


@pytest.fixture
def admin_user(db):
    return User.objects.create_superuser(
        username="admin_user",
        email="admin@example.com",
        password="secret",
    )


@pytest.fixture
def admin_client(admin_user):
    client = APIClient()
    client.force_authenticate(user=admin_user)
    return client


@pytest.mark.django_db
class TestFinancialReportQueries:
    def test_empty_financial_report(self):
        report = public.get_financial_report(currency="EUR")
        assert report["currency"] == "EUR"
        assert report["summary"]["total_budgeted"] == Decimal("0.00")
        assert report["summary"]["total_paid"] == Decimal("0.00")
        assert report["summary"]["total_pending"] == Decimal("0.00")
        assert report["summary"]["expense_count"] == 0
        assert public.list_financial_report_items().count() == 0

    def test_payment_status_derivation_and_kpis(self, room):
        today = timezone.now().date()

        # 1. Fully paid expense
        e1 = Expense.objects.create(
            name="Rent",
            expense_type=ExpenseType.RENT,
            amount=Decimal("1000.00"),
            currency="EUR",
            valid_from=today - timedelta(days=30),
            valid_until=today + timedelta(days=30),
            resource=room,
        )
        ExpensePayment.objects.create(
            expense=e1,
            amount=Decimal("1000.00"),
            transaction_type=PaymentTransactionType.PAYMENT,
            paid_at=today - timedelta(days=15),
        )

        # 2. Partially paid expense
        e2 = Expense.objects.create(
            name="Electricity",
            expense_type=ExpenseType.UTILITIES,
            amount=Decimal("500.00"),
            currency="EUR",
            valid_from=today - timedelta(days=20),
            valid_until=today + timedelta(days=10),
            resource=room,
        )
        ExpensePayment.objects.create(
            expense=e2,
            amount=Decimal("200.00"),
            transaction_type=PaymentTransactionType.PAYMENT,
            paid_at=today - timedelta(days=5),
        )

        # 3. Unpaid expense (not overdue)
        Expense.objects.create(
            name="Cleaning",
            expense_type=ExpenseType.MAINTENANCE,
            amount=Decimal("300.00"),
            currency="EUR",
            valid_from=today,
            valid_until=today + timedelta(days=15),
            resource=room,
        )

        # 4. Overdue expense (valid_until in past, no payment)
        Expense.objects.create(
            name="Hardware Repair",
            expense_type=ExpenseType.SERVICE_CONTRACT,
            amount=Decimal("400.00"),
            currency="EUR",
            valid_from=today - timedelta(days=60),
            valid_until=today - timedelta(days=5),
            resource=room,
        )

        # 5. Expense with payment and refund
        e5 = Expense.objects.create(
            name="Software License",
            expense_type=ExpenseType.OTHER,
            amount=Decimal("600.00"),
            currency="EUR",
            valid_from=today - timedelta(days=10),
            valid_until=today + timedelta(days=20),
            resource=room,
        )
        ExpensePayment.objects.create(
            expense=e5,
            amount=Decimal("300.00"),
            transaction_type=PaymentTransactionType.PAYMENT,
            paid_at=today - timedelta(days=8),
        )
        ExpensePayment.objects.create(
            expense=e5,
            amount=Decimal("50.00"),
            transaction_type=PaymentTransactionType.REFUND,
            paid_at=today - timedelta(days=2),
        )

        report = public.get_financial_report(currency="EUR")
        summary = report["summary"]

        assert summary["total_budgeted"] == Decimal("2800.00")
        assert summary["total_paid"] == Decimal("1450.00")  # 1000 + 200 + (300 - 50)
        assert summary["total_pending"] == Decimal("1350.00")  # 0 + 300 + 300 + 400 + 350
        assert summary["total_refunded"] == Decimal("50.00")
        assert summary["expense_count"] == 5

        statuses = dict(public.list_financial_report_items(currency="EUR").values_list("name", "payment_status"))
        assert statuses["Rent"] == "paid"
        assert statuses["Electricity"] == "partially_paid"
        assert statuses["Cleaning"] == "unpaid"
        assert statuses["Hardware Repair"] == "overdue"
        assert statuses["Software License"] == "partially_paid"

    def test_filter_by_room_and_status(self, room, room2):
        today = timezone.now().date()
        Expense.objects.create(
            name="Room 1 Expense",
            expense_type=ExpenseType.RENT,
            amount=Decimal("100.00"),
            currency="EUR",
            valid_from=today,
            resource=room,
        )
        Expense.objects.create(
            name="Room 2 Expense",
            expense_type=ExpenseType.RENT,
            amount=Decimal("200.00"),
            currency="EUR",
            valid_from=today,
            resource=room2,
        )

        r1_report = public.get_financial_report(room_id=room.id)
        assert r1_report["summary"]["expense_count"] == 1
        assert [e.name for e in public.list_financial_report_items(room_id=room.id)] == ["Room 1 Expense"]

        unpaid_report = public.get_financial_report(status="unpaid")
        assert unpaid_report["summary"]["expense_count"] == 2


@pytest.mark.django_db
class TestFinancialReportAPI:
    def test_expenses_report_endpoint(self, admin_client, room):
        today = timezone.now().date()
        Expense.objects.create(
            name="Office Supplies",
            expense_type=ExpenseType.OTHER,
            amount=Decimal("150.00"),
            currency="EUR",
            valid_from=today,
            resource=room,
        )
        response = admin_client.get("/api/labs/expenses/report")
        assert response.status_code == 200
        payload = response.json()
        assert "data" in payload
        assert payload["data"]["summary"]["budgeted"] == {"amount": "150.00", "currency": "EUR"}
        assert "items" not in payload["data"]
        items = admin_client.get("/api/labs/expenses/report/items")
        assert items.status_code == 200, items.content
        assert items.json()["meta"]["pagination"]["count"] == 1
        assert items.json()["data"][0]["name"] == "Office Supplies"

    def test_room_expenses_report_endpoint(self, admin_client, room):
        response = admin_client.get(f"/api/labs/rooms/{room.id}/expenses/report")
        assert response.status_code == 200

    def test_room_not_found_returns_404(self, admin_client):
        response = admin_client.get("/api/labs/rooms/99999/expenses/report")
        assert response.status_code == 404

    def test_unauthenticated_without_api_key_rejected(self, room):
        client = APIClient()
        with patch(_PATCH_APIKEY, return_value=False):
            response = client.get("/api/labs/expenses/report")
            assert response.status_code in (401, 403)

    def test_report_includes_license_expenses_and_keeps_by_room_room_only(self, admin_client, room):
        from core.labs.models import License
        from core.labs.models.resource.license.license import (
            LicenseCategory,
            LicenseProduct,
            LicenseType,
            LicenseVendor,
        )

        vendor = LicenseVendor.objects.create(name="Vector Report")
        product = LicenseProduct.objects.create(name="CANalyzer", vendor=vendor)
        lic_type = LicenseType.objects.create(name="Node-locked")
        category = LicenseCategory.objects.create(name="Analysis")
        lic = License.objects.create(
            sku="LIC-REP-001",
            name="CANalyzer Pro",
            vendor=vendor,
            product=product,
            type=lic_type,
            category=category,
        )

        today = timezone.now().date()
        Expense.objects.create(
            name="Room Rent",
            expense_type=ExpenseType.RENT,
            amount=Decimal("1000.00"),
            currency="EUR",
            valid_from=today,
            resource=room,
        )
        Expense.objects.create(
            name="CANalyzer Annual Fee",
            expense_type=ExpenseType.LICENSE_FEE,
            amount=Decimal("500.00"),
            currency="EUR",
            valid_from=today,
            resource=lic,
        )

        all_resp = admin_client.get("/api/labs/expenses/report")
        assert all_resp.status_code == 200, all_resp.content
        data = all_resp.json()["data"]
        assert data["summary"]["budgeted"] == {"amount": "1500.00", "currency": "EUR"}
        assert len(data["by_room"]) == 1
        assert data["by_room"][0]["room"]["id"] == room.id

        rows = admin_client.get("/api/labs/expenses/report/items").json()["data"]
        by_name = {item["name"]: item for item in rows}
        assert by_name["CANalyzer Annual Fee"]["resource_kind"] == {"value": "license", "label": "License"}
        assert by_name["CANalyzer Annual Fee"]["resource"] == {"id": lic.pk, "name": "CANalyzer Pro"}
        assert by_name["CANalyzer Annual Fee"]["room"] is None
        assert by_name["Room Rent"]["resource_kind"] == {"value": "room", "label": "Room"}
        assert by_name["Room Rent"]["room"] == {"id": room.id, "name": room.name}

        lic_resp = admin_client.get("/api/labs/expenses/report", {"resource_kind": "license", "resource_id": lic.pk})
        assert lic_resp.status_code == 200, lic_resp.content
        lic_data = lic_resp.json()["data"]
        assert lic_data["summary"]["budgeted"] == {"amount": "500.00", "currency": "EUR"}
        lic_rows = admin_client.get(
            "/api/labs/expenses/report/items", {"resource_kind": "license", "resource_id": lic.pk}
        ).json()["data"]
        assert [i["name"] for i in lic_rows] == ["CANalyzer Annual Fee"]
        assert lic_data["by_room"] == []


@pytest.mark.django_db
class TestFinancialReportFiltersAndPaging:
    """Audit E-08 (strict filters, SQL totals, paged rows) and E-23 (ADR 003 start-date window)."""

    def _expense(self, room, name, start, amount="100.00"):
        return Expense.objects.create(
            name=name,
            expense_type=ExpenseType.RENT,
            amount=Decimal(amount),
            currency="EUR",
            valid_from=start,
            resource=room,
        )

    @pytest.mark.parametrize(
        "params",
        [
            {"expense_type": "nope"},
            {"billing_period": "fortnightly"},
            {"status": "settled"},
            {"currency": "eur"},
            {"status": ""},
            {"colour": "red"},
        ],
    )
    def test_unknown_or_blank_filter_values_are_refused(self, admin_client, params):
        for url in ("/api/labs/expenses/report", "/api/labs/expenses/report/items"):
            response = admin_client.get(url, params)
            assert response.status_code == 400, (url, params, response.content)
            assert [d["field"] for d in response.json()["error"]["details"]] == list(params)

    def test_start_date_window_is_half_open(self, admin_client, room):
        self._expense(room, "November", "2026-11-30")
        self._expense(room, "December", "2026-12-01")
        self._expense(room, "January", "2027-01-01")
        response = admin_client.get(
            "/api/labs/expenses/report/items",
            {"start_date_after": "2026-12-01", "start_date_before": "2027-01-01"},
        )
        assert response.status_code == 200, response.content
        assert [row["name"] for row in response.json()["data"]] == ["December"]

    def test_legacy_inclusive_dates_still_work(self, admin_client, room):
        self._expense(room, "November", "2026-11-30")
        self._expense(room, "December", "2026-12-31")
        self._expense(room, "January", "2027-01-01")
        response = admin_client.get(
            "/api/labs/expenses/report", {"from_date": "2026-12-01", "to_date": "2026-12-31"}
        )
        assert response.status_code == 200, response.content
        assert response.json()["data"]["summary"]["expense_count"] == 1

    def test_old_and_new_name_for_one_bound_is_refused(self, admin_client):
        response = admin_client.get(
            "/api/labs/expenses/report", {"from_date": "2026-12-01", "start_date_after": "2026-12-01"}
        )
        assert response.status_code == 400
        assert response.json()["error"]["details"][0]["field"] == "from_date"

    def test_reversed_window_is_refused(self, admin_client):
        response = admin_client.get(
            "/api/labs/expenses/report", {"start_date_after": "2026-12-02", "start_date_before": "2026-12-01"}
        )
        assert response.status_code == 400
        assert response.json()["error"]["details"][0]["field"] == "start_date_before"

    def test_rows_are_paged_newest_first_and_status_filter_runs_in_sql(self, admin_client, room):
        today = timezone.now().date()
        for days in range(3):
            self._expense(room, f"E{days}", today - timedelta(days=days))
        paid = self._expense(room, "Paid", today - timedelta(days=10))
        ExpensePayment.objects.create(
            expense=paid, amount=Decimal("100.00"), transaction_type=PaymentTransactionType.PAYMENT, paid_at=today
        )
        first = admin_client.get("/api/labs/expenses/report/items", {"page_size": 2})
        assert first.status_code == 200, first.content
        assert first.json()["meta"]["pagination"]["count"] == 4
        assert [row["name"] for row in first.json()["data"]] == ["E0", "E1"]
        unpaid = admin_client.get("/api/labs/expenses/report/items", {"status": "unpaid"}).json()
        assert unpaid["meta"]["pagination"]["count"] == 3
        paid_rows = admin_client.get("/api/labs/expenses/report/items", {"status": "paid"}).json()["data"]
        assert [(r["name"], r["paid"]["amount"], r["pending"]["amount"]) for r in paid_rows] == [
            ("Paid", "100.00", "0.00")
        ]

    def test_report_query_count_does_not_grow_with_expenses(self, admin_client, room):
        def count_queries():
            from django.db import connection
            from django.test.utils import CaptureQueriesContext

            with CaptureQueriesContext(connection) as ctx:
                assert admin_client.get("/api/labs/expenses/report").status_code == 200
            return len(ctx.captured_queries)

        self._expense(room, "One", timezone.now().date())
        few = count_queries()
        for n in range(10):
            self._expense(room, f"More {n}", timezone.now().date())
        assert count_queries() == few
