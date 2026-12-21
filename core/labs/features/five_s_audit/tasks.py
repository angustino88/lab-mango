"""Scheduled work of the 5S audit."""

from celery import shared_task
from django.conf import settings

from .application.reminders import remind_fixes
from .application.schedules import remind_entries, tick_schedules


@shared_task(name="labs.five_s_audit.remind_fixes")
def remind_fixes_task() -> dict[str, int]:
    """Daily: due-tomorrow and overdue fix reminders, plus the Monday digest for target owners."""
    if not getattr(settings, "FIVE_S_AUDIT_ENABLED", False):
        return {"owners_reminded": 0, "digests_queued": 0}
    result = remind_fixes()
    return {"owners_reminded": result.owners_reminded, "digests_queued": result.digests_queued}


@shared_task(name="labs.five_s_audit.tick_schedules")
def tick_schedules_task() -> dict[str, int]:
    """Hourly: expire stale scheduled audits (I7), then create the audits that schedules make due."""
    if not getattr(settings, "FIVE_S_AUDIT_ENABLED", False):
        return {"expired": 0, "created": 0, "skipped": 0}
    result = tick_schedules()
    return {"expired": result.expired, "created": result.created, "skipped": result.skipped}


@shared_task(name="labs.five_s_audit.remind_entries")
def remind_entries_task() -> dict[str, int]:
    """Daily: printed paper audits not entered yet remind their auditor."""
    if not getattr(settings, "FIVE_S_AUDIT_ENABLED", False):
        return {"reminded": 0}
    return {"reminded": remind_entries()}


__all__ = ("remind_entries_task", "remind_fixes_task", "tick_schedules_task")
