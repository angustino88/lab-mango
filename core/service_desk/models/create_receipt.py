"""Stored outcome of a service desk create that was sent with an ``Idempotency-Key`` header."""

from django.conf import settings
from django.db import models


class ServiceDeskCreateReceipt(models.Model):
    """The first response to a keyed create, replayed when the same caller retries the same request (RW-6).

    One key belongs to one caller. ``request_hash`` covers the method, path and body, so the same key on another
    route or with another body is a reuse, not a replay. Rows expire after ``expires_at`` and are swept on lookup.
    """

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    key = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    response_body = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["actor", "key"], name="service_desk_create_replay_scope"),
        ]

    def __str__(self) -> str:
        return f"Create receipt {self.key} for user {self.actor_id}"
