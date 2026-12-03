"""Reading history: raw readings (partitioned by day) and per-channel rollups (proposal §6.6, §6.7)."""

from django.db import models
from django.db.models import F, Q
from django.utils.translation import gettext_lazy as _

from .channel import TelemetryChannel
from .device import TelemetryDevice
from .reference_data import MetricDefinition
from .target import TelemetryTarget


class TelemetryReadingQuality(models.TextChoices):
    OK = "ok", _("OK")
    SUSPECT = "suspect", _("Suspect")


class TelemetryReading(models.Model):
    """One accepted `ok` reading of one channel: append-only history (proposal §6.6).

    The table is range-partitioned by `observed_at` (one partition per UTC day plus a default partition) and
    is created and maintained in SQL, so Django does not manage it (`managed = False`; see
    `core/labs/migrations/0008_telemetry_history.py` and `features/telemetry/application/storage.py`).
    PostgreSQL requires the partition key in every unique key, hence the `(observed_at, id)` primary key and
    `UNIQUE (channel_id, sample_id, observed_at)`, which makes a replayed sample a no-op. Per-metric range
    checks mirror `TelemetryLatest`. Ids are not foreign-key constraints in the database (append-only snapshot
    written only by ingest after resolving every id; see the migration). `target`, `room` and `station` are the
    attribution at `observed_at`
    (binding + placement), kept so history never moves when a sensor is moved later. Channels that did not
    answer are not stored here (only in `TelemetryLatest.status`). Rows are written only by gateway ingest and
    removed only by dropping whole expired partitions. Owner: telemetry feature.
    """

    pk = models.CompositePrimaryKey("observed_at", "id")
    id = models.BigIntegerField()
    observed_at = models.DateTimeField()
    received_at = models.DateTimeField()
    channel = models.ForeignKey(TelemetryChannel, on_delete=models.DO_NOTHING, related_name="+", db_constraint=False)
    target = models.ForeignKey(TelemetryTarget, on_delete=models.DO_NOTHING, related_name="+", db_constraint=False)
    metric = models.ForeignKey(MetricDefinition, on_delete=models.DO_NOTHING, related_name="+", db_constraint=False)
    value = models.DecimalField(max_digits=14, decimal_places=4)
    room = models.ForeignKey("labs.Room", on_delete=models.DO_NOTHING, related_name="+", db_constraint=False)
    station = models.ForeignKey(
        "labs.Station", on_delete=models.DO_NOTHING, related_name="+", null=True, db_constraint=False
    )
    source = models.ForeignKey(TelemetryDevice, on_delete=models.DO_NOTHING, related_name="+", db_constraint=False)
    gateway = models.ForeignKey(TelemetryDevice, on_delete=models.DO_NOTHING, related_name="+", db_constraint=False)
    sample_id = models.UUIDField()
    profile_version = models.CharField(max_length=64, blank=True, default="")
    quality = models.CharField(
        max_length=16, choices=TelemetryReadingQuality.choices, default=TelemetryReadingQuality.OK
    )

    class Meta:
        app_label = "labs"
        managed = False
        db_table = "labs_telemetryreading"

    def __str__(self) -> str:
        return f"{self.channel_id}={self.value}@{self.observed_at}"


class TelemetryRollupResolution(models.TextChoices):
    MINUTE = "1m", _("1 minute")
    HOUR = "1h", _("1 hour")


class TelemetryRollup(models.Model):
    """Per-channel min/max/avg/last/count of one time bucket, built from raw readings (proposal §6.7).

    Keyed per channel, not per target: several channels on one target (two meters on one station) are combined
    at read time with the metric's `combine` (power summed, temperature averaged), which an average per target
    could not do. `target` and `metric` are copied from the bucket's newest reading for filtering. Upserted
    idempotently by the rollup job (`UNIQUE (channel, resolution, bucket_start)`); `1m` rows are kept 30 days
    and `1h` rows two years (retention job). `delta` is the counter increase in the bucket (counters only).
    Owner: telemetry feature.
    """

    channel = models.ForeignKey(TelemetryChannel, on_delete=models.CASCADE, related_name="rollups")
    target = models.ForeignKey(TelemetryTarget, on_delete=models.PROTECT, related_name="rollups")
    metric = models.ForeignKey(MetricDefinition, on_delete=models.PROTECT, related_name="rollups")
    resolution = models.CharField(max_length=4, choices=TelemetryRollupResolution.choices)
    bucket_start = models.DateTimeField()
    min = models.DecimalField(max_digits=14, decimal_places=4)
    max = models.DecimalField(max_digits=14, decimal_places=4)
    avg = models.DecimalField(max_digits=14, decimal_places=4)
    last = models.DecimalField(max_digits=14, decimal_places=4)
    delta = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    count = models.PositiveIntegerField()

    class Meta:
        app_label = "labs"
        constraints = [
            models.UniqueConstraint(
                fields=["channel", "resolution", "bucket_start"], name="telemetry_rollup_channel_bucket_uniq"
            ),
            models.CheckConstraint(
                condition=Q(min__lte=F("avg")) & Q(avg__lte=F("max")) & Q(min__lte=F("last")) & Q(last__lte=F("max")),
                name="telemetry_rollup_ordered",
            ),
            models.CheckConstraint(condition=Q(count__gte=1), name="telemetry_rollup_count_positive"),
        ]
        indexes = [
            models.Index(
                fields=["target", "metric", "resolution", "bucket_start"], name="telemetry_rollup_target_idx"
            ),
            models.Index(fields=["resolution", "bucket_start"], name="telemetry_rollup_bucket_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.channel_id} {self.resolution} {self.bucket_start}"
