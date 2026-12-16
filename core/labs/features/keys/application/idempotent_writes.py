"""Replay-safe key writes for clients that send an ``Idempotency-Key`` (request standard WRT-8).

Race guard: a transaction-scoped advisory lock on (actor, key) serializes requests sharing a key; the
``key_write_receipt_actor_key_uniq`` constraint backs it. The write and its receipt commit in one transaction,
so a failed write stores nothing and the same key may be retried.
"""

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction
from django.utils import timezone

from core.labs.features.keys.exceptions import KeyIdempotencyKeyReuse
from core.labs.models.keys import KeyWriteReceipt

RECEIPT_LIFETIME = timedelta(hours=24)


@dataclass(frozen=True, slots=True)
class IdempotentWriteResult:
    status_code: int
    response_body: dict[str, Any]
    replayed: bool


def run_idempotent_key_write(
    *,
    actor: Any,
    operation: str,
    key: str,
    request_values: Mapping[str, Any],
    write: Callable[[], Any],
    project_response: Callable[[Any], tuple[int, dict[str, Any]]],
) -> IdempotentWriteResult:
    """Run ``write`` once per (actor, key); a repeat with the same request returns the first response.

    ``request_values`` names the target and validated input, so a key reused for another request is refused.
    """
    request_hash = _hash({"operation": operation, **request_values})
    with transaction.atomic():
        _lock(actor_id=actor.pk, key=key)
        now = timezone.now()
        KeyWriteReceipt.objects.filter(actor=actor, key=key, expires_at__lte=now).delete()
        receipt = KeyWriteReceipt.objects.filter(actor=actor, key=key).first()
        if receipt is not None:
            if receipt.operation != operation or receipt.request_hash != request_hash:
                raise KeyIdempotencyKeyReuse("Idempotency-Key was already used with a different request.")
            return IdempotentWriteResult(receipt.status_code, receipt.response_body, replayed=True)
        status_code, body = project_response(write())
        body = json.loads(json.dumps(body, cls=DjangoJSONEncoder))
        KeyWriteReceipt.objects.create(
            actor=actor,
            key=key,
            operation=operation,
            request_hash=request_hash,
            status_code=status_code,
            response_body=body,
            expires_at=now + RECEIPT_LIFETIME,
        )
    return IdempotentWriteResult(status_code, body, replayed=False)


def _hash(values: Mapping[str, Any]) -> str:
    encoded = json.dumps(values, sort_keys=True, separators=(",", ":"), cls=DjangoJSONEncoder)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _lock(*, actor_id: int, key: str) -> None:
    name = f"key-write:{actor_id}:{key}".encode()
    number = int.from_bytes(hashlib.sha256(name).digest()[:8], "big", signed=True)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [number])
