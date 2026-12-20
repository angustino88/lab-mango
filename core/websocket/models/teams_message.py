"""Outbox of Microsoft Teams messages sent through the shared Power Automate flow.

Any feature queues a message with ``core.websocket.public.queue_teams_message`` inside its own transaction;
``features/teams_delivery`` posts it later with the shared lease protocol (``SKIP LOCKED``, fenced completion,
bounded retries). A row goes either to one person's private chat (``audience=user``) or to a named team
channel (``audience=channel``), never both.
"""

import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from core.common.notifications import DeliveryState
from core.websocket.contracts import TeamsAudience, TeamsChannel


class TeamsMessage(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event_id = models.UUIDField()
    # SHA-256 of (event, audience, recipient or channel): queuing the same event twice adds nothing.
    dedupe_key = models.CharField(max_length=64, unique=True)
    event_type = models.CharField(max_length=64)
    audience = models.CharField(max_length=8, choices=[(a.value, a.value) for a in TeamsAudience])
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="teams_messages",
    )
    channel = models.CharField(max_length=32, blank=True, default="")
    # title, summary, tone, link, data and the ready-made Adaptive Card; never secrets or the workflow URL.
    body = models.JSONField()
    created_at = models.DateTimeField(default=timezone.now)
    available_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    state = models.CharField(max_length=12, default=DeliveryState.PENDING.value)
    attempts = models.PositiveSmallIntegerField(default=0)
    lease_token = models.UUIDField(null=True, blank=True)
    lease_until = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    outcome = models.CharField(max_length=32, blank=True, default="")

    class Meta:
        verbose_name = "Teams message"
        verbose_name_plural = "Teams messages"
        indexes = [
            models.Index(fields=("state", "available_at"), name="teams_message_ready_idx"),
            models.Index(fields=("finished_at",), name="teams_message_finished_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(audience=TeamsAudience.USER.value, recipient__isnull=False, channel="")
                    | models.Q(
                        audience=TeamsAudience.CHANNEL.value,
                        recipient__isnull=True,
                        channel__in=[c.value for c in TeamsChannel],
                    )
                ),
                name="teams_message_one_destination",
            ),
            models.CheckConstraint(
                condition=models.Q(state__in=[s.value for s in DeliveryState]),
                name="teams_message_state",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.event_type} → {self.channel or self.recipient_id} ({self.state})"
