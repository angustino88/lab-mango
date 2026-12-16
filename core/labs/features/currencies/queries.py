"""Read the admin-managed currency list."""

from core.labs.features.currencies.contracts import CurrencyOption
from core.labs.models import Currency
from core.labs.models.finance.billing import default_currency


def list_currencies(*, include_inactive: bool = False) -> list[CurrencyOption]:
    """Currencies new records may use (default first, then by code); ``include_inactive`` adds switched-off ones."""
    currencies = Currency.objects.all()
    if not include_inactive:
        currencies = currencies.filter(is_active=True)
    return [
        CurrencyOption(
            code=row.code,
            name=row.name,
            symbol=row.symbol,
            minor_units=row.minor_units,
            is_active=row.is_active,
            is_default=row.is_default,
            exchange_rate=row.exchange_rate,
            rate_source=row.rate_source,
            rate_updated_at=row.rate_updated_at,
        )
        for row in currencies.order_by("-is_default", "code")
    ]


def get_default_currency() -> str:
    """The currency a record gets when none is given: the admin default, else ``LABS_DEFAULT_CURRENCY``, else EUR."""
    return default_currency()


def is_active_currency(code: str) -> bool:
    return Currency.objects.filter(code=code, is_active=True).exists()
