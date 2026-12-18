"""Fair-use limits for bench bookings (P2.4). No row means no limit, which is the behaviour before P2.4.

The row for a bench's type applies to bookings on that type; otherwise the row without a type (the global
default) applies. A null field means "no limit" for that rule. Coordinators (``bench_booking.manage_any``) are
not limited. Enforced by ``bench_bookings.application.limits`` under a per-user advisory lock.
"""

from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from model_utils.models import TimeStampedModel

from core.common.models import UserStampedModel


class BenchBookingLimit(TimeStampedModel, UserStampedModel):
    bench_type = models.OneToOneField(
        "labs.BenchType",
        related_name="booking_limit",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        help_text="Empty: the default for benches whose type has no row of its own.",
    )
    max_horizon_days = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)], help_text="How many days ahead a booking may start."
    )
    max_active_bookings = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text="Upcoming or running bookings one person may hold on benches this rule covers.",
    )
    max_hours_per_week = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text="Booked hours one person may hold per calendar week (Monday to Sunday, local time).",
    )

    def __str__(self) -> str:
        return f"Booking limits: {self.bench_type or 'all benches'}"

    class Meta:
        app_label = "labs"
        constraints = [
            # One default row (bench_type empty); the one-to-one already makes each type unique.
            models.UniqueConstraint(
                fields=("bench_type",), name="bench_booking_limit_one_default", nulls_distinct=False
            ),
            models.CheckConstraint(
                condition=(
                    (Q(max_horizon_days__isnull=True) | Q(max_horizon_days__gte=1))
                    & (Q(max_active_bookings__isnull=True) | Q(max_active_bookings__gte=1))
                    & (Q(max_hours_per_week__isnull=True) | Q(max_hours_per_week__gte=1))
                ),
                name="bench_booking_limit_positive",
            ),
        ]
