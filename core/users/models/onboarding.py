"""Per-user progress through a Get Started guide track (one row per user and track).

The onboarding status is its own state machine. It is never mixed with ``User.is_active`` or any Labs
resource, booking or assignment status (AGENTS.md rule 2).
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _


class UserOnboardingTrack(models.Model):
    class TrackKey(models.TextChoices):
        MEMBER_V1 = "member_v1", _("Lab member guide")
        COORD_V1 = "coord_v1", _("Lab coordinator guide")
        FINANCE_V1 = "finance_v1", _("Lab finance guide")
        ADMIN_V1 = "admin_v1", _("Lab administrator guide")

    class Status(models.TextChoices):
        NOT_STARTED = "not_started", _("Not started")
        IN_PROGRESS = "in_progress", _("In progress")
        COMPLETED = "completed", _("Completed")
        DISMISSED = "dismissed", _("Dismissed")

    #: Most step keys one track keeps; the guide's tracks have far fewer.
    MAX_STEPS = 64

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="onboarding_tracks",
    )
    track_key = models.CharField(max_length=32, choices=TrackKey.choices)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.NOT_STARTED)
    completed_steps = models.JSONField(
        default=list,
        blank=True,
        help_text=_("Stable keys of the guide's modules this person finished, in the order they finished them."),
    )
    rules_acknowledged_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=_("When this person confirmed they read the lab rules at the end of the guide."),
    )
    completed_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("onboarding track")
        verbose_name_plural = _("onboarding tracks")
        ordering = ("user_id", "track_key")
        constraints = [
            models.UniqueConstraint(fields=("user", "track_key"), name="users_onboarding_one_row_per_track"),
            models.CheckConstraint(
                condition=Q(track_key__in=["member_v1", "coord_v1", "finance_v1", "admin_v1"]),
                name="users_onboarding_valid_track_key",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["not_started", "in_progress", "completed", "dismissed"]),
                name="users_onboarding_valid_status",
            ),
            models.CheckConstraint(
                condition=(Q(status="completed") & Q(completed_at__isnull=False))
                | (~Q(status="completed") & Q(completed_at__isnull=True)),
                name="users_onboarding_completed_has_time",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} {self.track_key}: {self.status}"
