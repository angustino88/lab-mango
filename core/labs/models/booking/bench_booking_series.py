"""A recurring bench booking: the rule a user asked for, expanded into ordinary ``BenchBooking`` rows.

Every occurrence is a normal booking linked by ``BenchBooking.series``, so the bench exclusion constraint,
approval rules, reminders and the agent check-in apply to each one unchanged. The series row only records the
rule and who asked; it has no status of its own (an occurrence's status is the booking's status).
"""

from datetime import timedelta

from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import F, Q
from model_utils.models import TimeStampedModel

from core.common.models import UserStampedModel

MAX_SERIES_SPAN = timedelta(days=183)
MAX_SERIES_OCCURRENCES = 100
MAX_INTERVAL_WEEKS = 4


class BenchBookingSeries(TimeStampedModel, UserStampedModel):
    bench = models.ForeignKey("labs.Bench", related_name="booking_series", on_delete=models.PROTECT)
    project = models.ForeignKey(
        "labs.LabProject", related_name="bench_booking_series", on_delete=models.SET_NULL, null=True, blank=True
    )
    reason = models.TextField(blank=True, default="")
    weekdays = ArrayField(
        models.PositiveSmallIntegerField(),
        help_text="ISO weekdays the series repeats on: 1 = Monday ... 7 = Sunday.",
    )
    interval_weeks = models.PositiveSmallIntegerField(default=1, help_text="1 = every week, 2 = every other week.")
    starts_on = models.DateField(help_text="First date the rule may produce, in time_zone.")
    ends_on = models.DateField(help_text="Last date the rule may produce, in time_zone (inclusive).")
    start_time = models.TimeField()
    end_time = models.TimeField()
    time_zone = models.CharField(max_length=64)
    idempotency_key = models.UUIDField(null=True, blank=True)
    request_hash = models.CharField(max_length=64, blank=True, default="")

    def __str__(self) -> str:
        return f"Series {self.pk}: {self.bench} {self.starts_on}..{self.ends_on}"

    class Meta:
        app_label = "labs"
        ordering = ("-created",)
        constraints = [
            models.CheckConstraint(condition=Q(end_time__gt=F("start_time")), name="bench_series_valid_times"),
            models.CheckConstraint(condition=Q(ends_on__gte=F("starts_on")), name="bench_series_valid_dates"),
            models.CheckConstraint(
                condition=Q(ends_on__lte=F("starts_on") + MAX_SERIES_SPAN), name="bench_series_max_span"
            ),
            models.CheckConstraint(
                condition=Q(interval_weeks__gte=1, interval_weeks__lte=MAX_INTERVAL_WEEKS),
                name="bench_series_valid_interval",
            ),
            models.CheckConstraint(condition=~Q(weekdays=[]), name="bench_series_has_weekdays"),
            # Race guard for a retried create (Idempotency-Key): one series per creator and key.
            models.UniqueConstraint(
                fields=("creator", "idempotency_key"),
                condition=Q(idempotency_key__isnull=False),
                name="bench_series_creator_key_uniq",
            ),
        ]
