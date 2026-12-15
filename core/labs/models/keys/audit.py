"""Key audit trail and idempotent-write receipts."""

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models
from django.db.models import F, Q
from django.utils.translation import gettext_lazy as _

from .locker import KeyLocker, KeySlot


class KeyEventAction(models.TextChoices):
    LOCKER_CREATED = "locker_created", _("Locker created")
    KEY_ASSIGNED = "key_assigned", _("Key assigned")
    KEY_UPDATED = "key_updated", _("Key updated")
    BOOKED = "booked", _("Booked")
    CANCELLED = "cancelled", _("Booking cancelled")
    CHECKED_OUT = "checked_out", _("Checked out")
    RETURNED = "returned", _("Returned")
    LOST = "lost", _("Reported lost")


class KeyEvent(models.Model):
    """Append-only record of every key write, committed with the write it describes.

    ``actor_name`` and ``holder_name`` are snapshots, so history survives user deletion (actor set null).
    """

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, related_name="key_events", on_delete=models.SET_NULL, null=True
    )
    actor_name = models.CharField(max_length=150)
    action = models.CharField(max_length=20, choices=KeyEventAction.choices)
    locker = models.ForeignKey(KeyLocker, related_name="events", on_delete=models.PROTECT)
    slot = models.ForeignKey(KeySlot, related_name="events", on_delete=models.PROTECT, null=True, blank=True)
    holder_name = models.CharField(max_length=150, blank=True, default="")
    details = models.JSONField(default=dict, blank=True, encoder=DjangoJSONEncoder)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "labs"
        ordering = ("-created_at", "-id")
        constraints = [
            models.CheckConstraint(condition=Q(action__in=KeyEventAction.values), name="key_event_valid_action"),
        ]
        indexes = [models.Index(fields=("-created_at", "-id"), name="key_event_recent_idx")]

    def __str__(self) -> str:
        return f"{self.action} {self.pk}"


class KeyWriteReceipt(models.Model):
    """Stored first response of a key write sent with an ``Idempotency-Key`` (request standard WRT-8).

    One key per actor. Only successful responses are stored, so a failed write leaves nothing and may be retried.
    """

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="key_write_receipts", on_delete=models.CASCADE)
    key = models.CharField(max_length=36)
    operation = models.CharField(max_length=40)
    request_hash = models.CharField(max_length=64)
    status_code = models.PositiveSmallIntegerField()
    response_body = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()

    class Meta:
        app_label = "labs"
        constraints = [
            models.UniqueConstraint(fields=("actor", "key"), name="key_write_receipt_actor_key_uniq"),
            models.CheckConstraint(
                condition=Q(status_code__gte=200, status_code__lt=300), name="key_write_receipt_success_only"
            ),
            models.CheckConstraint(condition=Q(expires_at__gt=F("created_at")), name="key_write_receipt_expiry"),
        ]
        indexes = [models.Index(fields=("expires_at",), name="key_write_receipt_exp_idx")]
