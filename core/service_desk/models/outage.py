"""Repair workflow of a lab resource taken out of service through a ticket."""

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.service_desk.contracts import OPEN_OUTAGE_STATUSES, RESOURCE_TYPE_CHOICES, OutageStatus


class TicketResourceOutage(models.Model):
    """Out of service, repaired, verified, back in use (ISO/IEC 17025 6.4).

    The resource's condition itself is the labs downtime window ``downtime_id``; this row never stores a second one.
    Ids of labs rows are plain numbers: the service desk uses labs through its public commands only.
    """

    ticket = models.ForeignKey("service_desk.Ticket", on_delete=models.PROTECT, related_name="outages")
    resource_type = models.CharField(max_length=20, choices=RESOURCE_TYPE_CHOICES)
    resource_id = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=OutageStatus.choices(), default=OutageStatus.OUT_OF_SERVICE.value)
    reason = models.TextField()
    downtime_id = models.BigIntegerField()

    started_at = models.DateTimeField()
    started_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    repaired_at = models.DateTimeField(null=True, blank=True)
    repaired_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    repair_notes = models.TextField(blank=True, default="")
    verified_at = models.DateTimeField(null=True, blank=True, help_text="Last verification, passed or failed.")
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    verification_notes = models.TextField(blank=True, default="")
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Ticket Resource Outage"
        verbose_name_plural = "Ticket Resource Outages"
        ordering = ["-started_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["resource_type", "resource_id"],
                condition=Q(status__in=OPEN_OUTAGE_STATUSES),
                name="one_open_outage_per_resource",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status__in=OPEN_OUTAGE_STATUSES, ended_at__isnull=True)
                    | Q(
                        status__in=[
                            OutageStatus.RETURNED.value,
                            OutageStatus.CANCELLED.value,
                            OutageStatus.RELEASED.value,
                        ],
                        ended_at__isnull=False,
                    )
                ),
                name="ticket_outage_end_consistent",
            ),
            models.CheckConstraint(
                condition=~Q(status=OutageStatus.RETURNED.value)
                | (Q(repaired_at__isnull=False) & Q(verified_at__isnull=False)),
                name="ticket_outage_return_needs_verification",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.resource_type}:{self.resource_id} {self.status}"
