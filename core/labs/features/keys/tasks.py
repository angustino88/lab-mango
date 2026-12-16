"""Locker device background work. Registered in ``core/labs/tasks.py``; schedules are owned by config."""

import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(name="labs.keys.process_device_observations", soft_time_limit=50, time_limit=60)
def process_key_device_observations_task(device_id: int) -> dict[str, int]:
    """Apply stored reports of one device; safe to run repeatedly and concurrently (device row lock)."""
    from .application import process_device_observations

    result = process_device_observations(device_id=device_id)
    return {"processed": result.processed, "needs_review": result.needs_review}


@shared_task(name="labs.keys.poll_devices", soft_time_limit=50, time_limit=60)
def poll_key_devices_task() -> dict[str, int]:
    """Pull new reports from devices whose vendor only supports polling. Not scheduled until a vendor needs it:
    add it to ``CELERY_BEAT_SCHEDULE`` once an adapter implements ``poll``."""
    from .application.polling import poll_devices

    return poll_devices()
