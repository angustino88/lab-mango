"""Locker vendor adapters: the only place that knows a vendor's wire format.

``SimulatorAdapter`` speaks Lab Mango's own reference format, used by tests, the ``simulate_key_locker_event``
command and pilots. ``CykeoAdapter`` (CK-GYC20) is a placeholder until Cykeo's API documentation is available:
it reports what it cannot do instead of guessing a payload. To support it, fill in its methods from the vendor
documentation; nothing outside this module changes.

Reference webhook (simulator):

    POST /api/labs/key-devices/{device_id}/actions/report
    X-Key-Timestamp: 1765800000                    (Unix seconds, within 5 minutes of server time)
    X-Key-Signature: sha256=<hex HMAC-SHA256(secret, f"{timestamp}." + raw body)>

    {"events": [{"event_id": "e-1008", "sequence": 1008, "type": "key_removed", "slot": "P05",
                 "tag": "E200341201", "person": "U-12", "occurred_at": "2026-12-15T02:15:00Z"}]}
"""

import hashlib
import hmac
import json
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from django.utils.dateparse import parse_datetime

from core.labs.features.keys.contracts import DeviceEvent, LockerAdapter, PolledEvents
from core.labs.models.keys import KeyDeviceVendor, KeyObservationKind

SIGNATURE_TOLERANCE = timedelta(minutes=5)
MAX_EVENTS_PER_REQUEST = 500


class AdapterNotAvailable(Exception):
    """The vendor integration is not implemented or not configured for this capability."""


class SimulatorAdapter:
    vendor: str = KeyDeviceVendor.SIMULATOR.value
    supports_webhook: bool = True
    supports_polling: bool = False

    def verify_webhook(self, *, headers: Mapping[str, str], body: bytes, secret: str, now: datetime) -> None:
        lowered = {name.lower(): value for name, value in headers.items()}
        timestamp = lowered.get("x-key-timestamp", "")
        signature = lowered.get("x-key-signature", "")
        if not timestamp.isdigit() or not signature.startswith("sha256="):
            raise ValueError("Missing or malformed signature headers.")
        sent = datetime.fromtimestamp(int(timestamp), tz=now.tzinfo)
        if abs(now - sent) > SIGNATURE_TOLERANCE:
            raise ValueError("Signature timestamp outside the allowed window.")
        expected = sign(secret, timestamp, body)
        if not hmac.compare_digest(expected, signature):
            raise ValueError("Signature mismatch.")

    def parse_webhook(self, *, body: bytes) -> Sequence[DeviceEvent]:
        try:
            document = json.loads(body)
        except (ValueError, UnicodeDecodeError) as exc:
            raise ValueError("Body is not JSON.") from exc
        items = document.get("events") if isinstance(document, dict) else None
        if not isinstance(items, list) or not 0 < len(items) <= MAX_EVENTS_PER_REQUEST:
            raise ValueError(f"Send 1 to {MAX_EVENTS_PER_REQUEST} events.")
        return [_simulator_event(item) for item in items]

    def poll(self, *, external_id: str, cursor: str) -> PolledEvents:
        raise AdapterNotAvailable("The simulator only pushes.")


def _simulator_event(item: Any) -> DeviceEvent:
    if not isinstance(item, dict):
        raise ValueError("Each event must be an object.")
    event_id, kind, occurred = item.get("event_id"), item.get("type"), item.get("occurred_at")
    if not isinstance(event_id, str) or not event_id or len(event_id) > 100:
        raise ValueError("event_id is required (at most 100 characters).")
    if kind not in KeyObservationKind.values:
        kind = KeyObservationKind.OTHER
    occurred_at = parse_datetime(occurred) if isinstance(occurred, str) else None
    if occurred_at is None or occurred_at.tzinfo is None:
        raise ValueError(f"{event_id}: occurred_at must be an ISO time with an offset.")
    sequence = item.get("sequence")
    if sequence is not None and not isinstance(sequence, int):
        raise ValueError(f"{event_id}: sequence must be an integer.")
    return DeviceEvent(
        external_event_id=event_id,
        kind=kind,
        occurred_at=occurred_at,
        sequence=sequence,
        external_slot=_text(item.get("slot")),
        tag=_text(item.get("tag")),
        external_person=_text(item.get("person")),
        raw={
            k: item[k] for k in ("event_id", "sequence", "type", "slot", "tag", "person", "occurred_at") if k in item
        },
    )


def _text(value: Any) -> str:
    return str(value)[:100] if value not in (None, "") else ""


def sign(secret: str, timestamp: str, body: bytes) -> str:
    digest = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


class CykeoAdapter:
    """Cykeo CK-GYC20 RFID key cabinet. Placeholder: capabilities are unknown until Cykeo documents its API.

    Questions to settle from the documentation (see docs/locker-integration.md): push (HTTP callback / MQTT) or
    pull (REST event log with a cursor); request signing; event identity across reboots; whether events carry
    the RFID tag, slot and person; offline buffering and replay; time-limited user permissions.
    """

    vendor: str = KeyDeviceVendor.CYKEO.value
    supports_webhook: bool = False
    supports_polling: bool = False

    def verify_webhook(self, *, headers: Mapping[str, str], body: bytes, secret: str, now: datetime) -> None:
        raise AdapterNotAvailable("The Cykeo adapter is not implemented yet.")

    def parse_webhook(self, *, body: bytes) -> Sequence[DeviceEvent]:
        raise AdapterNotAvailable("The Cykeo adapter is not implemented yet.")

    def poll(self, *, external_id: str, cursor: str) -> PolledEvents:
        raise AdapterNotAvailable("The Cykeo adapter is not implemented yet.")


ADAPTERS: dict[str, LockerAdapter] = {
    KeyDeviceVendor.SIMULATOR.value: SimulatorAdapter(),
    KeyDeviceVendor.CYKEO.value: CykeoAdapter(),
}


def adapter_for(vendor: str) -> LockerAdapter:
    return ADAPTERS[vendor]
