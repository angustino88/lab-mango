import json
import time
from itertools import count

import pytest
from django.utils import timezone

from core.labs.features.keys.public import sign_simulator_webhook
from core.labs.models.keys import (
    KeyDeviceMode,
    KeyDeviceVendor,
    KeyLockerDevice,
    KeyPersonBinding,
    KeySlotBinding,
    KeyTagBinding,
)

SECRET = "device-test-secret"
DEVICES = "/api/labs/key-devices"
OBSERVATIONS = "/api/labs/key-device-observations"


@pytest.fixture
def device(locker, key, second_key, member, settings):
    """Simulator in apply mode: P01/P02 -> slots 1/2, tags T-1/T-2 -> K-1/K-2, person U-1 -> member."""
    device = KeyLockerDevice.objects.create(
        locker=locker, vendor=KeyDeviceVendor.SIMULATOR, external_id="SIM-1", mode=KeyDeviceMode.APPLY
    )
    KeySlotBinding.objects.create(device=device, external_slot="P01", slot=key.slot)
    KeySlotBinding.objects.create(device=device, external_slot="P02", slot=second_key.slot)
    KeyTagBinding.objects.create(key=key, vendor=KeyDeviceVendor.SIMULATOR, tag="T-1")
    KeyTagBinding.objects.create(key=second_key, vendor=KeyDeviceVendor.SIMULATOR, tag="T-2")
    KeyPersonBinding.objects.create(vendor=KeyDeviceVendor.SIMULATOR, external_person="U-1", user=member)
    settings.KEY_DEVICE_WEBHOOK_SECRETS = {"simulator:SIM-1": SECRET}
    return device


@pytest.fixture
def event():
    ids = count(1)

    def make(kind="key_removed", *, slot="P01", tag="T-1", person="U-1", sequence=None, occurred_at=None, **extra):
        number = next(ids)
        return {
            "event_id": extra.pop("event_id", f"e-{number}"),
            "sequence": sequence,
            "type": kind,
            "slot": slot,
            "tag": tag,
            "person": person,
            "occurred_at": (occurred_at or timezone.now()).isoformat(),
            **extra,
        }

    return make


def signed_post(client, device_id, events, *, secret=SECRET, timestamp=None, body=None):
    raw = body if body is not None else json.dumps({"events": events}).encode()
    stamp = str(timestamp if timestamp is not None else int(time.time()))
    return client.post(
        f"{DEVICES}/{device_id}/actions/report",
        data=raw,
        content_type="application/json",
        headers={"X-Key-Timestamp": stamp, "X-Key-Signature": sign_simulator_webhook(secret, stamp, raw)},
    )
