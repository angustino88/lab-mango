"""Post one signed reference event to a simulator device's webhook, as a locker controller would.

    python manage.py simulate_key_locker_event --device 3 --type key_removed --slot P05 --person U-12 \
        --url http://localhost:8000

Without --url the request goes through Django's test client in-process (no server needed).
"""

import json
import time
import urllib.request
import uuid

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.test import Client
from django.utils import timezone

from core.labs.features.keys.public import sign_simulator_webhook
from core.labs.models.keys import KeyDeviceVendor, KeyLockerDevice, KeyObservationKind


class Command(BaseCommand):
    help = "Send a signed simulator event (key_removed, key_returned, ...) to a key locker device."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--device", type=int, required=True)
        parser.add_argument("--type", choices=KeyObservationKind.values, required=True)
        parser.add_argument("--slot", default="")
        parser.add_argument("--tag", default="")
        parser.add_argument("--person", default="")
        parser.add_argument("--sequence", type=int)
        parser.add_argument("--event-id", default="")
        parser.add_argument("--url", default="", help="Server base URL; omit to call in-process.")

    def handle(self, *args, **options) -> None:
        device = KeyLockerDevice.objects.filter(pk=options["device"]).first()
        if device is None or device.vendor != KeyDeviceVendor.SIMULATOR:
            raise CommandError("Provide the ID of a simulator device.")
        secret = settings.KEY_DEVICE_WEBHOOK_SECRETS.get(f"{device.vendor}:{device.external_id}")
        if not secret:
            raise CommandError(f"Set KEY_DEVICE_WEBHOOK_SECRETS['{device.vendor}:{device.external_id}'].")
        event = {
            "event_id": options["event_id"] or f"sim-{uuid.uuid4().hex[:12]}",
            "sequence": options["sequence"],
            "type": options["type"],
            "slot": options["slot"],
            "tag": options["tag"],
            "person": options["person"],
            "occurred_at": timezone.now().isoformat(),
        }
        body = json.dumps({"events": [event]}).encode()
        timestamp = str(int(time.time()))
        headers = {"X-Key-Timestamp": timestamp, "X-Key-Signature": sign_simulator_webhook(secret, timestamp, body)}
        path = f"/api/labs/key-devices/{device.pk}/actions/report"
        if options["url"]:
            request = urllib.request.Request(
                options["url"].rstrip("/") + path,
                data=body,
                headers={**headers, "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310 - operator-supplied URL
                status, text = response.status, response.read().decode()
        else:
            response = Client().post(
                path,
                data=body,
                content_type="application/json",
                headers=headers,
            )
            status, text = response.status_code, response.content.decode()
        self.stdout.write(f"{status} {text}")
