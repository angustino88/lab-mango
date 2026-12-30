"""Stored outcome of a request sent with an ``Idempotency-Key`` (resp RW-6, req WRT-8).

One table for every endpoint (MECH-IDEMPOTENCY, ``docs/api/mechanisms.md``). It references no business model:
the caller is a ``credential`` string (``user:<pk>``, or what the authenticated principal declares), so any
feature can use it and none owns it. Written and read only by ``core.common.api.idempotency``.
"""

from django.db import models
from django.db.models import F, Q

IDEMPOTENCY_KEY_MAX_LENGTH = 64
"""req WRT-8: the key is a UUID, at most 64 characters."""


class IdempotencyRecord(models.Model):
    """The first completed outcome for one (credential, key); replayed for a repeat with the same request.

    Only completed outcomes below ``500`` are stored (req WRT-8), so a failed or crashed request leaves nothing
    behind and the same key can be retried. A repeat with another method, path or body is refused with
    ``idempotency_key_reuse``.
    """

    credential = models.CharField(max_length=96)
    key = models.CharField(max_length=IDEMPOTENCY_KEY_MAX_LENGTH)
    method = models.CharField(max_length=8)
    path = models.CharField(max_length=2048)
    request_fingerprint = models.CharField(max_length=64)
    status_code = models.PositiveSmallIntegerField()
    response_body = models.JSONField(null=True)
    response_location = models.CharField(max_length=2048, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()

    class Meta:
        app_label = "common"
        db_table = "common_idempotency_record"
        constraints = [
            models.UniqueConstraint(fields=("credential", "key"), name="idem_record_credential_key_uniq"),
            models.CheckConstraint(
                condition=Q(status_code__gte=200, status_code__lt=500),
                name="idem_record_completed_status",
            ),
            models.CheckConstraint(condition=Q(expires_at__gt=F("created_at")), name="idem_record_expiry_valid"),
            models.CheckConstraint(condition=Q(credential__gt=""), name="idem_record_credential_set"),
            models.CheckConstraint(
                condition=Q(request_fingerprint__regex=r"^[0-9a-f]{64}$"),
                name="idem_record_fingerprint_sha256",
            ),
            models.CheckConstraint(condition=Q(key__gt=""), name="idem_record_key_set"),
        ]
        indexes = [models.Index(fields=("expires_at",), name="idem_record_expires_idx")]

    def __str__(self) -> str:
        return f"{self.method} {self.path} [{self.status_code}]"


__all__ = ["IDEMPOTENCY_KEY_MAX_LENGTH", "IdempotencyRecord"]
