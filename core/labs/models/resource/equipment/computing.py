from django.contrib.postgres.indexes import GinIndex
from django.db import models
from model_utils.models import TimeStampedModel

from core.common.models import UserStampedModel


class TechnicalUser(TimeStampedModel, UserStampedModel):
    username = models.CharField(max_length=255, unique=True)

    def __str__(self) -> str:
        return self.username

    class Meta:
        app_label = "labs"
        indexes = [
            GinIndex(fields=["username"], opclasses=["gin_trgm_ops"], name="technical_user_username_idx"),
        ]


class ComputingProfile(TimeStampedModel):
    """Computing columns of one equipment unit; the primary key is the equipment id.

    Exists exactly for units whose category is ``monitored`` (created by the equipment
    commands).
    """

    equipment = models.OneToOneField(
        "labs.Equipment",
        primary_key=True,
        related_name="computing_profile",
        on_delete=models.CASCADE,
    )
    # Reported by the monitoring agent; not collected manually.
    hostname = models.CharField(
        max_length=255,
        blank=True,
        default="",
        db_index=True,
        help_text="DNS name used for remote access; falls back to the SKU when empty.",
    )
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    os_name = models.CharField(max_length=255, blank=True, default="")
    disk_usage = models.JSONField(default=list, blank=True)
    system_info = models.JSONField(default=dict, blank=True)
    technical_user = models.ForeignKey(
        "labs.TechnicalUser",
        related_name="computing_profiles",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
    )

    @property
    def rdp_host(self) -> str:
        """Host name written into the .rdp file (hostname, else the SKU)."""
        return (self.hostname or self.equipment.sku or "").strip()

    class Meta:
        app_label = "labs"
        indexes = [
            GinIndex(
                fields=("os_name",),
                opclasses=("gin_trgm_ops",),
                name="computing_os_name_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"Computing profile of {self.equipment_id}"
