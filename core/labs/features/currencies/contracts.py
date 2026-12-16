"""Types the currencies feature hands to other features."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal


@dataclass(frozen=True)
class CurrencyOption:
    """One currency a record may be written in. Stored amounts are never converted; rates serve display only."""

    code: str
    name: str
    symbol: str
    minor_units: int
    is_active: bool
    is_default: bool
    # Units of this currency per 1 unit of the default currency; display conversion only. None: never converted.
    exchange_rate: Decimal | None = None
    rate_source: str = "feed"  # "feed" or "manual"
    rate_updated_at: datetime | None = None


__all__ = ["CurrencyOption"]
