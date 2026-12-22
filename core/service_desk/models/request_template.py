"""Request templates: guided forms for common requests."""

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.service_desk.contracts import TICKET_TYPE_CHOICES, TicketType


class RequestTemplate(models.Model):
    """Admin-defined request form with its questions, fulfilment checklist and optional approvers."""

    name = models.CharField(max_length=100)
    code = models.SlugField(max_length=50, unique=True, help_text="Stable machine-readable identifier.")
    description = models.TextField(blank=True, default="", help_text="Shown to requesters when they pick a request.")
    ticket_type = models.CharField(
        max_length=20, choices=TICKET_TYPE_CHOICES, default=TicketType.SERVICE_REQUEST.value
    )
    category = models.ForeignKey(
        "service_desk.TicketCategory", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    priority = models.ForeignKey(
        "service_desk.TicketPriority",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Used when neither a priority nor impact and urgency are given.",
    )
    team = models.ForeignKey(
        "service_desk.ServiceDeskTeam", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    fields = models.JSONField(
        default=list,
        blank=True,
        help_text='Questions: [{"key", "label", "type", "is_required", "help_text", "options": [..]}].',
    )
    checklist = models.JSONField(default=list, blank=True, help_text='Steps copied to every ticket: ["text", ...].')
    approvers = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="+",
        help_text="Any one of them must approve before work starts. Empty: no approval.",
    )
    is_active = models.BooleanField(default=True, db_index=True)
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Request Template"
        verbose_name_plural = "Request Templates"
        ordering = ["sort_order", "name", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(ticket_type__in=[t.value for t in TicketType]), name="request_template_type_valid"
            ),
        ]

    def __str__(self) -> str:
        return self.name
