"""Raw reading history: writes, daily partitions, rollups and retention (proposal §6.6, §6.7, D7).

`labs_telemetryreading` is range-partitioned by `observed_at`, one partition per UTC day, plus a default
partition. All statements here are idempotent, so every job is safe to run twice or concurrently with ingest:

- `record_readings`: `INSERT … ON CONFLICT (channel_id, sample_id, observed_at) DO NOTHING`; a replayed sample
  writes nothing.
- `ensure_partitions`: creates missing day partitions. A day whose rows already fell into the default partition
  is moved into its new partition in one transaction (create, copy, delete from default, attach), under a lock
  on the parent so no ingest runs half-way through.
- `roll_up`: recomputes whole buckets touched by readings received since `since` and upserts them, so late or
  replayed readings correct their buckets and a rerun changes nothing. A counter's `delta` is the rise from the
  channel's previous reading (looked up to an hour back) to the bucket's last one, counting a drop as a meter
  reset (the new value is the rise since zero); summed over buckets it is the exact consumption, with no gap
  between buckets. The bucket after a counter's touched bucket is recomputed as well.
- `apply_retention`: drops whole expired day partitions (raw) and deletes expired rollups in batches.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db import connection, transaction
from django.utils import timezone

from core.labs.models.telemetry import TelemetryRollup, TelemetryRollupResolution

PARENT = "labs_telemetryreading"
DEFAULT_PARTITION = f"{PARENT}_default"
RAW_RETENTION = timedelta(days=7)
ROLLUP_RETENTION = {
    TelemetryRollupResolution.MINUTE: timedelta(days=30),
    TelemetryRollupResolution.HOUR: timedelta(days=730),
}
DAYS_AHEAD = 7
#: Ingest accepts readings at most this old, so a reading never lands in an older bucket.
LATE_READING_LIMIT = timedelta(days=1)
_UNITS = {TelemetryRollupResolution.MINUTE: "minute", TelemetryRollupResolution.HOUR: "hour"}


@dataclass(frozen=True, slots=True)
class RawReading:
    observed_at: datetime
    received_at: datetime
    channel_id: int
    target_id: int
    metric_id: str
    value: Decimal
    room_id: int
    station_id: int | None
    source_id: int
    gateway_id: int
    sample_id: UUID
    profile_version: str = ""


_INSERT = f"""
INSERT INTO {PARENT} (observed_at, received_at, channel_id, target_id, metric_id, value, room_id, station_id,
                      source_id, gateway_id, sample_id, profile_version)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (channel_id, sample_id, observed_at) DO NOTHING
"""


def record_readings(readings: Iterable[RawReading]) -> None:
    rows = [
        (
            r.observed_at,
            r.received_at,
            r.channel_id,
            r.target_id,
            r.metric_id,
            r.value,
            r.room_id,
            r.station_id,
            r.source_id,
            r.gateway_id,
            r.sample_id,
            r.profile_version[:64],
        )
        for r in readings
    ]
    if rows:
        with connection.cursor() as cursor:
            cursor.executemany(_INSERT, rows)


def partition_name(day: date) -> str:
    return f"{PARENT}_p{day:%Y%m%d}"


def _bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=UTC)
    return start, start + timedelta(days=1)


def existing_partitions() -> dict[str, date]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT child.relname FROM pg_inherits
            JOIN pg_class parent ON parent.oid = pg_inherits.inhparent
            JOIN pg_class child ON child.oid = pg_inherits.inhrelid
            WHERE parent.relname = %s
            """,
            [PARENT],
        )
        names = [row[0] for row in cursor.fetchall()]
    prefix = f"{PARENT}_p"
    return {
        name: datetime.strptime(name.removeprefix(prefix), "%Y%m%d").date()
        for name in names
        if name.startswith(prefix)
    }


def ensure_partitions(*, today: date | None = None, days_ahead: int = DAYS_AHEAD) -> list[str]:
    """Create day partitions from yesterday to `days_ahead` days ahead; return the names created."""
    today = today or timezone.now().astimezone(UTC).date()
    have = existing_partitions()
    created = []
    for offset in range(-1, days_ahead + 1):
        day = today + timedelta(days=offset)
        name = partition_name(day)
        if name in have:
            continue
        start, end = _bounds(day)
        with transaction.atomic(), connection.cursor() as cursor:
            # Blocks ingest for the move only; the default partition is normally empty.
            cursor.execute(f"LOCK TABLE {PARENT} IN SHARE ROW EXCLUSIVE MODE")
            cursor.execute(f'CREATE TABLE "{name}" (LIKE {PARENT} INCLUDING DEFAULTS INCLUDING CONSTRAINTS)')
            cursor.execute(
                f'INSERT INTO "{name}" SELECT * FROM {DEFAULT_PARTITION} WHERE observed_at >= %s AND observed_at < %s',
                [start, end],
            )
            cursor.execute(
                f"DELETE FROM {DEFAULT_PARTITION} WHERE observed_at >= %s AND observed_at < %s", [start, end]
            )
            cursor.execute(
                f"ALTER TABLE {PARENT} ATTACH PARTITION \"{name}\" FOR VALUES FROM ('{start.isoformat()}') "
                f"TO ('{end.isoformat()}')"
            )
        created.append(name)
    return created


def default_partition_rows() -> int:
    """Rows outside every day partition; should be 0 (monitored by the maintenance job's result)."""
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT count(*) FROM {DEFAULT_PARTITION}")
        return cursor.fetchone()[0]


