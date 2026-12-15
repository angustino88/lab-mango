"""Physical key lockers and their numbered slots (feature owner: ``core.labs.features.keys``)."""

from django.db import models
from django.db.models import Q
from model_utils.models import TimeStampedModel

MAX_SLOTS_PER_LOCKER = 500


class KeyLocker(TimeStampedModel):
    """A key cabinet. ``room`` scopes it to a lab room; ``location`` is a free-text hint (wall, door)."""

    name = models.CharField(max_length=100, unique=True)
    room = models.ForeignKey(
        "labs.Room",
        related_name="key_lockers",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text="Lab room the locker is installed in. Unset when the room is removed.",
    )
    location = models.CharField(max_length=120, blank=True, default="")

    class Meta:
        app_label = "labs"
        ordering = ("name", "id")

    def __str__(self) -> str:
        return self.name


class KeySlot(models.Model):
    """One numbered position in a locker; holds at most one key (``LabKey.slot``)."""

    locker = models.ForeignKey(KeyLocker, related_name="slots", on_delete=models.PROTECT)
    number = models.PositiveSmallIntegerField(help_text="Position printed on the locker, starting at 1.")

    class Meta:
        app_label = "labs"
        ordering = ("locker", "number")
        constraints = [
            models.UniqueConstraint(fields=("locker", "number"), name="key_slot_locker_number_uniq"),
            models.CheckConstraint(
                condition=Q(number__gte=1, number__lte=MAX_SLOTS_PER_LOCKER), name="key_slot_number_range"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.locker_id}/{self.number}"
