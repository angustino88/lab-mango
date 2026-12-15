"""Approval of a requisition before it is committed (sent to the company, or ordered by the lab).

An approval request pins the requisition version it was made for: any later edit of the draft makes it stale, so
what was approved is exactly what is sent. The approver holds ``requisition.approve`` and is neither the draft's
owner nor one of its editors (segregation of duties). The requester names the approvers; only they may decide.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _


class RequisitionApprovalDecision(models.TextChoices):
    APPROVED = "approved", _("Approved")
    REJECTED = "rejected", _("Rejected")
    # Closed without a decision: the draft changed and approval was requested again, or it left draft.
    WITHDRAWN = "withdrawn", _("Withdrawn")


class RequisitionApproval(models.Model):
    """One request for approval and its decision. Rows are never deleted; a new request follows a decision."""

    requisition = models.ForeignKey("labs.Requisition", related_name="approvals", on_delete=models.PROTECT)
    version = models.PositiveIntegerField(help_text=_("Requisition version the request was made for."))
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="+", null=True, on_delete=models.SET_NULL)
    requested_at = models.DateTimeField(auto_now_add=True)
    note = models.TextField(blank=True, default="")
    approvers = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name="+",
        blank=True,
        help_text=_("People the requester asked; only they may decide."),
    )
    decision = models.CharField(max_length=10, choices=RequisitionApprovalDecision.choices, blank=True, default="")
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, related_name="+", null=True, blank=True, on_delete=models.SET_NULL
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    reason = models.TextField(blank=True, default="")

    class Meta:
        app_label = "labs"
        ordering = ("id",)
        constraints = [
            models.UniqueConstraint(
                fields=("requisition",), condition=Q(decision=""), name="rqn_approval_one_pending"
            ),
            models.CheckConstraint(
                condition=Q(decision="", decided_at__isnull=True)
                | (Q(decision__in=["approved", "rejected", "withdrawn"]) & Q(decided_at__isnull=False)),
                name="rqn_approval_decision_consistent",
            ),
        ]

    @property
    def is_pending(self) -> bool:
        return self.decision == ""
