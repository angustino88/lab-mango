"""Write safety on expenses: payments and refunds stay within what is owed, and an omitted ``transaction_type``
records a payment."""

from datetime import date
from decimal import Decimal

import pytest
from django.contrib.contenttypes.models import ContentType

from core.labs.models import Expense, Room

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


@pytest.mark.django_db(transaction=True)
def test_concurrent_payments_cannot_overpay_a_one_time_expense(user, monkeypatch):
    """The expense row lock serializes payments: without it both 60.00 payments read 0.00 paid and both pass."""
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    from django.db import close_old_connections

    from core.common.domain.money import SettlementExceedsBalance
    from core.labs.features.expense import public
    from core.labs.features.expense.application import commands as settlement_commands
    from core.labs.models import ExpensePayment

    checked = settlement_commands.check_settlement

    def slow_check(**kwargs):
        # Widen the window between reading the sums and inserting, so an unlocked read would race.
        time.sleep(0.3)
        return checked(**kwargs)

    monkeypatch.setattr(settlement_commands, "check_settlement", slow_check)
    expense = _expense(amount="100.00")
    barrier = threading.Barrier(2)

    def pay(_: int) -> str:
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            command = public.CreateExpensePaymentInput(
                expense_id=expense.pk,
                transaction_type="payment",
                amount=Decimal("60.00"),
                paid_at=date(2026, 2, 1),
                currency="EUR",
            )
            try:
                public.create_expense_payment(command, actor=user)
            except SettlementExceedsBalance:
                return "refused"
            return "recorded"
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = sorted(pool.map(pay, range(2)))

    assert outcomes == ["recorded", "refused"]
    assert ExpensePayment.objects.filter(expense=expense).count() == 1
