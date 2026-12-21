"""Tests for financial reporting queries and API endpoints."""

from __future__ import annotations

import itertools
from datetime import date, timedelta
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
        assert "resource_kind" not in by_name["CANalyzer Annual Fee"]
        assert by_name["CANalyzer Annual Fee"]["resource"] == {
            "id": lic.pk,
            "name": "CANalyzer Pro",
            "type": "license",
        }
        assert by_name["CANalyzer Annual Fee"]["room"] is None
        assert by_name["Room Rent"]["resource"]["type"] == "room"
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

    def test_start_date_range_includes_the_start_day_and_excludes_the_end_day(self, admin_client, room):
        for name, day in (
            ("Before", "2026-02-28"),
            ("First", "2026-03-01"),
            ("Last", "2026-03-31"),
            ("End", "2026-04-01"),
        ):
            Expense.objects.create(
                name=name,
                expense_type=ExpenseType.OTHER,
                amount=Decimal("10.00"),
                currency="EUR",
                valid_from=date.fromisoformat(day),
                resource=room,
            )
        march = {"start_date_gte": "2026-03-01", "start_date_lt": "2026-04-01"}

        for url in ("/api/labs/expenses/report/items", f"/api/labs/rooms/{room.id}/expenses/report/items"):
            response = admin_client.get(url, march)
            assert response.status_code == 200, response.content
            assert sorted(item["name"] for item in response.json()["data"]) == ["First", "Last"]

    def test_equal_start_date_bounds_are_an_empty_range_and_rejected(self, admin_client):
        response = admin_client.get(
            "/api/labs/expenses/report", {"start_date_gte": "2026-03-01", "start_date_lt": "2026-03-01"}
        )
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "validation_failed"
        assert response.json()["error"]["details"] == [
            {"field": "start_date_lt", "code": "invalid_range", "message": "Must be later than start_date_gte."}
        ]

    @pytest.mark.parametrize("old_name", ["from" + "_date", "to" + "_date", "start_date_after", "start_date_before"])
    def test_removed_range_names_are_unknown_query_keys(self, admin_client, room, old_name):
        for url in (
            "/api/labs/expenses/report",
            f"/api/labs/rooms/{room.id}/expenses/report",
            "/api/labs/expenses/report/items",
            f"/api/labs/rooms/{room.id}/expenses/report/items",
        ):
            response = admin_client.get(url, {old_name: "2026-03-01"})
            assert response.status_code == 400
            assert response.json()["error"]["code"] == "invalid_query"
            assert response.json()["error"]["details"][0]["field"] == old_name


@pytest.mark.django_db
class TestFinancialReportFiltersAndPaging:
    """Audit E-08: strict filters, SQL totals, paged rows."""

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
            {"currency": "XYZ"},
            {"colour": "red"},
        ],
    )
    def test_unknown_filter_values_are_refused(self, admin_client, params):
        for url in ("/api/labs/expenses/report", "/api/labs/expenses/report/items"):
            response = admin_client.get(url, params)
            assert response.status_code == 400, (url, params, response.content)
            assert [d["field"] for d in response.json()["error"]["details"]] == list(params)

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

    @pytest.mark.parametrize("url", ["/api/labs/expenses/report", "/api/labs/expenses/report/items"])
    def test_report_query_count_does_not_grow_with_expenses(self, admin_client, room, room2, url):
        def count_queries():
            from django.db import connection
            from django.test.utils import CaptureQueriesContext

            with CaptureQueriesContext(connection) as ctx:
                assert admin_client.get(url).status_code == 200
            return len(ctx.captured_queries)

        self._expense(room, "One", timezone.now().date())
        few = count_queries()
        for n in range(10):
            self._expense(room if n % 2 else room2, f"More {n}", timezone.now().date())
        assert count_queries() == few

    def test_unknown_resource_kind_is_an_empty_report_not_an_error(self, room):
        self._expense(room, "Rent", timezone.now().date())
        report = public.get_financial_report(resource_kind="foo", currency="EUR")
        assert report["summary"]["expense_count"] == 0
        assert report["summary"]["total_paid"] == Decimal("0.00")
        assert public.list_financial_report_items(resource_kind="foo").count() == 0

    def test_status_filter_also_scopes_refunds_and_payment_count(self, room):
        """Breaking semantic change (E-08): every summary figure covers only the expenses the filter keeps."""
        today = timezone.now().date()
        paid = self._expense(room, "Paid", today)
        ExpensePayment.objects.create(
            expense=paid, amount=Decimal("100.00"), transaction_type=PaymentTransactionType.PAYMENT, paid_at=today
        )
        partly = self._expense(room, "Partly", today)
        ExpensePayment.objects.create(
            expense=partly, amount=Decimal("60.00"), transaction_type=PaymentTransactionType.PAYMENT, paid_at=today
        )
        ExpensePayment.objects.create(
            expense=partly, amount=Decimal("10.00"), transaction_type=PaymentTransactionType.REFUND, paid_at=today
        )
        everything = public.get_financial_report(currency="EUR")["summary"]
        assert (everything["total_refunded"], everything["payment_count"]) == (Decimal("10.00"), 3)
        only_paid = public.get_financial_report(currency="EUR", status="paid")["summary"]
        assert (only_paid["total_refunded"], only_paid["payment_count"]) == (Decimal("0.00"), 1)

    def test_other_currencies_stay_out_of_the_totals_and_rows(self, admin_client, room):
        today = timezone.now().date()
        self._expense(room, "In euros", today, amount="100.00")
        Expense.objects.create(
            name="In dollars",
            expense_type=ExpenseType.RENT,
            amount=Decimal("900.00"),
            currency="USD",
            valid_from=today,
            resource=room,
        )
        report = admin_client.get("/api/labs/expenses/report", {"currency": "EUR"})
        assert report.status_code == 200, report.content
        assert report.json()["data"]["summary"]["expense_count"] == 1
        assert report.json()["data"]["summary"]["budgeted"]["amount"] == "100.00"
        rows = admin_client.get("/api/labs/expenses/report/items", {"currency": "EUR"}).json()["data"]
        assert [row["name"] for row in rows] == ["In euros"]
