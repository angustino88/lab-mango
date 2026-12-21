"""Domain rules shared by money that belongs to a parent record (an expense, a requisition)."""

from decimal import Decimal

from django.core.exceptions import ValidationError

from core.common.domain.errors import DetailMessage, ValidationFailed

PAYMENT = "payment"
REFUND = "refund"


class SettlementExceedsBalance(ValidationFailed):
    """A payment beyond what is owed, or a refund beyond what was paid (``details`` names which)."""

    code = "settlement_exceeds_balance"
    default_message = "This amount is more than the balance allows."


def check_currency(submitted: str | None, expected: str, *, field: str) -> None:
    """Reject money in another currency than its parent's; ``field`` is the request key it came from (ERR-6)."""
    if submitted is not None and submitted != expected:
        raise ValidationError({field: [f"Use the currency of this record, {expected}."]})


def check_settlement(
    *,
    transaction_type: str,
    amount: Decimal,
    paid: Decimal,
    refunded: Decimal,
    owed: Decimal | None,
    currency: str,
    field: str,
) -> None:
    """Refuse a refund above the net amount paid, and a payment that takes the net paid above ``owed``.

    ``owed=None`` means the parent has no fixed total (a recurring expense): only refunds are checked. The caller
    holds the parent row lock (``SELECT ... FOR UPDATE``) while it sums and writes, so two concurrent settlements
    cannot both pass the check.
    """
    net_paid = paid - refunded
    if transaction_type == REFUND and amount > net_paid:
        raise SettlementExceedsBalance(
            f"A refund can be at most the {net_paid:.2f} {currency} paid so far.",
            details={field: DetailMessage(f"At most {net_paid:.2f} {currency}.", "refund_exceeds_amount_paid")},
        )
    if transaction_type == PAYMENT and owed is not None and net_paid + amount > owed:
        remaining = max(owed - net_paid, Decimal("0.00"))
        raise SettlementExceedsBalance(
            f"Only {remaining:.2f} {currency} is still owed.",
            details={field: DetailMessage(f"At most {remaining:.2f} {currency}.", "payment_exceeds_amount_due")},
        )


__all__ = ["SettlementExceedsBalance", "check_currency", "check_settlement"]
