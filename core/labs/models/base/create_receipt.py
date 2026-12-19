"""Replay receipts for Labs create requests that send an optional ``Idempotency-Key`` (WRT-8)."""

from django.db import models


class CreateRequestReceipt(models.Model):
    """The first answer to one create request, kept so a retry with the same key gets the same answer.

    ``principal`` names the caller (``user:<id>`` or ``api-key:<id>``), ``operation`` the method and path, and
    ``body_hash`` the SHA-256 of the request body. The unique constraint is the race guard: two concurrent first
    attempts cannot both store a receipt. Stores the response payload, never credentials.
    """

    principal = models.CharField(max_length=100)
    operation = models.CharField(max_length=255)
    key = models.CharField(max_length=64)
    body_hash = models.CharField(max_length=64)
    status_code = models.PositiveSmallIntegerField()
    location = models.CharField(max_length=500, blank=True, default="")
    result = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("principal", "operation", "key"), name="labs_create_receipt_uniq"),
        ]

    def __str__(self) -> str:
        return f"{self.operation} ({self.key})"
