"""Gateway ingest of source readings into the latest value of each channel (proposal §6.8, §7.1).

Rules follow the proposal: the body never names a room, station, bench or equipment item; a reading is
attributed through its channel's binding at `observed_at`; a gateway only submits channels whose target sits
inside its scope; nothing is silently re-attributed. A channel that did not answer is stored with its status,
never as 0.

Race guard and idempotency: each channel's latest row is locked (`select_for_update`) and replaced only by a
newer observation; replaying a batch (same `sample_id`) reports `duplicate` and changes nothing. The raw
history (`TelemetryReading`, partitioned by day) receives every accepted `ok` reading with the same attribution;
its unique `(channel, sample_id, observed_at)` makes a replay a no-op there too.

Health inputs (§6.9): every authenticated batch is a sign of life of the gateway, so its `last_seen_at` moves
even when every reading is refused; a source is seen only when the gateway got an answer from it (at least one
`ok` reading accepted), so a source that only reports `no_response` goes stale. `first_seen_at` is set once.
The highest `config_version` the batch reports becomes the gateway's `config_version_applied`. These are
single conditional UPDATEs: `last_seen_at` never moves backwards, and a replayed batch changes nothing new.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from core.labs.models.telemetry import (
    ChannelTargetBinding,
    MetricDefinition,
    TelemetryChannel,
    TelemetryDevice,
    TelemetryDeviceRole,
    TelemetryDeviceState,
    TelemetryLatest,
    TelemetryReadingStatus,
)

from ..queries.placement import resolve_placement
from .gateway_link import authenticated_gateway, current_scope, placement_within_scope
from .live import PublishedReading, nudge_level_evaluation, publish_readings
from .storage import RawReading, record_readings

FUTURE_TOLERANCE = timedelta(minutes=2)
MAX_AGE = timedelta(days=1)
MAX_OPERATIONS = 500

# Physical limits per metric, on top of each metric definition's own min/max.
_LIMITS: dict[str, tuple[Decimal | None, Decimal | None]] = {
    "temperature_c": (Decimal("-273.15"), None),
    "humidity_percent": (Decimal("0"), Decimal("100")),
    "power_w": (Decimal("0"), None),
}


@dataclass(frozen=True, slots=True)
class IngestReading:
    channel_id: int
    value: Decimal | None = None
    status: str = TelemetryReadingStatus.OK
    profile_version: str = ""


@dataclass(frozen=True, slots=True)
class IngestOperation:
    device_uid: str
    sample_id: UUID
    observed_at: datetime
    readings: tuple[IngestReading, ...]
    config_version: int | None = None


@dataclass(slots=True)
class OperationResult:
    status: str  # accepted | duplicate | partially_accepted | rejected
    errors: list[dict] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class IngestResult:
    results: list[OperationResult]
    config_version: int


def _value_error(metric: MetricDefinition, value: Decimal) -> bool:
    low, high = _LIMITS.get(metric.key, (None, None))
    bounds = [(low, high), (metric.value_min, metric.value_max)]
    return any((lo is not None and value < lo) or (hi is not None and value > hi) for lo, hi in bounds)


def ingest_samples(*, gateway_equipment_id: int, operations: list[IngestOperation]) -> IngestResult:
    """Apply a gateway's batch. Each operation is one source's poll cycle; readings are judged one by one."""
    if len(operations) > MAX_OPERATIONS:
        raise ValueError(f"At most {MAX_OPERATIONS} operations per batch.")
    now = timezone.now()
    gateway = authenticated_gateway(gateway_equipment_id)
    scope = current_scope(gateway, now)

    # Load everything the batch refers to in a fixed number of queries.
    uids = {operation.device_uid for operation in operations}
    sources = {
        device.device_uid: device
        for device in TelemetryDevice.objects.filter(device_uid__in=uids, role=TelemetryDeviceRole.SOURCE)
    }
    channel_ids = {reading.channel_id for operation in operations for reading in operation.readings}
    channels = {
        channel.pk: channel for channel in TelemetryChannel.objects.select_related("metric").filter(pk__in=channel_ids)
    }
    bindings: dict[int, list[ChannelTargetBinding]] = {}
    for item in ChannelTargetBinding.objects.select_related("target").filter(channel_id__in=channel_ids):
        bindings.setdefault(item.channel_id, []).append(item)
    placements = resolve_placement(target_ids={b.target_id for items in bindings.values() for b in items})

    results: list[OperationResult] = []
    seen_sources: set[int] = set()
    raw: list[RawReading] = []
    published: list[PublishedReading] = []
    for operation in operations:
        source = sources.get(operation.device_uid)
        if source is None or source.state != TelemetryDeviceState.CLAIMED:
            results.append(OperationResult("rejected", [{"code": "source_not_claimed"}]))
            continue
        if not now - MAX_AGE <= operation.observed_at <= now + FUTURE_TOLERANCE:
            results.append(OperationResult("rejected", [{"code": "observed_at_out_of_range"}]))
            continue
        accepted = duplicates = answered = 0
        errors: list[dict] = []
        for index, reading in enumerate(operation.readings):
            channel = channels.get(reading.channel_id)
            binding = next(
                (
                    item
                    for item in bindings.get(reading.channel_id, [])
                    if item.valid_from <= operation.observed_at
                    and (item.valid_to is None or item.valid_to > operation.observed_at)
                ),
                None,
            )
            if channel is None or channel.source_id != source.pk or not channel.is_enabled or binding is None:
                errors.append({"reading": index, "code": "channel_not_bound"})
                continue
            placement = placements.get(binding.target_id)
            if placement is None:
                errors.append({"reading": index, "code": "target_not_located"})
                continue
            if not placement_within_scope(scope, binding.target_id, placement):
                errors.append({"reading": index, "code": "outside_gateway_scope"})
                continue
            ok = reading.status == TelemetryReadingStatus.OK
            if ok and (reading.value is None or _value_error(channel.metric, reading.value)):
                errors.append({"reading": index, "code": "value_out_of_range"})
                continue
            outcome = _store_latest(
                channel=channel,
                target_id=binding.target_id,
                gateway=gateway,
                operation=operation,
                status=reading.status,
                value=reading.value if ok else None,
                received_at=now,
            )
            answered += ok
            if ok:
                assert reading.value is not None  # the serializer requires a value for an ok reading
                raw.append(
                    RawReading(
                        observed_at=operation.observed_at,
                        received_at=now,
                        channel_id=channel.pk,
                        target_id=binding.target_id,
                        metric_id=channel.metric_id,
                        value=reading.value,
                        room_id=placement.room_id,
                        station_id=placement.station_id,
                        source_id=source.pk,
                        gateway_id=gateway.pk,
                        sample_id=operation.sample_id,
                        profile_version=reading.profile_version,
                    )
                )
            accepted += outcome == "stored"
            if outcome == "stored":
                published.append(
                    PublishedReading(
                        channel_id=channel.pk,
                        target_type=binding.target.target_type,
                        target_id=binding.target.resource_id,
                        metric=channel.metric_id,
                        observed_at=operation.observed_at,
                        value=reading.value if ok else None,
                        status=reading.status,
                        placement=placement,
                    )
                )
            duplicates += outcome == "duplicate"
            if outcome == "older":
                accepted += 1  # valid, just not newer than what the dashboard already shows
        if answered:
            seen_sources.add(source.pk)
        total = len(operation.readings)
        if errors and not (accepted or duplicates):
            status = "rejected"
        elif errors:
            status = "partially_accepted"
        elif total and duplicates == total:
            status = "duplicate"
        else:
            status = "accepted"
        results.append(OperationResult(status, errors))

    record_readings(raw)
    publish_readings(published)
    if published:
        nudge_level_evaluation()
    _mark_seen(device_ids=seen_sources | {gateway.pk}, now=now)
    _record_applied_config(gateway=gateway, operations=operations)
    return IngestResult(results=results, config_version=gateway.config_version)


def _mark_seen(*, device_ids: set[int], now: datetime) -> None:
    devices = TelemetryDevice.objects.filter(pk__in=device_ids)
    devices.filter(Q(last_seen_at__isnull=True) | Q(last_seen_at__lt=now)).update(last_seen_at=now)
    devices.filter(first_seen_at__isnull=True).update(first_seen_at=now)


def _record_applied_config(*, gateway: TelemetryDevice, operations: list[IngestOperation]) -> None:
    """Store the config version the gateway says it polls with; a version it was never given is ignored."""
    reported = [op.config_version for op in operations if op.config_version is not None]
    if not reported:
        return
    applied = max(reported)
    TelemetryDevice.objects.filter(pk=gateway.pk, config_version__gte=applied).exclude(
        config_version_applied=applied
    ).update(config_version_applied=applied)


def _store_latest(*, channel, target_id, gateway, operation, status, value, received_at) -> str:
    """Replace the channel's latest reading only with a newer one. Returns stored | duplicate | older."""
    values = {
        "target_id": target_id,
        "metric_id": channel.metric_id,
        "gateway": gateway,
        "sample_id": operation.sample_id,
        "observed_at": operation.observed_at,
        "received_at": received_at,
        "status": status,
        "value": value,
    }
    with transaction.atomic():
        current = TelemetryLatest.objects.select_for_update().filter(channel=channel).first()
        if current is None:
            try:
                with transaction.atomic():
                    TelemetryLatest.objects.create(channel=channel, **values)
                return "stored"
            except IntegrityError:
                # A concurrent batch created the row first; judge against it.
                current = TelemetryLatest.objects.select_for_update().get(channel=channel)
        if current.sample_id == operation.sample_id and current.observed_at == operation.observed_at:
            return "duplicate"
        if current.observed_at >= operation.observed_at:
            return "older"
        for key, item in values.items():
            setattr(current, key, item)
        current.save()
        return "stored"
