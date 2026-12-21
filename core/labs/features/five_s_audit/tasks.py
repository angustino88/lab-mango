"""Scheduled work of the 5S audit."""

from celery import shared_task
from django.conf import settings

from .application.reminders import remind_fixes


@shared_task(name="labs.five_s_audit.remind_fixes")
def remind_fixes_task() -> dict[str, int]:
    """Daily: due-tomorrow and overdue fix reminders, plus the Monday digest for target owners."""
    if not getattr(settings, "FIVE_S_AUDIT_ENABLED", False):
        return {"owners_reminded": 0, "digests_queued": 0}
    result = remind_fixes()
    return {"owners_reminded": result.owners_reminded, "digests_queued": result.digests_queued}


__all__ = ("remind_fixes_task",)
