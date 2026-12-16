"""Key custody: who holds a key and until when. Overdue is computed (open and ``due_at < now``), never stored."""

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils.translation import gettext_lazy as _

from .booking import KeyBooking
from .key import LabKey

HOLDER_NAME_MAX_LENGTH = 150


class KeyLoanCloseReason(models.TextChoices):
    RETURNED = "returned", _("Returned")
    LOST = "lost", _("Lost")


class KeyLoan(models.Model):
    """One handover of a key. The holder is a user account or, for a walk-in without one, a name.

    ``holder_name`` is a snapshot shown in history, so a later username change does not rewrite it.
    At most one open loan per key (``key_loan_one_open``).
    """

    key = models.ForeignKey(LabKey, related_name="loans", on_delete=models.PROTECT)
    booking = models.OneToOneField(KeyBooking, related_name="loan", on_delete=models.PROTECT, null=True, blank=True)
    holder = models.ForeignKey(
        settings.AUTH_USER_MODEL, related_name="key_loans", on_delete=models.SET_NULL, null=True, blank=True
    )
    holder_name = models.CharField(max_length=HOLDER_NAME_MAX_LENGTH)
    checked_out_at = models.DateTimeField()
    due_at = models.DateTimeField()
    closed_at = models.DateTimeField(null=True, blank=True)
    close_reason = models.CharField(max_length=8, choices=KeyLoanCloseReason.choices, blank=True, default="")

    class Meta:
        app_label = "labs"
        ordering = ("-checked_out_at", "-id")
        constraints = [
            models.UniqueConstraint(fields=("key",), condition=Q(closed_at__isnull=True), name="key_loan_one_open"),
            models.CheckConstraint(condition=Q(due_at__gt=F("checked_out_at")), name="key_loan_due_after_checkout"),
            models.CheckConstraint(condition=~Q(holder_name=""), name="key_loan_has_holder"),
            models.CheckConstraint(
                condition=(Q(closed_at__isnull=True) & Q(close_reason=""))
                | (Q(closed_at__isnull=False) & Q(close_reason__in=KeyLoanCloseReason.values)),
                name="key_loan_close_consistent",
            ),
        ]

    def __str__(self) -> str:
        return f"Key loan {self.pk}"
