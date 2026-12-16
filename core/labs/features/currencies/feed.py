"""Exchange-rate feed adapter: reads reference rates from a public HTTP API.

Default source: ExchangeRate-API's open endpoint (https://open.er-api.com, no key, daily updates, covers VND).
Its terms ask for attribution ("Rates By Exchange Rate API") wherever the rates are shown.
The URL is ``LABS_EXCHANGE_RATE_URL`` with ``{base}`` replaced by the default currency code; any API returning the
same shape (``{"result": "success", "rates": {"USD": 1.08, ...}, "time_last_update_unix": ...}``) works.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

import requests
from django.conf import settings

DEFAULT_EXCHANGE_RATE_URL = "https://open.er-api.com/v6/latest/{base}"


class ExchangeRateFeedError(Exception):
    """The feed could not be reached or answered with something unusable. Nothing was changed."""


@dataclass(frozen=True)
class FeedRates:
    base: str
    rates: dict[str, Decimal]  # units of each currency per 1 ``base``
    as_of: datetime


def fetch_feed_rates(base: str) -> FeedRates:
    url = getattr(settings, "LABS_EXCHANGE_RATE_URL", DEFAULT_EXCHANGE_RATE_URL).format(base=base)
    timeout = getattr(settings, "LABS_EXCHANGE_RATE_TIMEOUT_SECONDS", 10)
    try:
        response = requests.get(url, timeout=timeout, allow_redirects=False)
        response.raise_for_status()
        body = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise ExchangeRateFeedError(f"Exchange-rate feed unavailable: {exc.__class__.__name__}") from exc
    return parse_feed(body, base=base)


def parse_feed(body: object, *, base: str) -> FeedRates:
    if not isinstance(body, dict) or body.get("result", "success") != "success":
        raise ExchangeRateFeedError("Exchange-rate feed did not report success.")
    raw_rates = body.get("rates")
    if not isinstance(raw_rates, dict):
        raise ExchangeRateFeedError("Exchange-rate feed has no rates.")
    feed_base = body.get("base_code", body.get("base", base))
    if feed_base != base:
        raise ExchangeRateFeedError(f"Exchange-rate feed quoted {feed_base}, expected {base}.")
    rates: dict[str, Decimal] = {}
    for code, value in raw_rates.items():
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            continue
        try:
            rate = Decimal(str(value))
        except InvalidOperation:
            continue
        if isinstance(code, str) and len(code) == 3 and rate.is_finite() and rate > 0:
            rates[code] = rate
    stamp = body.get("time_last_update_unix")
    as_of = datetime.fromtimestamp(stamp, tz=UTC) if isinstance(stamp, (int, float)) else datetime.now(tz=UTC)
    return FeedRates(base=base, rates=rates, as_of=as_of)
