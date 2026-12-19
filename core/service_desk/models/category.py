"""Service desk ticket category model."""

from django.conf import settings
from django.db import models
from django.db.models import Q


class TicketCategory(models.Model):
    """Admin-defined ticket category."""

    name = models.CharField(max_length=100)
    code = models.SlugField(
        max_length=50,
        blank=True,
        default="",
        help_text="Stable machine-readable identifier (exposed as 'sku' by the options API).",
    )
    description = models.TextField(blank=True, default="")
    default_team = models.ForeignKey(
        "service_desk.ServiceDeskTeam",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="default_categories",
        help_text="Tickets created in this category are routed to this team unless one is specified.",
    )
    default_assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text=(
            "Delegate who receives new unassigned tickets in this category, ahead of the team's automatic "
            "assignment. Skipped while they are inactive or no longer a service desk agent."
        ),
    )
    is_active = models.BooleanField(default=True, db_index=True)
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Ticket Category"
        verbose_name_plural = "Ticket Categories"
        ordering = ["sort_order", "name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["name"],
                condition=Q(is_active=True),
                name="unique_active_ticket_category_name",
            )
        ]

    def __str__(self) -> str:
        return self.name
