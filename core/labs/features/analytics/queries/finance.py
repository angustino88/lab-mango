"""Combine distinct source transactions, with exact Decimal arithmetic and no FX."""

import re
from dataclasses import dataclass
from datetime import date, datetime, time
from datetime import timezone as datetime_timezone
from decimal import Decimal
from typing import Literal, TypeAlias, TypedDict
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from core.labs.features.expense.public import ExpenseCashFlowAggregate, aggregate_expense_cash_flow
from core.labs.features.procurement.public import aggregate_procurement_cash_flow

from ..exceptions import AnalyticsValidationError


class Money(TypedDict):
    amount: str
    currency: str


class CashFlowTotals(TypedDict):
    payments: Money
    refunds: Money
    net: Money
    transaction_count: int


Source = Literal["expense", "procurement"]
CashFlowRows: TypeAlias = tuple[
    tuple[Literal["expense"], tuple[ExpenseCashFlowAggregate, ...]],
    tuple[Literal["procurement"], tuple],
]


@dataclass
class _Totals:
    payments: Decimal = Decimal("0.00")
    refunds: Decimal = Decimal("0.00")
    transaction_count: int = 0

    def add(self, *, amount: Decimal, transaction_type: str, count: int) -> None:
        if transaction_type == "payment":
            self.payments += amount
        elif transaction_type == "refund":
            self.refunds -= amount
        else:
            raise AnalyticsValidationError("Unsupported cash-flow transaction type.")
        self.transaction_count += count

    def serialize(self, currency: str) -> CashFlowTotals:
        def money(amount: Decimal) -> Money:
            return {"amount": format(amount, ".2f"), "currency": currency}

        return {
            "payments": money(self.payments),
            "refunds": money(self.refunds),
            "net": money(self.payments + self.refunds),
            "transaction_count": self.transaction_count,
        }


def _next_month(value: date) -> date:
    return date(value.year + value.month // 12, value.month % 12 + 1, 1)


def _previous_month(value: date) -> date:
    return date(value.year - (value.month == 1), (value.month - 2) % 12 + 1, 1)


def _report(*, currency: str, month_gte: date, month_lt: date, timezone: str = "UTC") -> dict:
    """Calendar months ``month_gte <= month < month_lt``, capped at 24 even for non-HTTP callers.

    Expense date-only values are already calendar dates, never shifted. Timestamp
    boundaries and procurement buckets are local midnights in the selected zone.
    Source transactions are assumed distinct: no reference-based deduplication.
    Procurement has no expense type and is deliberately classified separately.
    """
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise AnalyticsValidationError("An explicit uppercase three-letter currency is required.")
    months_count = (month_lt.year - month_gte.year) * 12 + month_lt.month - month_gte.month
    if month_gte.day != 1 or month_lt.day != 1 or not 1 <= months_count <= 24:
        raise AnalyticsValidationError("Expected first-of-month dates spanning 1 to 24 calendar months.")
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise AnalyticsValidationError("Expected a valid IANA timezone.") from error
    try:
        start_at = datetime.combine(month_gte, time.min, zone).astimezone(datetime_timezone.utc)
        end_at = datetime.combine(month_lt, time.min, zone).astimezone(datetime_timezone.utc)
    except OverflowError as error:
        raise AnalyticsValidationError("UTC calendar boundaries must be representable.") from error
    expense_rows = aggregate_expense_cash_flow(currency=currency, start_date=month_gte, end_date=month_lt)
    procurement_rows = aggregate_procurement_cash_flow(
        currency=currency,
        start_at=start_at,
        end_at=end_at,
        reporting_timezone=zone,
    )
    combined = _Totals()
    sources: dict[Source, _Totals] = {"expense": _Totals(), "procurement": _Totals()}
    monthly: dict[date, dict[str, _Totals]] = {}
    month = month_gte
    while month < month_lt:
        monthly[month] = {"combined": _Totals(), "expense": _Totals(), "procurement": _Totals()}
        month = _next_month(month)
    breakdown: dict[tuple[str, str], _Totals] = {}
    source_rows: CashFlowRows = (("expense", expense_rows), ("procurement", procurement_rows))
    for source, rows in source_rows:
        for row in rows:
            category = row.expense_type if isinstance(row, ExpenseCashFlowAggregate) else "procurement"
            key = (source, category)
            category_total = breakdown.setdefault(key, _Totals())
            source_total = sources[source]
            month_totals = monthly[row.month]
            monthly_source_total = month_totals[source]
            for target in (
                combined,
                source_total,
                month_totals["combined"],
                monthly_source_total,
                category_total,
            ):
                target.add(amount=row.amount, transaction_type=row.transaction_type, count=row.transaction_count)
    return {
        "currency": currency,
        "start_month": month_gte.strftime("%Y-%m"),
        "end_month": _previous_month(month_lt).strftime("%Y-%m"),
        "timezone": timezone,
        "period_start": start_at,
        "period_end": end_at,
        "combined": combined.serialize(currency),
        "sources": {source: total.serialize(currency) for source, total in sources.items()},
        "months": [
            {
                "month": month.strftime("%Y-%m"),
                "combined": totals["combined"].serialize(currency),
                "sources": {source: totals[source].serialize(currency) for source in sources},
            }
            for month, totals in monthly.items()
        ],
        "items": [
            {"source": source, "expense_type": category, **total.serialize(currency)}
            for (source, category), total in sorted(breakdown.items())
        ],
    }


def get_finance_summary(*, currency: str, month_gte: date, month_lt: date, timezone: str = "UTC") -> dict:
    report = _report(currency=currency, month_gte=month_gte, month_lt=month_lt, timezone=timezone)
    return {key: value for key, value in report.items() if key not in {"months", "items"}}


def get_finance_monthly_trends(*, currency: str, month_gte: date, month_lt: date, timezone: str = "UTC") -> dict:
    report = _report(currency=currency, month_gte=month_gte, month_lt=month_lt, timezone=timezone)
    return {key: value for key, value in report.items() if key != "items"}


def get_finance_breakdown(*, currency: str, month_gte: date, month_lt: date, timezone: str = "UTC") -> dict:
    report = _report(currency=currency, month_gte=month_gte, month_lt=month_lt, timezone=timezone)
    return {key: value for key, value in report.items() if key != "months"}


__all__ = ["get_finance_breakdown", "get_finance_monthly_trends", "get_finance_summary"]
