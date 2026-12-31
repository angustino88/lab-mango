"""Software rule background work. The schedule is owned by config (``CELERY_BEAT_SCHEDULE``)."""

from uuid import UUID

from celery import shared_task


@shared_task(name="agents.software_rules.apply_one", soft_time_limit=50, time_limit=60)
def apply_software_rule_task(rule_id: str) -> dict[str, int]:
    """Apply one rule right after it was saved. Safe to run twice; ``apply_all`` catches a lost message."""
    from .application import apply_rule

    return {"started": apply_rule(UUID(rule_id))}


@shared_task(name="agents.software_rules.apply_all", soft_time_limit=230, time_limit=240)
def apply_software_rules_task() -> dict[str, int]:
    """Start the updates every rule asks for. Bounded per rule; idempotent."""
    from .application import apply_rules

    return {"started": apply_rules()}
