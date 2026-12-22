"""Approval of a ticket before work starts."""

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.service_desk.contracts import ApprovalStatus


class TicketApproval(models.Model):
    """The approval a request template asked for. The approvers are a snapshot taken at creation."""

    ticket = models.OneToOneField("service_desk.Ticket", on_delete=models.CASCADE, related_name="approval")
    status = models.CharField(
        max_length=10, choices=ApprovalStatus.choices(), default=ApprovalStatus.PENDING.value, db_index=True
    )
    approvers = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="service_desk_approvals")
    requested_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    comment = models.TextField(blank=True, default="")

    class Meta:
        verbose_name = "Ticket Approval"
        verbose_name_plural = "Ticket Approvals"
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(status=ApprovalStatus.PENDING.value, decided_at__isnull=True)
                    | Q(
                        status__in=[ApprovalStatus.APPROVED.value, ApprovalStatus.REJECTED.value],
                        decided_at__isnull=False,
                    )
                ),
                name="ticket_approval_decision_consistent",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.ticket_id}: {self.status}"
