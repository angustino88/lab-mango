"""Technical background work of ``core.common``. Schedules are owned by config (``CELERY_BEAT_SCHEDULE``)."""

from celery import shared_task


@shared_task(name="common.purge_expired_idempotency_records", soft_time_limit=110, time_limit=120)
def purge_expired_idempotency_records_task() -> dict[str, int]:
    """Delete ``Idempotency-Key`` records past their retention (resp RW-6). Bounded batches; safe to run twice."""
    from core.common.api.idempotency import purge_expired_idempotency_records

    return {"deleted": purge_expired_idempotency_records()}
