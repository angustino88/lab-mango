"""Support team (queue / resolver group) model."""

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.service_desk.contracts import ASSIGNMENT_STRATEGY_CHOICES, AssignmentStrategy


class ServiceDeskTeam(models.Model):
    """Resolver group that owns a queue of tickets (e.g. "CAN Tooling", "Lab Infrastructure")."""

    name = models.CharField(max_length=100)
    code = models.SlugField(max_length=50, help_text="Stable machine-readable identifier used by the options API.")
    description = models.TextField(blank=True, default="")
    lead = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="led_service_desk_teams",
        help_text="Receives SLA breach escalations for tickets owned by this team.",
    )
    members = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="service_desk_teams",
        help_text="Agents who work this team's queue and are notified about new tickets.",
    )
    assignment_strategy = models.CharField(
        max_length=20,
        choices=ASSIGNMENT_STRATEGY_CHOICES,
        default=AssignmentStrategy.MANUAL.value,
        db_default=AssignmentStrategy.MANUAL.value,  # rows inserted by the previous app version during rollout
        help_text="How new unassigned tickets routed to this team get an assignee among its members.",
    )
    max_open_tickets_per_member = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Automatic assignment skips members who already hold this many open tickets (empty: no cap).",
    )
    last_auto_assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        editable=False,
        help_text="Round-robin cursor: the member who received the team's last automatic assignment.",
    )
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Service Desk Team"
        verbose_name_plural = "Service Desk Teams"
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["code"],
                condition=Q(is_active=True),
                name="unique_active_sd_team_code",
            ),
            models.UniqueConstraint(
                fields=["name"],
                condition=Q(is_active=True),
                name="unique_active_sd_team_name",
            ),
            models.CheckConstraint(
                condition=Q(assignment_strategy__in=[s.value for s in AssignmentStrategy]),
                name="sd_team_assignment_strategy_valid",
            ),
            models.CheckConstraint(
                condition=Q(max_open_tickets_per_member__isnull=True) | Q(max_open_tickets_per_member__gte=1),
                name="sd_team_max_open_tickets_positive",
            ),
        ]

    def __str__(self) -> str:
        return self.name
