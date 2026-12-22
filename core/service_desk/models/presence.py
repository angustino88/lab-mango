"""Who has a ticket open right now."""

from django.conf import settings
from django.db import models


class TicketPresence(models.Model):
    """Last heartbeat of one agent on one ticket. Rows older than a minute mean nothing."""

    ticket = models.ForeignKey("service_desk.Ticket", on_delete=models.CASCADE, related_name="presences")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    is_replying = models.BooleanField(default=False)
    seen_at = models.DateTimeField(db_index=True)

    class Meta:
        verbose_name = "Ticket Presence"
        verbose_name_plural = "Ticket Presences"
        constraints = [models.UniqueConstraint(fields=["ticket", "user"], name="ticket_presence_once_per_user")]

    def __str__(self) -> str:
        return f"{self.user_id} on {self.ticket_id}"
