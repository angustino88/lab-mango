"""Replay a keyed create instead of running it twice (request standard WRT-8, response standard RW-6).

A caller sends ``Idempotency-Key: <uuid>`` on ``POST``. The first completed ``2xx`` outcome is stored for 24 hours
under (caller, key); a retry with the same method, path and body gets the stored body back with
``Idempotency-Replayed: true`` and runs nothing. The same key with another method, path or body is
``422 idempotency_key_reuse``, and a retry that arrives while the first request still runs is
``409 request_in_progress``. Failed attempts are not stored, so a retry after a ``4xx`` or ``5xx`` runs again.
"""

import hashlib
import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import UUID

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from core.common.domain.errors import BadRequest, Conflict, ValidationFailed
from core.service_desk.models.create_receipt import ServiceDeskCreateReceipt

REPLAY_WINDOW = timedelta(hours=24)


def parse_idempotency_key(header: str | None) -> UUID | None:
    """Return the header's key, ``None`` when it is absent, or raise ``400 invalid_idempotency_key``."""
    if header is None:
        return None
    try:
        key = UUID(header)
        if len(header) != 36 or str(key) != header.lower():
            raise ValueError("Expected a hyphenated UUID.")
    except ValueError as error:
        raise BadRequest("Idempotency-Key must be a UUID.", code="invalid_idempotency_key") from error
    return key


def request_fingerprint(method: str, path: str, data: Any, files: Any = None) -> str:
    """Hash the method, path, body fields and uploaded file contents of a request."""
    fields: Any
    if hasattr(data, "lists"):  # a QueryDict from a form or multipart body
        fields = sorted((name, values) for name, values in data.lists() if not files or name not in files)
    else:
        fields = data
    uploads = []
    for name in sorted(files or {}):
        for upload in files.getlist(name):
            digest = hashlib.sha256()
            for chunk in upload.chunks():
                digest.update(chunk)
            upload.seek(0)
            uploads.append([name, upload.name, upload.size, digest.hexdigest()])
    payload = json.dumps([method.upper(), path, fields, uploads], sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def run_once(
    *, actor: Any, key: UUID, request_hash: str, create: Callable[[], tuple[int, dict[str, Any]]]
) -> tuple[int, dict[str, Any], bool]:
    """Run ``create`` once per (actor, key) and return ``(status, body, replayed)``.

    ``create`` returns the response status and body. Only a ``2xx`` outcome is stored; any other outcome rolls
    back whatever ``create`` wrote, so the retry can run again.
    """
    scope = f"service-desk-create:{actor.pk}:{key}"
    lock_id = int.from_bytes(hashlib.sha256(scope.encode()).digest()[:8], "big", signed=True)
    with transaction.atomic():
        with connection.cursor() as cursor:
            # Held until the transaction ends, so a concurrent retry sees the stored receipt or this lock.
            cursor.execute("SELECT pg_try_advisory_xact_lock(%s)", [lock_id])
            if not cursor.fetchone()[0]:
                raise Conflict("This request is still running.", code="request_in_progress")

        now = timezone.now()
        receipts = ServiceDeskCreateReceipt.objects.filter(actor=actor, key=key)
        receipts.filter(expires_at__lte=now).delete()
        receipt = receipts.first()
        if receipt is not None:
            if receipt.request_hash != request_hash:
                raise ValidationFailed(
                    "Idempotency-Key was already used with a different request.", code="idempotency_key_reuse"
                )
            return 201, receipt.response_body, True

        status, body = create()
        if not 200 <= status < 300:
            transaction.set_rollback(True)
            return status, body, False
        try:
            with transaction.atomic():
                receipts.create(
                    actor=actor, key=key, request_hash=request_hash, response_body=body, expires_at=now + REPLAY_WINDOW
                )
        except IntegrityError as error:  # pragma: no cover - the advisory lock serializes same-key requests
            raise Conflict("This request is still running.", code="request_in_progress") from error
        return status, body, False
