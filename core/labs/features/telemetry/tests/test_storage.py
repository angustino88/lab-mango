"""Raw history, day partitions, rollups and retention (docs/proposals/environment-telemetry.md §6.6, §6.7)."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.utils import timezone

from core.labs.features.telemetry.application.storage import (
    apply_retention,
    default_partition_rows,
    ensure_partitions,
    existing_partitions,
    partition_name,
    roll_up,
)
from core.labs.features.telemetry.public import IngestReading, ingest_samples
from core.labs.models.telemetry import TelemetryReading, TelemetryRollup

from .test_ingest import _op

pytestmark = pytest.mark.django_db


def _ingest(setup, operations):
    return ingest_samples(gateway_equipment_id=setup["gateway_equipment_id"], operations=operations)


def test_accepted_readings_are_kept_with_their_attribution_and_replays_add_nothing(setup):
    at = timezone.now()
    operation = _op(
        setup["meter_uid"],
        [IngestReading(setup["power"], Decimal("120.5"), profile_version="chint_ddsu666@1")],
        at=at,
    )
    silent = _op(setup["probe_uid"], [IngestReading(setup["temperature"], None, status="no_response")], at=at)
    _ingest(setup, [operation, silent])
    _ingest(setup, [operation])

    [row] = TelemetryReading.objects.values(
        "channel_id", "value", "room_id", "station_id", "profile_version", "metric_id"
    )
    assert row == {
        "channel_id": setup["power"],
        "value": Decimal("120.5000"),
        "room_id": setup["room"].pk,
        "station_id": setup["station"].pk,
        "profile_version": "chint_ddsu666@1",
        "metric_id": "power_w",
    }


def test_rollups_combine_a_bucket_and_are_idempotent(setup):
    # Readings must postdate the fixture's channel binding, and may be up to 2 minutes ahead.
    base = timezone.now().replace(second=0, microsecond=0) + timedelta(minutes=1)
    for seconds, value in ((5, "10"), (25, "30"), (45, "20")):
        _ingest(
            setup,
            [
                _op(
                    setup["meter_uid"],
                    [IngestReading(setup["power"], Decimal(value))],
                    at=base + timedelta(seconds=seconds),
                )
            ],
        )
    since = timezone.now() - timedelta(minutes=5)
    roll_up(resolution="1m", since=since)
    roll_up(resolution="1m", since=since)
    roll_up(resolution="1h", since=since)

    minute = TelemetryRollup.objects.get(channel_id=setup["power"], resolution="1m", bucket_start=base)
    assert (minute.min, minute.max, minute.avg, minute.last, minute.count) == (
        Decimal("10"),
        Decimal("30"),
        Decimal("20"),
        Decimal("20"),
        3,
    )
    assert minute.delta is None  # power is a gauge
    hour = TelemetryRollup.objects.get(channel_id=setup["power"], resolution="1h")
    assert hour.count == 3 and hour.target_id == minute.target_id

    # A late reading for the same minute corrects the bucket on the next run.
    _ingest(setup, [_op(setup["meter_uid"], [IngestReading(setup["power"], Decimal("60"))], at=base)])
    roll_up(resolution="1m", since=timezone.now() - timedelta(minutes=1))
    minute.refresh_from_db()
    assert (minute.max, minute.count, minute.last) == (Decimal("60"), 4, Decimal("20"))


def test_partitions_are_created_ahead_and_rows_in_the_default_partition_move_in(setup):
    far = (timezone.now() + timedelta(days=30)).astimezone(UTC).date()
    start = datetime(far.year, far.month, far.day, 12, tzinfo=UTC)
    _ingest(setup, [_op(setup["meter_uid"], [IngestReading(setup["power"], Decimal("5"))])])
    with connection.cursor() as cursor:  # a reading outside every day partition lands in the default one
        cursor.execute(
            """
            INSERT INTO labs_telemetryreading (observed_at, received_at, channel_id, target_id, metric_id, value,
                room_id, station_id, source_id, gateway_id, sample_id)
            SELECT %s, now(), l.channel_id, l.target_id, l.metric_id, 1, %s, NULL, c.source_id, l.gateway_id, %s
            FROM labs_telemetrylatest l JOIN labs_telemetrychannel c ON c.id = l.channel_id LIMIT 1
            """,
            [start, setup["room"].pk, uuid.uuid4()],
        )
    assert default_partition_rows() == 1

    created = ensure_partitions(today=far, days_ahead=0)
    assert partition_name(far) in created
    assert default_partition_rows() == 0
    assert ensure_partitions(today=far, days_ahead=0) == []  # idempotent


def test_retention_drops_expired_days_and_old_rollups(setup):
    old_day = (timezone.now() - timedelta(days=20)).astimezone(UTC).date()
    ensure_partitions(today=old_day, days_ahead=0)
    assert partition_name(old_day) in existing_partitions()
    _ingest(setup, [_op(setup["meter_uid"], [IngestReading(setup["power"], Decimal("5"))])])
    roll_up(resolution="1m", since=timezone.now() - timedelta(minutes=5))
    TelemetryRollup.objects.update(bucket_start=timezone.now() - timedelta(days=31))

    result = apply_retention()
    assert partition_name(old_day) in result.partitions_dropped
    assert partition_name(timezone.now().astimezone(UTC).date()) not in result.partitions_dropped
    assert result.rollups_deleted == 1
    assert TelemetryReading.objects.count() == 1
