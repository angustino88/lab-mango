"""Currency commands: the currency of a new record, the default currency, and exchange-rate refresh."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from core.labs.features.currencies.feed import FeedRates, fetch_feed_rates
from core.labs.features.currencies.queries import get_default_currency, is_active_currency
from core.labs.models import Currency, ExchangeRateSource
from core.labs.models.finance.currency import CURRENCY_CODE_REGEX


def resolve_new_record_currency(code: str | None, *, field: str = "currency") -> str:
    """Return ``code``, or the default currency when it is empty; reject a code that is not an active currency.

    Only new records and currency changes go through this: records already stored in a currency that was later
    switched off stay valid and keep it.
    """
    if not code:
        return get_default_currency()
    if not isinstance(code, str) or not re.fullmatch(CURRENCY_CODE_REGEX, code):
        raise ValidationError({field: "Use a three-letter upper-case ISO 4217 code, e.g. EUR."})
    # An empty list means it was never set up on this database (migration seeds it and rows cannot be deleted;
    # only a flushed test database has none): fall back to the code format alone rather than refusing everything.
    if not is_active_currency(code) and Currency.objects.exists():
        raise ValidationError({field: f"{code} is not an available currency. Ask an administrator to enable it."})
    return code


RATE_PLACES = Decimal("0.00000001")


@transaction.atomic
def make_default_currency(code: str) -> None:
    """Make ``code`` the default currency and re-quote every exchange rate per one unit of it.

    Rates are "units per 1 default", so changing the default divides each rate by the new default's old rate.
    Race guard: every currency row is locked (``select_for_update``) before rates are rewritten; running it twice
    is a no-op the second time (the new default's rate is already 1).
    """
    rows = {row.code: row for row in Currency.objects.select_for_update().order_by("pk")}
    target = rows.get(code)
    if target is None or not target.is_active:
        raise ValidationError({"is_default": f"{code} is not an active currency."})
    if target.is_default:
        return
    pivot = target.exchange_rate
    if pivot is None and any(row.exchange_rate is not None for row in rows.values() if row.code != code):
        raise ValidationError(
            {"exchange_rate": f"Enter the exchange rate for {code} before making it the default currency."}
        )
    now = timezone.now()
    Currency.objects.filter(is_default=True).update(is_default=False)
    for row in rows.values():
        if row.code == code:
            continue
        if pivot is not None and row.exchange_rate is not None:
            row.exchange_rate = (row.exchange_rate / pivot).quantize(RATE_PLACES)
            row.rate_updated_at = now
            row.save(update_fields=("exchange_rate", "rate_updated_at", "updated_at"))
    target.is_default = True
    target.exchange_rate = Decimal(1)
    target.rate_updated_at = now
    target.save(update_fields=("is_default", "exchange_rate", "rate_updated_at", "updated_at"))


@dataclass(frozen=True)
class ExchangeRateSyncResult:
    base: str
    updated: tuple[str, ...]
    kept_manual: tuple[str, ...]
    missing: tuple[str, ...]  # listed currencies the feed does not quote


def sync_exchange_rates(*, fetch: Callable[[str], FeedRates] = fetch_feed_rates) -> ExchangeRateSyncResult:
    """Refresh every non-manual rate from the feed, quoted per one unit of the default currency.

    The HTTP call runs before any lock is taken. Race guard: rows are then locked (``select_for_update``) and the
    default is re-read, so a default changed meanwhile aborts this run instead of mixing bases. Safe to run twice.
    Raises ``ExchangeRateFeedError`` (nothing changed) when the feed is unusable.
    """
    base = get_default_currency()
    feed = fetch(base)
    with transaction.atomic():
        rows = list(Currency.objects.select_for_update().order_by("pk"))
        current = next((row.code for row in rows if row.is_default), base)
        if current != base:
            return ExchangeRateSyncResult(base=current, updated=(), kept_manual=(), missing=())
        updated, kept, missing = [], [], []
        for row in rows:
            if row.is_default:
                continue
            if row.rate_source == ExchangeRateSource.MANUAL:
                kept.append(row.code)
                continue
            rate = feed.rates.get(row.code)
            if rate is None:
                missing.append(row.code)
                continue
            row.exchange_rate = rate.quantize(RATE_PLACES)
            row.rate_updated_at = feed.as_of
            row.save(update_fields=("exchange_rate", "rate_updated_at", "updated_at"))
            updated.append(row.code)
    return ExchangeRateSyncResult(base=base, updated=tuple(updated), kept_manual=tuple(kept), missing=tuple(missing))
