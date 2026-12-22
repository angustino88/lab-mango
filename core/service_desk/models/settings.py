"""System-wide configuration settings for Service Desk."""

from django.conf import settings
from django.db import models

from core.service_desk.contracts import TICKET_TYPE_CHOICES, TicketType

# Images, documents and diagnostic files a requester typically attaches to a lab service desk ticket.
DEFAULT_ALLOWED_EXTENSIONS = [
    # images
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".bmp",
    # documents
    ".pdf",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".ppt",
    ".pptx",
    ".odt",
    ".ods",
    ".odp",
    ".rtf",
    ".md",
    # text, data and logs
    ".txt",
    ".log",
    ".csv",
    ".json",
    ".xml",
    # archives
    ".zip",
]


def default_business_hours() -> list[dict[str, object]]:
    """Monday to Friday, 08:00 to 17:00."""
    return [{"weekday": day, "open_time": "08:00", "close_time": "17:00"} for day in range(5)]


class ServiceDeskSettings(models.Model):
    """Admin-managed singleton configuration for Service Desk."""

    reopen_window_days = models.PositiveIntegerField(
        default=14,
        help_text="Days after resolution during which a requester may reopen a ticket.",
    )
    auto_close_days = models.PositiveIntegerField(
        default=0,
        help_text="Days after resolution before auto-closing a ticket (0 to disable).",
    )
    max_attachment_size_bytes = models.PositiveBigIntegerField(
        default=26214400,
        help_text="Maximum allowed attachment size in bytes (default 25 MB).",
    )
    allowed_attachment_extensions = models.JSONField(
        default=list,
        help_text="List of permitted file extensions with dots, e.g. ['.png', '.pdf'].",
    )
    max_attachments_per_ticket = models.PositiveIntegerField(
        default=10,
        help_text="Maximum number of attachments allowed on a single ticket.",
    )
    comment_edit_window_minutes = models.PositiveIntegerField(
        default=15,
        help_text="Minutes after creation during which an author may edit/delete their comment.",
    )
    requesters_can_set_priority = models.BooleanField(
        default=True,
        help_text="If disabled, requesters describe impact/urgency and the priority is derived (agents still set it).",
    )
    sla_enabled = models.BooleanField(
        default=True,
        help_text="Compute SLA deadlines and flag breaches from the priority targets.",
    )
    sla_at_risk_percent = models.PositiveSmallIntegerField(
        default=80,
        help_text="A ticket is 'at risk' once this percentage of its SLA window has elapsed.",
    )
    sla_escalation_percent = models.PositiveSmallIntegerField(
        default=90,
        help_text="The team lead is alerted once this percentage of an SLA window has elapsed.",
    )
    business_hours_enabled = models.BooleanField(
        default=False,
        help_text="Count SLA time only during the working hours below. Off: clocks run 24/7.",
    )
    business_timezone = models.CharField(
        max_length=64,
        default="Asia/Ho_Chi_Minh",
        help_text="IANA time zone of the working hours, e.g. Asia/Ho_Chi_Minh.",
    )
    business_hours = models.JSONField(
        default=default_business_hours,
        help_text='Working windows: [{"weekday": 0-6 (0 = Monday), "open_time": "08:00", "close_time": "17:00"}].',
    )
    holidays = models.JSONField(
        default=list,
        blank=True,
        help_text='Days without SLA time: [{"holiday_date": "2027-01-01", "name": "New Year"}].',
    )
    repair_verification_required = models.BooleanField(
        default=False,
        help_text="Refuse to resolve a ticket while a resource it took out of service is not verified (off: warn).",
    )
    csat_enabled = models.BooleanField(
        default=True,
        help_text="Allow requesters to rate resolved tickets (1-5).",
    )
    csat_window_days = models.PositiveIntegerField(
        default=14,
        help_text="Days after resolution during which the requester can submit a satisfaction rating.",
    )
    default_ticket_type = models.CharField(
        max_length=20,
        choices=TICKET_TYPE_CHOICES,
        default=TicketType.INCIDENT.value,
        help_text="Type applied when a ticket is created without one.",
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    class Meta:
        verbose_name = "Service Desk Settings"
        verbose_name_plural = "Service Desk Settings"

    def __str__(self) -> str:
        return "Service Desk Configuration"

    @classmethod
    def get_solo(cls) -> "ServiceDeskSettings":
        """Get or initialize the singleton settings record."""
        config, created = cls.objects.get_or_create(
            id=1,
            defaults={
                "allowed_attachment_extensions": DEFAULT_ALLOWED_EXTENSIONS,
            },
        )
        if not config.allowed_attachment_extensions:
            config.allowed_attachment_extensions = DEFAULT_ALLOWED_EXTENSIONS
            config.save(update_fields=["allowed_attachment_extensions"])
        return config
