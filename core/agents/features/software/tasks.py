"""Software background work. The schedule is owned by config (``CELERY_BEAT_SCHEDULE``)."""

from celery import shared_task


@shared_task(name="agents.software.sync_catalog", soft_time_limit=540, time_limit=570)
def sync_software_catalog_task() -> dict[str, int | str]:
    """Copy the package list from Artifactory. A failed read keeps the last list. Safe to run twice."""
    from .application import sync_catalog

    result = sync_catalog()
    return {"packages": result.packages, "releases": result.releases, "error_code": result.error_code}
