"""Locker device reports: store them, then reconcile them with reservations and custody.

Storing and acting are separate steps. ``store_device_events`` persists every report before anything acts on
it (the webhook can then acknowledge and a polling cursor can advance); ``process_device_observations`` applies
them in device order.

Race guards: ``key_observation_event_uniq`` stores a redelivered report once; the device row lock
(``select_for_update``) lets one worker at a time process a device, in order; each report is applied under
the key row lock in its own transaction, the same lock the manual booking and custody commands take, so
manual and device writes serialize. ``key_loan_one_open`` still forbids a second open loan.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone

from core.labs.features.keys.contracts import DeviceEvent
from core.labs.features.keys.exceptions import (
    KeyDeviceDisabled,
    KeyDevicePayloadInvalid,
    KeyDeviceRejected,
    KeyObservationNotInReview,
)
from core.labs.models.keys import (
    KeyBooking,
    KeyDeviceMode,
    KeyDeviceObservation,
    KeyEventAction,
    KeyLoan,
    KeyLockerDevice,
    KeyObservationKind,
    KeyObservationStatus,
    KeyPersonBinding,
    KeySlotBinding,
    KeyTagBinding,
    LabKey,
)

from .adapters import AdapterNotAvailable, adapter_for
from .audit import actor_name, record_event
from .inventory import ensure_operator
from .policies import booking_policy

CUSTODY_KINDS = (KeyObservationKind.KEY_REMOVED, KeyObservationKind.KEY_RETURNED)
UNBOOKED_DUE = timedelta(minutes=1)
"""Due time given to a removal no reservation explains: it shows as overdue at once, for a coordinator."""


@dataclass(frozen=True, slots=True)
class StoreResult:
    stored: int
    duplicates: int
    conflicts: list[str]


@dataclass(frozen=True, slots=True)
class ProcessResult:
    processed: int
    applied: int
    observed: int
    needs_review: int
    ignored: int


@dataclass(frozen=True, slots=True)
class ResolveObservationInput:
    observation_id: int
    note: str


def store_device_events(*, device_id: int, events: list[DeviceEvent]) -> StoreResult:
    """Persist reports once each. A known event ID with the same content is a duplicate; with other content it
    is reported back as a conflict and not stored (the first report stays authoritative)."""
    now = timezone.now()
    with transaction.atomic():
        device = KeyLockerDevice.objects.select_for_update().get(pk=device_id)
        if device.mode == KeyDeviceMode.DISABLED:
            raise KeyDeviceDisabled()
        hashes = {event.external_event_id: _hash(event) for event in events}
        known = dict(
            KeyDeviceObservation.objects.filter(device=device, external_event_id__in=hashes).values_list(
                "external_event_id", "payload_hash"
            )
        )
        fresh, seen = [], set(known)
        for event in events:
            if event.external_event_id in seen:
                continue
            seen.add(event.external_event_id)
            fresh.append(
                KeyDeviceObservation(
                    device=device,
                    external_event_id=event.external_event_id,
                    sequence=event.sequence,
                    kind=event.kind,
                    external_slot=event.external_slot,
                    tag=event.tag,
                    external_person=event.external_person,
                    occurred_at=event.occurred_at,
                    received_at=now,
                    payload_hash=hashes[event.external_event_id],
                    payload=dict(event.raw),
                )
            )
        created = KeyDeviceObservation.objects.bulk_create(fresh, ignore_conflicts=True)
        latest = max((event.occurred_at for event in events), default=None)
        device.last_received_at = now
        if latest and (device.last_event_at is None or latest > device.last_event_at):
            device.last_event_at = latest
        device.save(update_fields=["last_received_at", "last_event_at", "modified"])
    conflicts = sorted(event_id for event_id, digest in known.items() if hashes.get(event_id) not in (None, digest))
    duplicates = len(events) - len(fresh) - len(conflicts)
    return StoreResult(stored=len(created), duplicates=duplicates, conflicts=conflicts)


def receive_device_webhook(
    *, device_id: int, headers: Mapping[str, str], body: bytes, now: datetime | None = None
) -> StoreResult:
    """Verify a pushed report with the device's vendor adapter, store it, and queue processing after commit.

    The secret comes from ``settings.KEY_DEVICE_WEBHOOK_SECRETS["<vendor>:<external_id>"]`` (environment, never the
    database). Every refusal before storing raises ``KeyDeviceRejected`` with no detail.
    """
    device = KeyLockerDevice.objects.filter(pk=device_id).first()
    secret = webhook_secret(device) if device else ""
    if device is None or not secret:
        raise KeyDeviceRejected()
    adapter = adapter_for(device.vendor)
    try:
        if not adapter.supports_webhook:
            raise AdapterNotAvailable(device.vendor)
        adapter.verify_webhook(headers=headers, body=body, secret=secret, now=now or timezone.now())
    except AdapterNotAvailable, ValueError:
        raise KeyDeviceRejected() from None
    try:
        events = list(adapter.parse_webhook(body=body))
    except ValueError as exc:
        raise KeyDevicePayloadInvalid(str(exc)) from None
    result = store_device_events(device_id=device.pk, events=events)
    if result.stored:
        from core.labs.features.keys.tasks import process_key_device_observations_task

        transaction.on_commit(lambda: process_key_device_observations_task.delay(device.pk))
    return result


def webhook_secret(device: KeyLockerDevice) -> str:
    secrets = getattr(settings, "KEY_DEVICE_WEBHOOK_SECRETS", {}) or {}
    value = secrets.get(f"{device.vendor}:{device.external_id}", "")
    return value if isinstance(value, str) else ""


def process_device_observations(*, device_id: int, limit: int = 500) -> ProcessResult:
    """Apply pending reports of one device in device order, one transaction each."""
    counts = {status: 0 for status in KeyObservationStatus.values}
    processed = 0
    while processed < limit:
        with transaction.atomic():
            device = KeyLockerDevice.objects.select_for_update().select_related("locker").get(pk=device_id)
            observation = (
                KeyDeviceObservation.objects.filter(device=device, status=KeyObservationStatus.PENDING)
                .order_by("occurred_at", "sequence", "id")
                .first()
            )
            if observation is None:
                break
            _process(device, observation)
            counts[observation.status] += 1
            processed += 1
    return ProcessResult(
        processed=processed,
        applied=counts[KeyObservationStatus.APPLIED],
        observed=counts[KeyObservationStatus.OBSERVED],
        needs_review=counts[KeyObservationStatus.NEEDS_REVIEW],
        ignored=counts[KeyObservationStatus.IGNORED],
    )


def resolve_device_observation(*, actor: Any, data: ResolveObservationInput) -> KeyDeviceObservation:
    """Close a review item after an operator fixed custody through the normal commands (or found none needed)."""
    ensure_operator(actor)
    with transaction.atomic():
        observation = KeyDeviceObservation.objects.select_for_update().get(pk=data.observation_id)
        if observation.status != KeyObservationStatus.NEEDS_REVIEW:
            raise KeyObservationNotInReview()
        observation.status = KeyObservationStatus.RESOLVED
        observation.resolved_by = actor
        observation.resolution_note = data.note.strip()[:500]
        observation.save(update_fields=["status", "resolved_by", "resolution_note"])
    return observation


class _Rollback(Exception):
    """Undo an observe-mode evaluation while keeping its outcome."""


def _process(device: KeyLockerDevice, observation: KeyDeviceObservation) -> None:
    status: str = KeyObservationStatus.IGNORED
    outcome, loan = "no_custody_change", None
    if observation.kind in CUSTODY_KINDS:
        ordering = _ordering_problem(device, observation)
        if ordering:
            status, outcome = KeyObservationStatus.NEEDS_REVIEW, ordering
        elif device.mode == KeyDeviceMode.OBSERVE:
            # Evaluate exactly as "apply" would, then roll the custody change back.
            try:
                with transaction.atomic():
                    _, outcome, _ = _apply(device, observation)
                    raise _Rollback
            except _Rollback:
                pass
            status, outcome = KeyObservationStatus.OBSERVED, f"would_{outcome}"
        else:
            status, outcome, loan = _apply(device, observation)
    if observation.sequence is not None and (
        device.last_sequence is None or observation.sequence > device.last_sequence
    ):
        device.last_sequence = observation.sequence
        device.save(update_fields=["last_sequence", "modified"])
    observation.status, observation.outcome, observation.loan = status, outcome, loan
    observation.processed_at = timezone.now()
    observation.save(update_fields=["status", "outcome", "loan", "processed_at"])


def _ordering_problem(device: KeyLockerDevice, observation: KeyDeviceObservation) -> str:
    """A missed or late report means custody may be wrong; a person compares with a snapshot first."""
    if observation.sequence is None or device.last_sequence is None:
        return ""
    if observation.sequence <= device.last_sequence:
        return "out_of_order"
    if observation.sequence > device.last_sequence + 1:
        return "sequence_gap"
    return ""


def _apply(device: KeyLockerDevice, observation: KeyDeviceObservation) -> tuple[str, str, KeyLoan | None]:
    review = KeyObservationStatus.NEEDS_REVIEW
    binding = (
        KeySlotBinding.objects.select_related("slot")
        .filter(device=device, external_slot=observation.external_slot)
        .first()
    )
    if binding is None:
        return review, "unknown_slot", None
    slot = binding.slot
    if observation.tag:
        tag = KeyTagBinding.objects.filter(vendor=device.vendor, tag=observation.tag).first()
        if tag is None:
            return review, "unknown_tag", None
        key_id = tag.key_id
    else:
        slot_key = LabKey.objects.filter(slot=slot).values_list("pk", flat=True).first()
        if slot_key is None:
            return review, "empty_slot", None
        key_id = slot_key
    key = LabKey.objects.select_for_update().select_related("slot__locker").get(pk=key_id)
    if key.slot_id != slot.pk:
        return review, "wrong_slot", None
    person = (
        KeyPersonBinding.objects.select_related("user")
        .filter(vendor=device.vendor, external_person=observation.external_person)
        .first()
        if observation.external_person
        else None
    )
    user = person.user if person else None
    loan = KeyLoan.objects.select_for_update().filter(key=key, closed_at__isnull=True).first()
    if observation.kind == KeyObservationKind.KEY_REMOVED:
        return _removed(device, observation, key, user, loan)
    return _returned(device, observation, key, loan)


def _removed(device, observation, key, user, loan) -> tuple[str, str, KeyLoan | None]:
    review = KeyObservationStatus.NEEDS_REVIEW
    if loan is not None:
        if user is not None and loan.holder_id == user.pk:
            return KeyObservationStatus.APPLIED, "already_recorded", loan
        return review, "already_out", loan
    at = observation.occurred_at
    early = timedelta(minutes=booking_policy(user).early_pickup_minutes) if user else timedelta(0)
    booking = None
    if user is not None:
        booking = (
            KeyBooking.objects.select_for_update(of=("self",))
            .filter(
                key=key,
                owner=user,
                cancelled_at__isnull=True,
                starts_at__lte=at + early,
                ends_at__gt=at,
                loan__isnull=True,
            )
            .order_by("starts_at")
            .first()
        )
    if booking is not None:
        loan = KeyLoan.objects.create(
            key=key,
            booking=booking,
            holder=user,
            holder_name=actor_name(user),
            checked_out_at=at,
            due_at=booking.ends_at,
        )
        status, outcome = KeyObservationStatus.APPLIED, "opened_from_booking"
    else:
        # The key is gone whatever the reason: record custody so nobody else is promised it, then ask a person.
        name = actor_name(user) if user else f"Unidentified ({device.locker.name})"
        loan = KeyLoan.objects.create(
            key=key, holder=user, holder_name=name, checked_out_at=at, due_at=at + UNBOOKED_DUE
        )
        status, outcome = review, "unknown_person" if user is None else "no_reservation"
    _audit(device, observation, KeyEventAction.CHECKED_OUT, key, loan)
    return status, outcome, loan


def _returned(device, observation, key, loan) -> tuple[str, str, KeyLoan | None]:
    if loan is None:
        return KeyObservationStatus.IGNORED, "already_returned", None
    loan.closed_at = max(observation.occurred_at, loan.checked_out_at)
    loan.close_reason = "returned"
    loan.save(update_fields=["closed_at", "close_reason"])
    _audit(device, observation, KeyEventAction.RETURNED, key, loan)
    return KeyObservationStatus.APPLIED, "closed_loan", loan


def _audit(device, observation, action, key, loan) -> None:
    record_event(
        actor=None,
        actor_label=f"Locker {device.locker.name}",
        action=action,
        locker=key.slot.locker,
        slot=key.slot,
        holder_name=loan.holder_name,
        details={"source": "device", "observation_id": observation.pk, "loan_id": loan.pk},
    )


def _hash(event: DeviceEvent) -> str:
    values = {
        "kind": event.kind,
        "occurred_at": event.occurred_at,
        "sequence": event.sequence,
        "slot": event.external_slot,
        "tag": event.tag,
        "person": event.external_person,
    }
    return hashlib.sha256(json.dumps(values, sort_keys=True, cls=DjangoJSONEncoder).encode()).hexdigest()
