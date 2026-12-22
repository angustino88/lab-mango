"""Fulfilment checklist of a ticket."""

from django.conf import settings
from django.db import models
from django.db.models import Q


class TicketChecklistItem(models.Model):
    """One fulfilment step, copied from the request template when the ticket is created."""

    ticket = models.ForeignKey("service_desk.Ticket", on_delete=models.CASCADE, related_name="checklist_items")
    position = models.PositiveSmallIntegerField()
    text = models.CharField(max_length=255)
    done_at = models.DateTimeField(null=True, blank=True)
    done_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        verbose_name = "Ticket Checklist Item"
        verbose_name_plural = "Ticket Checklist Items"
        ordering = ["position", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ticket", "position"], name="ticket_checklist_position"),
            models.CheckConstraint(
                condition=Q(done_by__isnull=True) | Q(done_at__isnull=False),
                name="ticket_checklist_done_by_needs_time",
            ),
        ]

    def __str__(self) -> str:
        return self.text
