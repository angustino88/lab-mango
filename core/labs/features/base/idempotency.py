"""Optional ``Idempotency-Key`` replay for Labs create requests (WRT-8).

A create that sends a UUID ``Idempotency-Key`` stores its first successful answer. A retry by the same caller,
to the same path, with the same key and body within 24 hours gets that answer again with
``Idempotency-Replayed: true`` and creates nothing. The same key with another body is 422
``idempotency_key_reuse``. Without the header a create runs as before.

Race guard: a transaction advisory lock on (caller, path, key) serializes concurrent retries, and the unique
constraint ``labs_create_receipt_uniq`` keeps one receipt per key.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import UUID

from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter
from rest_framework.response import Response

from core.common.domain.errors import BadRequest, ValidationFailed
from core.labs.models import CreateRequestReceipt

REPLAY_WINDOW = timedelta(hours=24)

IDEMPOTENCY_KEY = OpenApiParameter(
    "Idempotency-Key",
    str,
    OpenApiParameter.HEADER,
    required=False,
    description=(
        "Optional UUID. A retry with the same key and body within 24 hours returns the first answer with "
        "Idempotency-Replayed: true; the same key with another body is 422 idempotency_key_reuse."
    ),
)


class InvalidCreateIdempotencyKey(BadRequest):
    code = "invalid_idempotency_key"
    default_message = "Idempotency-Key must be a UUID."


class CreateIdempotencyKeyReuse(ValidationFailed):
    code = "idempotency_key_reuse"
    default_message = "This Idempotency-Key was already used with a different request body."


def _principal(request: Any) -> str:
    user = getattr(request, "user", None)
    user_pk = getattr(user, "pk", None)
    if getattr(user, "is_authenticated", False) and user_pk is not None:
        return f"user:{user_pk}"
    auth = getattr(request, "auth", None)
    return f"api-key:{getattr(auth, 'pk', None) or 'shared'}"


def _key(raw: str) -> str:
    try:
        if len(raw) > 64:
            raise ValueError
        key = UUID(raw)
    except ValueError, TypeError:
        raise InvalidCreateIdempotencyKey() from None
    return str(key)


def _lock(scope: str) -> None:
    number = int.from_bytes(hashlib.sha256(scope.encode()).digest()[:8], "big", signed=True)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [number])


def _replay(receipt: CreateRequestReceipt) -> Response:
    response = Response(receipt.result, status=receipt.status_code)
    if receipt.location:
        response["Location"] = receipt.location
    response["Idempotency-Replayed"] = "true"
    return response


def idempotent_create(request: Any, create: Callable[[], Response]) -> Response:
    """Run ``create`` once per (caller, path, key, body) when the request sends ``Idempotency-Key``."""
    raw = request.headers.get("Idempotency-Key")
    if raw is None:
        return create()
    key = _key(raw)
    principal = _principal(request)
    operation = f"{request.method} {request.path}"[:255]
    body_hash = hashlib.sha256(request.body or b"").hexdigest()
    with transaction.atomic():
        _lock(f"labs-create:{principal}:{operation}:{key}")
        receipt = CreateRequestReceipt.objects.filter(principal=principal, operation=operation, key=key).first()
        if receipt is not None and receipt.created_at < timezone.now() - REPLAY_WINDOW:
            receipt.delete()
            receipt = None
        if receipt is not None:
            if receipt.body_hash != body_hash:
                raise CreateIdempotencyKeyReuse()
            return _replay(receipt)
        response = create()
        if 200 <= response.status_code < 300:
            CreateRequestReceipt.objects.create(
                principal=principal,
                operation=operation,
                key=key,
                body_hash=body_hash,
                status_code=response.status_code,
                location=str(response.get("Location", ""))[:500],
                result=json.loads(json.dumps(response.data, cls=DjangoJSONEncoder)),
            )
        return response


__all__ = [
    "CreateIdempotencyKeyReuse",
    "IDEMPOTENCY_KEY",
    "InvalidCreateIdempotencyKey",
    "idempotent_create",
]
