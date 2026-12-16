"""Currency background work. Registered in ``core/labs/tasks.py``; the schedule is owned by config."""

import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(name="labs.currencies.sync_exchange_rates", soft_time_limit=50, time_limit=60)
def sync_exchange_rates_task() -> dict[str, object]:
    """Refresh reference exchange rates from the public feed; idempotent. A feed outage changes nothing."""
    from .public import ExchangeRateFeedError, sync_exchange_rates

    try:
        result = sync_exchange_rates()
    except ExchangeRateFeedError as exc:
        logger.warning("Exchange-rate sync skipped: %s", exc)
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "base": result.base, "updated": list(result.updated), "missing": list(result.missing)}
