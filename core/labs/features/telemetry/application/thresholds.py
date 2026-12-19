"""Create, change and remove warning/critical bands (proposal §7.5).

Race guards: one row per (metric, target), the default included, is a unique constraint (`NULLS NOT DISTINCT`);
bound ordering is a database check. Both map to stable errors. Changes take effect on the next level evaluation
and change `thresholds_version`, so open dashboards refetch. Idempotency: an update with the stored values
changes nothing; deleting an already deleted row is a 404.
"""

from dataclasses import dataclass
from decimal import Decimal

from django.db import IntegrityError, transaction

from core.labs.features.telemetry.contracts import TargetRef
from core.labs.features.telemetry.exceptions import ThresholdExists
from core.labs.models.telemetry import MetricDefinition, TelemetryThreshold, ThresholdRelativeTo

from .targets import constraint_name, ensure_target, raise_invalid

_BOUNDS = ("critical_low", "warning_low", "warning_high", "critical_high")


@dataclass(frozen=True, slots=True)
class CreateThresholdInput:
    metric: str
    target: TargetRef | None = None
    relative_to: str = ThresholdRelativeTo.ABSOLUTE
    critical_low: Decimal | None = None
    warning_low: Decimal | None = None
    warning_high: Decimal | None = None
    critical_high: Decimal | None = None


@dataclass(frozen=True, slots=True)
class UpdateThresholdInput:
    threshold_id: int
    changes: dict


def _validate(threshold: TelemetryThreshold) -> None:
    errors: dict[str, str] = {}
    values = [getattr(threshold, name) for name in _BOUNDS]
    if all(value is None for value in values):
        errors["warning_high"] = "Set at least one bound."
    present = [(name, value) for name, value in zip(_BOUNDS, values, strict=True) if value is not None]
    for (low_name, low), (high_name, high) in zip(present, present[1:], strict=False):
        if low > high:
            errors[high_name] = f"Must be at least {low_name.replace('_', ' ')} ({low})."
    if threshold.relative_to == ThresholdRelativeTo.POWER_CAPACITY:
        if threshold.metric_id != "power_w":
            errors["relative_to"] = "Only power can be relative to power capacity."
        elif threshold.target is not None and threshold.target.target_type not in ("room", "station"):
            errors["relative_to"] = "Only rooms and stations have a power capacity."
    if errors:
        raise_invalid(errors)


def _save(threshold: TelemetryThreshold, *, actor) -> TelemetryThreshold:
    _validate(threshold)
    try:
        with transaction.atomic():
            threshold.save(actor=actor)
    except IntegrityError as error:
        if constraint_name(error) == "telemetry_threshold_metric_target_uniq":
            raise ThresholdExists() from error
        raise
    return threshold


@transaction.atomic
def create_threshold(command: CreateThresholdInput, *, actor) -> TelemetryThreshold:
    if not MetricDefinition.objects.filter(pk=command.metric).exists():
        raise_invalid({"metric": "Select an existing metric."})
    threshold = TelemetryThreshold(
        metric_id=command.metric,
        target=ensure_target(command.target, field="target_id") if command.target is not None else None,
        relative_to=command.relative_to,
        **{name: getattr(command, name) for name in _BOUNDS},
    )
    return _save(threshold, actor=actor)


@transaction.atomic
def update_threshold(command: UpdateThresholdInput, *, actor) -> TelemetryThreshold:
    threshold = (
        TelemetryThreshold.objects.select_for_update(of=("self",))
        .select_related("target")
        .get(pk=command.threshold_id)
    )
    allowed = {*_BOUNDS, "relative_to"}
    changed = False
    for name, value in command.changes.items():
        if name in allowed and getattr(threshold, name) != value:
            setattr(threshold, name, value)
            changed = True
    return _save(threshold, actor=actor) if changed else threshold


@transaction.atomic
def delete_threshold(threshold_id: int, *, actor) -> None:
    TelemetryThreshold.objects.select_for_update().get(pk=threshold_id).delete()


__all__ = [
    "CreateThresholdInput",
    "UpdateThresholdInput",
    "create_threshold",
    "delete_threshold",
    "update_threshold",
]