_ROLLUP = f"""
WITH received AS (
    SELECT channel_id, metric_id, date_trunc(%(unit)s, observed_at AT TIME ZONE 'UTC') AS bucket
    FROM {PARENT}
    WHERE received_at >= %(since)s AND observed_at >= %(oldest)s
    GROUP BY 1, 2, 3
),
touched AS (
    SELECT channel_id, bucket FROM received
    UNION
    -- A counter's next bucket starts from this bucket's last reading, so it is recomputed too.
    SELECT received.channel_id, received.bucket + ('1 ' || %(unit)s)::interval
    FROM received JOIN labs_metricdefinition m ON m.key = received.metric_id
    WHERE m.kind = 'counter'
),
steps AS (
    SELECT r.channel_id, r.target_id, r.metric_id, r.observed_at, r.value, t.bucket,
           lag(r.value) OVER (PARTITION BY r.channel_id, t.bucket ORDER BY r.observed_at) AS previous
    FROM {PARENT} r
    JOIN touched t
      ON t.channel_id = r.channel_id AND date_trunc(%(unit)s, r.observed_at AT TIME ZONE 'UTC') = t.bucket
    WHERE r.observed_at >= %(oldest_bucket)s
),
grouped AS (
    SELECT s.channel_id, s.bucket,
           (array_agg(s.target_id ORDER BY s.observed_at DESC))[1] AS target_id,
           (array_agg(s.metric_id ORDER BY s.observed_at DESC))[1] AS metric_id,
           min(s.value) AS min, max(s.value) AS max, round(avg(s.value), 4) AS avg,
           (array_agg(s.value ORDER BY s.observed_at DESC))[1] AS last,
           (array_agg(s.value ORDER BY s.observed_at))[1] AS first,
           sum(CASE WHEN s.previous IS NULL THEN 0
                    WHEN s.value >= s.previous THEN s.value - s.previous
                    ELSE s.value END) AS rise,
           count(*) AS count
    FROM steps s
    GROUP BY s.channel_id, s.bucket
)
INSERT INTO labs_telemetryrollup
    (channel_id, target_id, metric_id, resolution, bucket_start, min, max, avg, last, delta, count)
SELECT g.channel_id, g.target_id, g.metric_id, %(resolution)s, g.bucket AT TIME ZONE 'UTC',
       g.min, g.max, g.avg, g.last,
       CASE WHEN m.kind = 'counter' THEN
           g.rise + CASE WHEN before.value IS NULL THEN 0
                         WHEN g.first >= before.value THEN g.first - before.value
                         ELSE g.first END
       END,
       g.count
FROM grouped g
JOIN labs_metricdefinition m ON m.key = g.metric_id
LEFT JOIN LATERAL (
    SELECT p.value FROM {PARENT} p
    WHERE m.kind = 'counter' AND p.channel_id = g.channel_id
      AND p.observed_at < g.bucket AT TIME ZONE 'UTC'
      AND p.observed_at >= (g.bucket AT TIME ZONE 'UTC') - interval '1 hour'
    ORDER BY p.observed_at DESC
    LIMIT 1
) before ON true
ON CONFLICT (channel_id, resolution, bucket_start) DO UPDATE SET
    target_id = EXCLUDED.target_id, metric_id = EXCLUDED.metric_id, min = EXCLUDED.min, max = EXCLUDED.max,
    avg = EXCLUDED.avg, last = EXCLUDED.last, delta = EXCLUDED.delta, count = EXCLUDED.count
"""


def roll_up(*, resolution: str, since: datetime, now: datetime | None = None) -> int:
    """Rebuild every `resolution` bucket that holds a reading received at or after `since`."""
    now = now or timezone.now()
    oldest = now - LATE_READING_LIMIT - timedelta(minutes=5)
    unit = _UNITS[TelemetryRollupResolution(resolution)]
    params: dict[str, Any] = {
        "unit": unit,
        "since": since,
        "oldest": oldest,
        "oldest_bucket": oldest - timedelta(hours=1),
        "resolution": resolution,
    }
    with connection.cursor() as cursor:
        cursor.execute(_ROLLUP, params)
        return cursor.rowcount


@dataclass(frozen=True, slots=True)
class RetentionResult:
    partitions_dropped: list[str]
    rollups_deleted: int


def apply_retention(*, now: datetime | None = None, batch_size: int = 5000) -> RetentionResult:
    now = now or timezone.now()
    raw_cutoff = (now - RAW_RETENTION).astimezone(UTC).date()
    dropped = []
    for name, day in sorted(existing_partitions().items(), key=lambda item: item[1]):
        if day < raw_cutoff:
            with connection.cursor() as cursor:
                cursor.execute(f'DROP TABLE IF EXISTS "{name}"')
            dropped.append(name)
    deleted = 0
    for resolution, keep in ROLLUP_RETENTION.items():
        cutoff = now - keep
        while True:
            ids = list(
                TelemetryRollup.objects.filter(resolution=resolution, bucket_start__lt=cutoff).values_list(
                    "pk", flat=True
                )[:batch_size]
            )
            if not ids:
                break
            deleted += TelemetryRollup.objects.filter(pk__in=ids).delete()[0]
    return RetentionResult(partitions_dropped=dropped, rollups_deleted=deleted)


__all__ = [
    "RAW_RETENTION",
    "ROLLUP_RETENTION",
    "RawReading",
    "RetentionResult",
    "apply_retention",
    "default_partition_rows",
    "ensure_partitions",
    "existing_partitions",
    "partition_name",
    "record_readings",
    "roll_up",
]
