"""Agent command background work. The signer runs on its own queue (``AGENT_COMMAND_SIGNER_QUEUE``): only workers
on that queue have ``AGENT_COMMAND_SIGNING_KEY_PATH``. Schedules are owned by config (``CELERY_BEAT_SCHEDULE``)."""

from celery import shared_task


@shared_task(
    name="agents.commands.sign",
    soft_time_limit=20,
    time_limit=30,
    autoretry_for=(Exception,),
    retry_backoff=5,
    max_retries=3,
)
def sign_command_task(command_id: str) -> bool:
    """Sign one queued command; a command that expires unsigned is never dispatched. Safe to run twice.

    Retried on any error; reconciliation re-enqueues a command still unsigned after 30 s.
    """
    from .application import sign_command

    return sign_command(command_id)


@shared_task(name="agents.commands.reconcile", soft_time_limit=50, time_limit=60)
def reconcile_commands_task() -> dict[str, int]:
    """Expire, re-queue after a lost dispatch, and time out commands with no report. Idempotent."""
    from .application import reconcile_commands

    return reconcile_commands()


@shared_task(name="agents.commands.purge_results", soft_time_limit=280, time_limit=300)
def purge_command_results_task() -> dict[str, int]:
    """Clear command results older than ``AGENT_COMMAND_RESULT_RETENTION_DAYS``. Bounded batches; idempotent."""
    from .application import purge_command_results

    return {"cleared": purge_command_results()}
