"""Warning and critical bands per metric, and the level each target was last evaluated at (proposal §7.5)."""

from django.db import models
from django.db.models import F, Q
from django.utils.translation import gettext_lazy as _
from model_utils.models import TimeStampedModel

from core.common.models import UserStampedModel

from .reference_data import MetricDefinition
from .target import TelemetryTarget


class ThresholdRelativeTo(models.TextChoices):
    ABSOLUTE = "", _("Absolute (metric unit)")
    POWER_CAPACITY = "power_capacity", _("Percent of the target's power capacity")


class TelemetryLevel(models.TextChoices):
    OK = "ok", _("OK")
    WARNING = "warning", _("Warning")
    CRITICAL = "critical", _("Critical")
    UNKNOWN = "unknown", _("Unknown")


_BOUNDS = ("critical_low", "warning_low", "warning_high", "critical_high")


def _ordered(low: str, high: str) -> Q:
    return Q(**{f"{low}__isnull": True}) | Q(**{f"{high}__isnull": True}) | Q(**{f"{low}__lte": F(high)})


class TelemetryThreshold(TimeStampedModel, UserStampedModel):
    """Bands for one metric: a default (`target` empty) or an override for one room, station, bench or item.

    The most specific row wins: the target's own, then its station's, then its room's, then the default. Bounds
    are in the metric's unit, or percentages of the target's `power_capacity_w` when `relative_to` is
    `power_capacity` (rooms and stations have one). Any bound may be empty. Database checks keep the four bounds
    ordered and allow one row per (metric, target), the default included (`NULLS NOT DISTINCT`).
    Owner: telemetry feature.
    """

    metric = models.ForeignKey(MetricDefinition, on_delete=models.PROTECT, related_name="thresholds")
    target = models.ForeignKey(
        TelemetryTarget, on_delete=models.CASCADE, null=True, blank=True, related_name="thresholds"
    )
    relative_to = models.CharField(
        max_length=16, choices=ThresholdRelativeTo.choices, blank=True, default=ThresholdRelativeTo.ABSOLUTE
    )
    critical_low = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    warning_low = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    warning_high = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    critical_high = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)

    class Meta:
        app_label = "labs"
        constraints = [
            models.UniqueConstraint(
                fields=["metric", "target"], nulls_distinct=False, name="telemetry_threshold_metric_target_uniq"
            ),
            *[
                models.CheckConstraint(condition=_ordered(low, high), name=f"telemetry_threshold_{low}_le_{high}")
                for index, low in enumerate(_BOUNDS)
                for high in _BOUNDS[index + 1 :]
            ],
            models.CheckConstraint(
                condition=Q(critical_low__isnull=False)
                | Q(warning_low__isnull=False)
                | Q(warning_high__isnull=False)
                | Q(critical_high__isnull=False),
                name="telemetry_threshold_has_bound",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.metric_id}@{self.target_id or 'default'}"


class TelemetryTargetLevel(models.Model):
    """The level a target was last evaluated at, so only a change is published or alerted (§7.4, §12).

    Separate from any resource's lifecycle status (AGENTS.md rule 2). Written only by the level evaluation
    (`features/telemetry/application/levels.py`) under `select_for_update`. Owner: telemetry feature.
    """

    target = models.OneToOneField(TelemetryTarget, on_delete=models.CASCADE, related_name="level_state")
    level = models.CharField(max_length=16, choices=TelemetryLevel.choices, default=TelemetryLevel.UNKNOWN)
    changed_at = models.DateTimeField()
    evaluated_at = models.DateTimeField()

    class Meta:
        app_label = "labs"

    def __str__(self) -> str:
        return f"{self.target_id}:{self.level}"
