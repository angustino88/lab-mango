"""Transactional outbox model for reliable notifications."""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from core.service_desk.contracts import OutboxChannel, OutboxStatus


class NotificationOutbox(models.Model):
    """Reliable outbox record for asynchronous notification dispatch."""

    event_id = models.CharField(max_length=64, db_index=True)
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="User to notify. Empty for a mailing-list row (``recipient_email``) or a Teams channel post.",
    )
    recipient_email = models.EmailField(
        blank=True,
        default="",
        help_text="Mailing-list address (e.g. a lab management group) for e-mail rows that have no user recipient.",
    )
    channel = models.CharField(
        max_length=20,
        choices=[(c.value, c.name.title()) for c in OutboxChannel],
    )
    payload = models.JSONField(default=dict)
    status = models.CharField(
        max_length=20,
        choices=[(s.value, s.name.title()) for s in OutboxStatus],
        default=OutboxStatus.PENDING.value,
        db_index=True,
    )
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now, db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Notification Outbox Entry"
        verbose_name_plural = "Notification Outbox Entries"
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["event_id", "recipient", "channel"],
                name="unique_outbox_event_recipient_channel",
            ),
            models.UniqueConstraint(
                fields=["event_id", "recipient_email", "channel"],
                condition=Q(recipient__isnull=True),
                name="unique_outbox_event_address_channel",
            ),
            # A user (e-mail or in-app), a mailing-list address (e-mail only), or nobody (the Teams channel post).
            models.CheckConstraint(
                condition=(Q(recipient__isnull=False, recipient_email="") & ~Q(channel=OutboxChannel.TEAMS.value))
                | (Q(recipient__isnull=True, channel=OutboxChannel.EMAIL.value) & ~Q(recipient_email=""))
                | Q(recipient__isnull=True, channel=OutboxChannel.TEAMS.value, recipient_email=""),
                name="outbox_user_or_address_recipient",
            ),
        ]
        indexes = [
            models.Index(fields=["status", "next_attempt_at"], name="idx_outbox_status_attempt"),
        ]

    def __str__(self) -> str:
        return f"Outbox {self.channel} to user {self.recipient_id} [{self.status}]"
