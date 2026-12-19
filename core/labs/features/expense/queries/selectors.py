"""Read-only expense collection and financial reporting queries."""
from __future__ import annotations

from datetime import date as Date
from decimal import Decimal

from django.db.models import (
    Case,
    CharField,
    Count,
    DecimalField,
    F,
    IntegerField,
    OuterRef,
    QuerySet,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Coalesce, Greatest
from django.utils import timezone

from core.labs.features.currencies.public import get_default_currency
from core.labs.models import (
    Bench,
    Equipment,
    Expense,
    ExpensePayment,
    License,
    PaymentTransactionType,
    Room,
    Station,
)

_RESOURCE_MODELS = {
    "room": Room,
    "station": Station,
    "bench": Bench,
    "equipment": Equipment,
    "license": License,
}


def list_expenses(
    *,
    resource_kind: str | None = None,
    resource_id: int | None = None,
    expense_type: str | None = None,
    billing_period: str | None = None,
) -> QuerySet[Expense]:
    qs = Expense.objects.select_related("resource_type").prefetch_related("resource")

    if resource_kind is not None:
        model = _RESOURCE_MODELS.get(resource_kind)
        if model is None:
            return Expense.objects.none()
        if resource_id is not None:
            # Raises <Model>.DoesNotExist (mapped to 404) when missing or soft-deleted.
            model.objects.get(pk=resource_id, deleted_at__isnull=True)
            qs = qs.filter(resource_id=resource_id)
        qs = qs.filter(resource_type__app_label="labs", resource_type__model=resource_kind)

    if expense_type:
        qs = qs.filter(expense_type=expense_type)
    if billing_period:
        qs = qs.filter(billing_period=billing_period)

    return qs.order_by("-valid_from", "pk")


def list_room_expenses(
    *,
    room_id: int,
    expense_type: str | None = None,
    billing_period: str | None = None,
) -> QuerySet[Expense]:
    return list_expenses(
        resource_kind="room",
        resource_id=room_id,
        expense_type=expense_type,
        billing_period=billing_period,
    )


def list_expense_payments(*, expense_id: int) -> QuerySet[ExpensePayment]:
    Expense.objects.get(pk=expense_id)
    # `total.currency` is the expense's: join it once, not once per payment (PRF-1).
    return ExpensePayment.objects.filter(expense_id=expense_id).select_related("expense").order_by("-paid_at", "pk")


PAYMENT_STATUSES = ("paid", "partially_paid", "overdue", "unpaid")

_MONEY = DecimalField(max_digits=16, decimal_places=2)
_ZERO = Value(Decimal("0.00"), output_field=_MONEY)


def _payment_sum(*, refunds: bool) -> Coalesce:
    payments = ExpensePayment.objects.filter(expense_id=OuterRef("pk"))
    if refunds:
        payments = payments.filter(transaction_type=PaymentTransactionType.REFUND)
    else:
        payments = payments.exclude(transaction_type=PaymentTransactionType.REFUND)
    total = payments.order_by().values("expense_id").annotate(total=Sum("amount")).values("total")
    return Coalesce(Subquery(total, output_field=_MONEY), _ZERO, output_field=_MONEY)


def _payment_count() -> Coalesce:
    counts = (
        ExpensePayment.objects.filter(expense_id=OuterRef("pk"))
        .order_by()
        .values("expense_id")
        .annotate(total=Count("pk"))
        .values("total")
    )
    return Coalesce(Subquery(counts, output_field=IntegerField()), Value(0), output_field=IntegerField())


def report_expenses(
    *,
    room_id: int | None = None,
    resource_kind: str | None = None,
    resource_id: int | None = None,
    expense_type: str | None = None,
    billing_period: str | None = None,
    status: str | None = None,
    start_date_after: Date | None = None,
    start_date_before: Date | None = None,
    currency: str | None = None,
) -> QuerySet[Expense]:
    """The expenses a financial report covers, each with its payment totals and status worked out in SQL.

    ``start_date_after`` is the first start date kept and ``start_date_before`` the first one left out (ADR 003,
    audit E-23). Every row carries ``paid_total``, ``refund_total``, ``net_paid``, ``pending``, ``payments_recorded``
    and ``payment_status`` (paid, partially_paid, overdue or unpaid), so a filter on the status, the totals and
    a page of rows are all done by the database (audit E-08).
    """
    if currency is None:
        currency = get_default_currency()
    effective_kind = resource_kind
    effective_resource_id = resource_id
    if room_id is not None:
        effective_kind = "room"
        effective_resource_id = room_id

    expenses = Expense.objects.all()
    if effective_kind is not None:
        model = _RESOURCE_MODELS.get(effective_kind)
        if model is None:
            return Expense.objects.none()
        if effective_resource_id is not None:
            # Raises <Model>.DoesNotExist (mapped to 404) when missing or soft-deleted.
            model.objects.get(pk=effective_resource_id, deleted_at__isnull=True)
            expenses = expenses.filter(resource_id=effective_resource_id)
        expenses = expenses.filter(resource_type__app_label="labs", resource_type__model=effective_kind)

    if currency:
        expenses = expenses.filter(currency=currency)
    if expense_type:
        expenses = expenses.filter(expense_type=expense_type)
    if billing_period:
        expenses = expenses.filter(billing_period=billing_period)
    if start_date_after is not None:
        expenses = expenses.filter(valid_from__gte=start_date_after)
    if start_date_before is not None:
        expenses = expenses.filter(valid_from__lt=start_date_before)

    today = timezone.now().date()
    expenses = (
        expenses.annotate(
            paid_total=_payment_sum(refunds=False),
            refund_total=_payment_sum(refunds=True),
            payments_recorded=_payment_count(),
        )
        .annotate(net_paid=Greatest(F("paid_total") - F("refund_total"), _ZERO, output_field=_MONEY))
        .annotate(
            pending=Greatest(F("amount") - F("net_paid"), _ZERO, output_field=_MONEY),
            payment_status=Case(
                When(net_paid__gte=F("amount"), then=Value("paid")),
                When(net_paid__gt=Decimal("0.00"), then=Value("partially_paid")),
                When(valid_until__lt=today, then=Value("overdue")),
                default=Value("unpaid"),
                output_field=CharField(),
            ),
        )
    )
    if status:
        expenses = expenses.filter(payment_status=status)
    return expenses


def list_financial_report_items(**filters) -> QuerySet[Expense]:
    """One page-able row per expense of the report, newest start date first (audit E-08)."""
    return (
        report_expenses(**filters)
        .select_related("resource_type")
        .prefetch_related("resource")
        .order_by("-valid_from", "pk")
    )


def _money_sum(field: str) -> Coalesce:
    return Coalesce(Sum(field), _ZERO, output_field=_MONEY)


def _breakdown(expenses: QuerySet[Expense], key: str, **totals: str) -> list[dict]:
    """One row per value of ``key`` with its count and the sum of each field in ``totals`` (name -> field)."""
    sums = {f"sum_{name}": _money_sum(field) for name, field in totals.items()}
    rows = expenses.order_by().values(key).annotate(row_count=Count("pk"), **sums).order_by(key)
    return [
        {key: row[key], "count": row["row_count"], **{name: row[f"sum_{name}"] for name in totals}} for row in rows
    ]


def get_financial_report(**filters) -> dict:
    """The totals and breakdowns of a financial report; its rows are paged by ``list_financial_report_items``.

    Every amount is in ``currency`` (default: the admin-chosen default currency); nothing is converted. Totals are
    summed in SQL, so the report does not load the expenses (audit E-08).
    """
    currency = filters.get("currency") or get_default_currency()
    filters["currency"] = currency
    expenses = report_expenses(**filters)

    summary = expenses.order_by().aggregate(
        total_budgeted=_money_sum("amount"),
        total_paid=_money_sum("net_paid"),
        total_pending=_money_sum("pending"),
        total_refunded=_money_sum("refund_total"),
        expense_count=Count("pk"),
        payment_count=Coalesce(Sum("payments_recorded"), Value(0), output_field=IntegerField()),
    )

    by_expense_type = _breakdown(
        expenses,
        "expense_type",
        amount="amount",
        paid_amount="net_paid",
        pending_amount="pending",
    )
    # Only room-attached expenses take part in room totals.
    room_rows = _breakdown(
        expenses.filter(resource_type__app_label="labs", resource_type__model="room"),
        "resource_id",
        amount="amount",
        paid_amount="net_paid",
        pending_amount="pending",
    )
    room_names = {
        pk: name or sku or f"Room #{pk}"
        for pk, name, sku in Room.objects.filter(pk__in=[row["resource_id"] for row in room_rows]).values_list(
            "pk", "name", "sku"
        )
    }
    by_room = [
        {
            "room_id": row["resource_id"],
            "room_name": room_names.get(row["resource_id"], ""),
            "count": row["count"],
            "amount": row["amount"],
            "paid_amount": row["paid_amount"],
            "pending_amount": row["pending_amount"],
        }
        for row in room_rows
    ]
    by_status = [
        {"status": row["payment_status"], "count": row["count"], "amount": row["amount"]}
        for row in _breakdown(expenses, "payment_status", amount="amount")
    ]
    by_billing_period = _breakdown(expenses, "billing_period", amount="amount", paid_amount="net_paid")

    return {
        "currency": currency,
        "summary": summary,
        "by_expense_type": by_expense_type,
        "by_room": by_room,
        "by_status": by_status,
        "by_billing_period": by_billing_period,
    }


__all__ = [
    "PAYMENT_STATUSES",
    "get_financial_report",
    "list_expense_payments",
    "list_expenses",
    "list_financial_report_items",
    "list_room_expenses",
    "report_expenses",
]
