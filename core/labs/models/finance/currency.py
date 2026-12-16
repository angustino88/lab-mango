"""Admin-managed list of the currencies that finance and procurement records may be written in."""

from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _

from core.reference_data.models import ProtectedReferenceMixin

CURRENCY_CODE_REGEX = r"^[A-Z]{3}$"


class ExchangeRateSource(models.TextChoices):
    FEED = "feed", _("Daily feed")
    MANUAL = "manual", _("Entered by an administrator (the feed leaves it alone)")


class Currency(ProtectedReferenceMixin, models.Model):
    """One ISO 4217 currency that new requisitions and expenses may use.

    Records keep their own ``currency`` code (a plain column), so switching a currency off only stops new records
    from choosing it; existing records and reports in that currency are unchanged. Exactly one active currency is
    the default for records created without an explicit currency.

    ``exchange_rate`` is how many units of this currency equal one unit of the default currency (so the default's
    rate is 1). A daily job fills it from a public exchange-rate API as a reference; an administrator can type a rate
    instead and mark it manual, which the job then leaves alone. It is used only to show amounts in another currency for display, marked as
    approximate; stored amounts, totals and reports are never converted.
    """

    code = models.CharField(
        max_length=3,
        unique=True,
        validators=[RegexValidator(CURRENCY_CODE_REGEX, _("Use a three-letter upper-case ISO 4217 code, e.g. EUR."))],
        help_text=_("ISO 4217 code, e.g. EUR, USD, VND."),
    )
    name = models.CharField(max_length=64, help_text=_("Display name, e.g. Euro."))
    symbol = models.CharField(max_length=8, blank=True, default="", help_text=_("Display symbol, e.g. €."))
    minor_units = models.PositiveSmallIntegerField(
        default=2,
        validators=[MaxValueValidator(2)],
        help_text=_("Decimal places shown for amounts (ISO 4217 minor units): 2 for EUR, 0 for JPY and VND."),
    )
    exchange_rate = models.DecimalField(
        max_digits=20,
        decimal_places=8,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.00000001"))],
        help_text=_(
            "Units of this currency per 1 unit of the default currency (e.g. 27500 for VND when EUR is default). "
            "Display conversion only; leave empty to never convert this currency."
        ),
    )
    rate_source = models.CharField(
        max_length=8,
        choices=ExchangeRateSource.choices,
        default=ExchangeRateSource.FEED,
        help_text=_("Daily feed: updated from the exchange-rate API each day. Manual: keeps the rate typed here."),
    )
    rate_updated_at = models.DateTimeField(null=True, blank=True, editable=False)
    is_active = models.BooleanField(default=True, help_text=_("Offered for new requisitions and expenses."))
    is_default = models.BooleanField(default=False, help_text=_("Used when a record is created without a currency."))
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "labs"
        verbose_name_plural = "currencies"
        ordering = ("-is_default", "code")
        constraints = [
            models.CheckConstraint(condition=Q(code__regex=CURRENCY_CODE_REGEX), name="currency_code_iso_format"),
            # Stored amounts have two decimal places; a currency cannot claim more.
            models.CheckConstraint(condition=Q(minor_units__lte=2), name="currency_minor_units_lte_2"),
            models.UniqueConstraint(
                fields=("is_default",), condition=Q(is_default=True), name="currency_single_default"
            ),
            models.CheckConstraint(
                condition=Q(is_default=False) | Q(is_active=True), name="currency_default_is_active"
            ),
            models.CheckConstraint(
                condition=Q(exchange_rate__isnull=True) | Q(exchange_rate__gt=0),
                name="currency_exchange_rate_positive",
            ),
            # Rates are per one unit of the default currency, so the default's own rate is 1.
            models.CheckConstraint(
                condition=Q(is_default=False) | Q(exchange_rate=1), name="currency_default_rate_is_one"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} ({self.name})"
