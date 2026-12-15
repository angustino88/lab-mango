"""Key reservations: a calendar claim on a key, separate from custody (``KeyLoan``)."""

from django.conf import settings
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateTimeRangeField, RangeOperators
from django.db import models
from django.db.models import F, Func, Q
from model_utils.models import TimeStampedModel

from .key import LabKey


class KeyBooking(TimeStampedModel):
    """A reservation of one key over the half-open interval ``[starts_at, ends_at)``.

    Active reservations of a key never overlap (``key_booking_no_overlap``, needs ``btree_gist``, installed by
    ``0001_initial``). Cancelling sets ``cancelled_at``; the row is kept for history. The owner is cleared when
    the user account is deleted, the reservation stays.
    """

    key = models.ForeignKey(LabKey, related_name="bookings", on_delete=models.PROTECT)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, related_name="key_bookings", on_delete=models.SET_NULL, null=True
    )
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = "labs"
        ordering = ("starts_at", "id")
        constraints = [
            models.CheckConstraint(condition=Q(ends_at__gt=F("starts_at")), name="key_booking_positive_interval"),
            ExclusionConstraint(
                name="key_booking_no_overlap",
                expressions=[
                    ("key", RangeOperators.EQUAL),
                    (
                        Func("starts_at", "ends_at", function="TSTZRANGE", output_field=DateTimeRangeField()),
                        RangeOperators.OVERLAPS,
                    ),
                ],
                condition=Q(cancelled_at__isnull=True),
            ),
        ]
        indexes = [
            # Per-user cap and "my bookings": active reservations of one owner by end time.
            models.Index(
                fields=("owner", "ends_at"), condition=Q(cancelled_at__isnull=True), name="key_booking_owner_end_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"Key booking {self.pk}"
