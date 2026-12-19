"""Write safety on expenses: retried creates replay (E-05), payments and refunds stay within what is owed, an
omitted ``transaction_type`` records a payment, and bodies must be JSON (E-02)."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from django.contrib.contenttypes.models import ContentType

from core.labs.models import Expense, ExpensePayment, Room

from .test_expense_api import _admin_client, _room

pytestmark = pytest.mark.django_db


def _expense(*, amount="100.00", billing_period="one_time"):
    room = _room()
    return Expense.objects.create(
        resource_type_id=ContentType.objects.get_for_model(Room).pk,
        resource_id=room.pk,
        name="Service",
        expense_type="service_contract",
        amount=Decimal(amount),
        billing_period=billing_period,
        valid_from=date(2026, 1, 1),
    )


def _pay(client, expense, amount, kind="payment", **headers):
    body = {"total": {"amount": amount, "currency": "EUR"}, "paid_date": "2026-02-01"}
    if kind is not None:
        body["transaction_type"] = kind
    return client.post(f"/api/labs/expenses/{expense.pk}/payments", body, format="json", **headers)


def test_a_retried_payment_is_recorded_once(api_client, user):
    client = _admin_client(api_client, user)
    expense = _expense()
    key = str(uuid.uuid4())
    first = _pay(client, expense, "40.00", HTTP_IDEMPOTENCY_KEY=key)
    assert first.status_code == 201, first.content
    again = _pay(client, expense, "40.00", HTTP_IDEMPOTENCY_KEY=key)
    assert again.status_code == 201, again.content
    assert again["Idempotency-Replayed"] == "true"
    assert again.json() == first.json()
    assert ExpensePayment.objects.filter(expense=expense).count() == 1

    reused = _pay(client, expense, "41.00", HTTP_IDEMPOTENCY_KEY=key)
    assert reused.status_code == 422, reused.content
    assert reused.json()["error"]["code"] == "idempotency_key_reuse"


def test_a_retried_room_expense_create_is_recorded_once(api_client, user):
    client = _admin_client(api_client, user)
    room = _room()
    body = {
        "name": "Rent",
        "expense_type": "rent",
        "cost": {"amount": "1200.00", "currency": "EUR"},
        "billing_period": "monthly",
        "start_date": "2026-01-01",
    }
    key = str(uuid.uuid4())
    for _ in range(2):
        response = client.post(f"/api/labs/rooms/{room.pk}/expenses", body, format="json", HTTP_IDEMPOTENCY_KEY=key)
        assert response.status_code == 201, response.content
    assert Expense.objects.filter(resource_id=room.pk, name="Rent").count() == 1


def test_one_time_expense_payments_stop_at_its_amount(api_client, user):
    client = _admin_client(api_client, user)
    expense = _expense(amount="100.00")
    assert _pay(client, expense, "60.00").status_code == 201
    over = _pay(client, expense, "40.01")
    assert over.status_code == 422, over.content
    assert over.json()["error"]["code"] == "settlement_exceeds_balance"
    assert [d["code"] for d in over.json()["error"]["details"]] == ["payment_exceeds_amount_due"]
    assert _pay(client, expense, "40.00").status_code == 201


def test_refunds_stop_at_what_was_paid_even_for_recurring_expenses(api_client, user):
    client = _admin_client(api_client, user)
    expense = _expense(amount="100.00", billing_period="monthly")
    # A recurring expense is paid every period, so payments above one period's amount are allowed.
    assert _pay(client, expense, "150.00").status_code == 201
    over = _pay(client, expense, "150.01", kind="refund")
    assert over.status_code == 422, over.content
    assert [d["code"] for d in over.json()["error"]["details"]] == ["refund_exceeds_amount_paid"]
    assert _pay(client, expense, "150.00", kind="refund").status_code == 201


def test_an_omitted_transaction_type_records_a_payment(api_client, user):
    client = _admin_client(api_client, user)
    expense = _expense()
    response = _pay(client, expense, "10.00", kind=None)
    assert response.status_code == 201, response.content
    assert response.json()["data"]["transaction_type"]["value"] == "payment"


def test_a_form_body_is_refused(api_client, user):
    client = _admin_client(api_client, user)
    expense = _expense()
    response = client.post(f"/api/labs/expenses/{expense.pk}/payments", {"paid_date": "2026-02-01"})
    assert response.status_code == 415, response.content
    assert not ExpensePayment.objects.exists()
