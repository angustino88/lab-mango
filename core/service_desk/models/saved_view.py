"""Personal saved filters of the ticket queue."""

from django.conf import settings
from django.db import models
from django.db.models.functions import Lower


class TicketSavedView(models.Model):
    """A named queue filter that belongs to one user."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="service_desk_saved_views"
    )
    name = models.CharField(max_length=60)
    query = models.CharField(max_length=1000, help_text="Queue page query string, without the leading '?'.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Ticket Saved View"
        verbose_name_plural = "Ticket Saved Views"
        ordering = ["name", "id"]
        constraints = [models.UniqueConstraint("user", Lower("name"), name="saved_view_name_per_user")]

    def __str__(self) -> str:
        return self.name
