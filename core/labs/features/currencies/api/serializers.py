from rest_framework import serializers

from core.common.api.money import CURRENCY_PATTERN
from core.common.api.summary_serializers import choice_field
from core.labs.models import ExchangeRateSource


class CurrencyOptionSerializer(serializers.Serializer):
    code = serializers.RegexField(CURRENCY_PATTERN, read_only=True, help_text="ISO 4217 code, uppercase.")
    name = serializers.CharField(read_only=True)
    symbol = serializers.CharField(read_only=True, help_text="Display symbol; may be empty.")
    minor_units = serializers.IntegerField(
        read_only=True, help_text="Decimal places to show for amounts in this currency (0 for JPY and VND)."
    )
    exchange_rate = serializers.DecimalField(
        max_digits=20,
        decimal_places=8,
        read_only=True,
        allow_null=True,
        help_text=(
            "Units of this currency per 1 unit of the default currency, entered by an administrator. For showing "
            "amounts in another currency only (approximate); null when no rate is set."
        ),
    )
    # feed: refreshed daily from the exchange-rate API; manual: typed by an administrator.
    rate_source = choice_field(ExchangeRateSource.choices)
    rate_updated_at = serializers.DateTimeField(read_only=True, allow_null=True)
    is_active = serializers.BooleanField(read_only=True)
    is_default = serializers.BooleanField(
        read_only=True, help_text="Used when a record is created without a currency."
    )


class CurrencyOptionsQuerySerializer(serializers.Serializer):
    include_inactive = serializers.ChoiceField(choices=("true", "false"), required=False, default="false")
