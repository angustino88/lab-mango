"""Software job background work. The schedule is owned by config (``CELERY_BEAT_SCHEDULE``)."""

from celery import shared_task


@shared_task(name="agents.software_jobs.start_next", soft_time_limit=110, time_limit=120)
def start_next_jobs_task(agent_ids: list[int]) -> dict[str, int]:
    """Start the next waiting job of these computers. Safe to run twice; ``start_waiting`` catches a lost message."""
    from .application import start_next_jobs

    return {"started": start_next_jobs(agent_ids)}


@shared_task(name="agents.software_jobs.start_waiting", soft_time_limit=50, time_limit=60)
def start_waiting_jobs_task() -> dict[str, int]:
    """Start the next job on every computer that is free. Bounded batch; idempotent."""
    from .application import start_waiting_jobs

    return {"started": start_waiting_jobs()}
