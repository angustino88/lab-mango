"""Support status transition model."""

from django.db import models


class TicketStatusTransition(models.Model):
    """Allowed transition between two ticket statuses."""

    from_status = models.ForeignKey(
        "service_desk.TicketStatus",
        on_delete=models.PROTECT,
        related_name="outgoing_transitions",
    )
    to_status = models.ForeignKey(
        "service_desk.TicketStatus",
        on_delete=models.PROTECT,
        related_name="incoming_transitions",
    )
    allowed_roles = models.JSONField(
        default=list,
        help_text="List of roles allowed to trigger this transition, e.g. ['agent', 'admin'].",
    )
    requires_reason = models.BooleanField(
        default=False,
        help_text="Whether this transition requires a reason from the actor.",
    )
    requires_resolution = models.BooleanField(
        default=False,
        help_text="Whether this transition requires a resolution summary.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Ticket Status Transition"
        verbose_name_plural = "Ticket Status Transitions"
        ordering = ["from_status__sort_order", "to_status__sort_order", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["from_status", "to_status"],
                name="unique_ticket_status_transition",
            )
        ]

    def __str__(self) -> str:
        return f"{self.from_status.name} -> {self.to_status.name}"
