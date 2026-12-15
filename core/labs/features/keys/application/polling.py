"""Pull reports from devices whose vendor has no push. Each device: fetch after its cursor, store, advance the
cursor in the same transaction as the stored reports, then process. A failure leaves the cursor unchanged."""

import logging

from django.db import transaction

from core.labs.models.keys import KeyDeviceMode, KeyLockerDevice

from .adapters import AdapterNotAvailable, adapter_for
from .devices import process_device_observations, store_device_events

logger = logging.getLogger(__name__)


def poll_devices() -> dict[str, int]:
    polled = failed = 0
    for device in KeyLockerDevice.objects.exclude(mode=KeyDeviceMode.DISABLED):
        adapter = adapter_for(device.vendor)
        if not adapter.supports_polling:
            continue
        try:
            batch = adapter.poll(external_id=device.external_id, cursor=device.poll_cursor)
        except AdapterNotAvailable, OSError, ValueError:
            logger.warning("key_device_poll_failed device=%s", device.pk, exc_info=True)
            failed += 1
            continue
        with transaction.atomic():
            if batch.events:
                store_device_events(device_id=device.pk, events=list(batch.events))
            KeyLockerDevice.objects.filter(pk=device.pk).update(poll_cursor=batch.next_cursor)
        process_device_observations(device_id=device.pk)
        polled += 1
    return {"polled": polled, "failed": failed}
