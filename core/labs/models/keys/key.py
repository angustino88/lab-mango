"""A physical key kept in one locker slot."""

from django.db import models
from django.db.models import Q
from model_utils.models import TimeStampedModel

from .locker import KeySlot


class LabKey(TimeStampedModel):
    """A key users reserve and operators hand out. ``code`` is the label on the key tag (stored upper case).

    ``is_enabled`` stops new reservations and walk-in checkouts; existing records are untouched.
    """

    slot = models.OneToOneField(KeySlot, related_name="key", on_delete=models.PROTECT)
    code = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    category = models.CharField(max_length=40, blank=True, default="")
    is_enabled = models.BooleanField(default=True)

    class Meta:
        app_label = "labs"
        ordering = ("code",)
        constraints = [
            models.CheckConstraint(condition=~Q(code=""), name="lab_key_code_not_blank"),
        ]

    def __str__(self) -> str:
        return self.code
