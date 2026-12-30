"""Running costs of the demo lab (``data/finance.json``) and the payments made on them up to today."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from random import Random
from typing import Any

from tools.stubs.demo.inventory import Inventory
from tools.stubs.demo.people import People
from tools.stubs.demo.timeline import Calendar, Event, load, moment

CURRENCY = "EUR"
MONTHS = {"monthly": 1, "quarterly": 3, "annual": 12}


def add_months(day: date, months: int) -> date:
    """The first of the month ``months`` after ``day``'s month."""
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


class Finance:
    def __init__(self, calendar: Calendar, people: People, inventory: Inventory) -> None:
        self.calendar = calendar
        self.actor = people["fiona"]
        self.inventory = inventory

    def events(self) -> list[Event]:
        events = []
        for number, item in enumerate(load("finance")["expenses"], start=1):
            events += self._expense_events(item, number)
        return events

    def _expense_events(self, item: dict[str, Any], number: int) -> list[Event]:
        starts_on = (
            self.calendar.workday(item["days"])
            if "days" in item
            else add_months(self.calendar.anchor, -item["months"])
        )
        reference = f"FIN-{starts_on:%y}-{number:03d}"
        events = [Event(moment(starts_on, 11), "expenses", lambda: self._create(item, starts_on, reference))]
        due = starts_on
        while due <= self.calendar.now.date():
            paid_on = due + timedelta(days=item["pay_after_days"])
            events.append(self._payment(item, reference, due, paid_on))
            if item["period"] == "one_time":
                break
            due = add_months(due, MONTHS[item["period"]])
        if "refund" in item:
            events.append(self._refund(item, reference, starts_on + timedelta(days=item["pay_after_days"] + 12)))
        return events

    def _find(self, reference: str) -> Any | None:
        from core.labs.models import Expense

        return Expense.objects.filter(reference=reference, creator=self.actor).first()

    def _target(self, item: dict[str, Any]) -> tuple[str, int]:
        from core.labs.models import License

        if "room" in item:
            return "room", self.inventory.room(item["room"]).pk
        if "bench" in item:
            return "bench", self.inventory.benches[item["bench"]].pk
        if "license" in item:
            return "license", License.objects.get(sku=item["license"], deleted_at__isnull=True).pk
        return "equipment", self.inventory.equipment(item["unit"]).pk

    def _create(self, item: dict[str, Any], starts_on: date, reference: str) -> bool:
        from core.labs.features.expense.public import CreateExpenseInput, create_expense

        if self._find(reference) is not None:
            return False
        kind, resource_id = self._target(item)
        create_expense(
            CreateExpenseInput(
                name=item["name"],
                expense_type=item["type"],
                amount=Decimal(item["amount"]),
                valid_from=starts_on,
                resource_kind=kind,
                resource_id=resource_id,
                currency=CURRENCY,
                billing_period=item["period"],
                supplier=item["supplier"],
                reference=reference,
            ),
            actor=self.actor,
        )
        return True

    def _payment(self, item: dict[str, Any], reference: str, due: date, paid_on: date) -> Event:
        amount = Decimal(item["amount"])
        if spread := item.get("varies"):
            factor = 1 + Random(f"{reference}:{due}").uniform(-spread, spread)
            amount = (amount * Decimal(str(factor))).quantize(Decimal("0.01"))
        return self._transaction("payment", f"{reference}/{due:%Y-%m}", reference, amount, paid_on)

    def _refund(self, item: dict[str, Any], reference: str, paid_on: date) -> Event:
        return self._transaction("refund", f"{reference}/refund", reference, Decimal(item["refund"]), paid_on)

    def _transaction(self, kind: str, number: str, expense_reference: str, amount: Decimal, paid_on: date) -> Event:
        from core.labs.features.expense.public import CreateExpensePaymentInput, create_expense_payment
        from core.labs.models import ExpensePayment

        def run() -> bool:
            expense = self._find(expense_reference)
            if expense is None or ExpensePayment.objects.filter(expense=expense, reference=number).exists():
                return False
            create_expense_payment(
                CreateExpensePaymentInput(
                    expense_id=expense.pk,
                    transaction_type=kind,
                    amount=amount,
                    paid_at=paid_on,
                    reference=number,
                    notes="Credit for the returned fan kit" if kind == "refund" else "",
                ),
                actor=self.actor,
            )
            return True

        return Event(moment(paid_on, 10.5), "expense payments", run)
