"""Refresh reference exchange rates from the public feed now (the daily task does the same)."""

from django.core.management.base import BaseCommand, CommandError

from core.labs.features.currencies.public import ExchangeRateFeedError, sync_exchange_rates


class Command(BaseCommand):
    help = "Refresh non-manual currency exchange rates from LABS_EXCHANGE_RATE_URL."

    def handle(self, *args, **options):
        try:
            result = sync_exchange_rates()
        except ExchangeRateFeedError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            f"Rates per 1 {result.base}: updated {', '.join(result.updated) or 'none'}; "
            f"manual kept {', '.join(result.kept_manual) or 'none'}; not in feed {', '.join(result.missing) or 'none'}."
        )
