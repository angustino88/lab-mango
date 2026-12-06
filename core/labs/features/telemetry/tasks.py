"""Scheduled telemetry jobs. Each is idempotent and bounded; see the application module each one calls."""

from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from core.labs.features.telemetry.application.health import sweep_connectivity
from core.labs.features.telemetry.application.levels import evaluate_levels
from core.labs.features.telemetry.application.storage import (
    apply_retention,
    default_partition_rows,
    ensure_partitions,
    roll_up,
)
from core.labs.models.telemetry import TelemetryRollupResolution

#: Overlap with the previous run so a delayed beat tick never skips readings (reruns are harmless).
ROLLUP_LOOKBACK = {
    TelemetryRollupResolution.MINUTE: timedelta(minutes=3),
    TelemetryRollupResolution.HOUR: timedelta(minutes=8),
}


@shared_task(name="labs.telemetry.maintain_storage")
def maintain_telemetry_storage_task() -> dict:
    """Create day partitions ahead, drop expired days and rollups, report rows in the default partition."""
    created = ensure_partitions()
    retention = apply_retention()
    return {
        "partitions_created": created,
        "partitions_dropped": retention.partitions_dropped,
        "rollups_deleted": retention.rollups_deleted,
        "default_partition_rows": default_partition_rows(),
    }


@shared_task(name="labs.telemetry.roll_up_minutes")
def roll_up_minutes_task() -> int:
    return roll_up(
        resolution=TelemetryRollupResolution.MINUTE,
        since=timezone.now() - ROLLUP_LOOKBACK[TelemetryRollupResolution.MINUTE],
    )


@shared_task(name="labs.telemetry.roll_up_hours")
def roll_up_hours_task() -> int:
    return roll_up(
        resolution=TelemetryRollupResolution.HOUR,
        since=timezone.now() - ROLLUP_LOOKBACK[TelemetryRollupResolution.HOUR],
    )


@shared_task(name="labs.telemetry.evaluate_levels")
def evaluate_levels_task() -> int:
    """Store each target's level; publish and alert on changes. Nudged after ingest, and run by the sweep."""
    return len(evaluate_levels())


@shared_task(name="labs.telemetry.sweep")
def sweep_telemetry_task() -> dict:
    """Every minute: connectivity changes (data stopping included) and levels going unknown."""
    return {"connectivity_changes": len(sweep_connectivity()), "level_changes": len(evaluate_levels())}


__all__ = (
    "evaluate_levels_task",
    "maintain_telemetry_storage_task",
    "roll_up_hours_task",
    "roll_up_minutes_task",
    "sweep_telemetry_task",
)
