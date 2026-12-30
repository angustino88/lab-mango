"""Transaction-scoped, nonblocking PostgreSQL idempotency claims, and the ``Idempotency-Key`` record store.

``execute_once`` is the database half of MECH-IDEMPOTENCY (``core/common/api/idempotency.py`` is the HTTP half):
it claims the key, looks up a live record, runs the write in a savepoint and stores its outcome, all in one
transaction. Race guard: the advisory lock serializes requests sharing (credential, key); the
``idem_record_credential_key_uniq`` constraint backs it in the table.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, TypeVar

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from core.common.db.transactions import constraint_name
from core.common.models.idempotency import IdempotencyRecord

T = TypeVar("T")

_UNIQUE_CONSTRAINT = "idem_record_credential_key_uniq"
_PURGE_BATCH = 1000


def try_claim_operation(scope: bytes) -> bool:
    """Acquire before resource locks; release automatically with the transaction.

    SHA-256's signed 64-bit prefix scopes the PostgreSQL advisory lock. A hash
    collision conservatively returns busy; it cannot grant duplicate execution.
    """
    key = int.from_bytes(hashlib.sha256(scope).digest()[:8], "big", signed=True)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_xact_lock(%s)", [key])
        return bool(cursor.fetchone()[0])


@dataclass(frozen=True, slots=True)
class StoredOutcome:
    status_code: int
    body: Any
    location: str


@dataclass(frozen=True, slots=True)
class KeyRequest:
    credential: str
    key: str
    method: str
    path: str
    fingerprint: str


class KeyBusy(Exception):
    """Another transaction holds this (credential, key)."""


class KeyReused(Exception):
    """A live record for this (credential, key) belongs to a different request."""


def key_scope(credential: str, key: str) -> bytes:
    return f"idempotency\0{credential}\0{key}".encode()


def execute_once(
    request: KeyRequest,
    run: Callable[[], tuple[T, StoredOutcome]],
    *,
    keep: Callable[[StoredOutcome], bool],
    retention: timedelta,
) -> tuple[T | None, StoredOutcome]:
    """Run ``run`` once per (credential, key) and return ``(result, outcome)``; ``result`` is ``None`` on replay.

    ``run`` returns its result and the outcome that describes it.

    ``run`` executes in a savepoint that is rolled back when its outcome is ``4xx`` or above, so a refused
    request persists nothing; ``keep`` decides whether the outcome is stored for replay. An exception from
    ``run`` rolls everything back and stores nothing. The whole call runs in one transaction that holds the
    key's advisory lock, so side effects outside the database belong in ``transaction.on_commit``.
    """
    with transaction.atomic():
        if not try_claim_operation(key_scope(request.credential, request.key)):
            raise KeyBusy()
        now = timezone.now()
        stored = IdempotencyRecord.objects.filter(
            credential=request.credential, key=request.key, expires_at__gt=now
        ).first()
        if stored is not None:
            if stored.request_fingerprint != request.fingerprint:
                raise KeyReused()
            return None, StoredOutcome(stored.status_code, stored.response_body, stored.response_location)
        IdempotencyRecord.objects.filter(credential=request.credential, key=request.key, expires_at__lte=now).delete()

        result, outcome = _run_in_savepoint(run)
        if keep(outcome):
            _store(request, outcome, expires_at=now + retention)
    return result, outcome


def purge_expired_records(*, batch_size: int = _PURGE_BATCH) -> int:
    """Delete expired records in bounded batches; returns how many were deleted. Safe to run concurrently."""
    deleted = 0
    while True:
        ids = list(
            IdempotencyRecord.objects.filter(expires_at__lte=timezone.now())
            .order_by("expires_at")
            .values_list("id", flat=True)[:batch_size]
        )
        if not ids:
            return deleted
        count, _ = IdempotencyRecord.objects.filter(id__in=ids).delete()
        deleted += count
        if len(ids) < batch_size:
            return deleted


class _RollBack(Exception):
    def __init__(self, result: Any, outcome: StoredOutcome) -> None:
        super().__init__(outcome.status_code)
        self.result = result
        self.outcome = outcome


def _run_in_savepoint(run: Callable[[], tuple[T, StoredOutcome]]) -> tuple[T, StoredOutcome]:
    try:
        with transaction.atomic():
            result, outcome = run()
            if outcome.status_code >= 400:
                raise _RollBack(result, outcome)
    except _RollBack as rollback:
        return rollback.result, rollback.outcome
    return result, outcome


def _store(request: KeyRequest, outcome: StoredOutcome, *, expires_at: Any) -> None:
    try:
        with transaction.atomic():
            IdempotencyRecord.objects.create(
                credential=request.credential,
                key=request.key,
                method=request.method,
                path=request.path[:2048],
                request_fingerprint=request.fingerprint,
                status_code=outcome.status_code,
                response_body=outcome.body,
                response_location=outcome.location[:2048],
                expires_at=expires_at,
            )
    except IntegrityError as error:
        # Reachable only if two keys collide on the lock's 64-bit hash; any other constraint is a bug.
        if constraint_name(error) == _UNIQUE_CONSTRAINT:
            raise KeyBusy() from error
        raise


__all__ = [
    "KeyBusy",
    "KeyRequest",
    "KeyReused",
    "StoredOutcome",
    "execute_once",
    "key_scope",
    "purge_expired_records",
    "try_claim_operation",
]
