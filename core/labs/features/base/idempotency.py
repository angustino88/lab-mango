"""Optional ``Idempotency-Key`` replay for create endpoints (request standard WRT-8, response standard RW-6).

A view opts in with ``IdempotentCreateMixin`` and lists the methods in ``idempotent_methods``. Without the header
nothing changes. With it:

- the key must be a UUID of at most 64 characters, otherwise ``400 invalid_idempotency_key``;
- the scope is the credential (user, or the hash of an API key) plus the key, and the record keeps the method,
  path and a fingerprint of the parsed body, so the same key on another path or body is ``422
  idempotency_key_reuse``;
- a second request with the same key while the first one runs gets ``409 request_in_progress``;
- a repeat after a success returns the stored status and body with ``Idempotency-Replayed: true`` and runs nothing.

Race guard: a transaction-scoped advisory lock on (credential, key) is held while the write runs, and the
``requisition_idempotency_cred_key_uniq`` constraint backs it in the table. The write and its record commit in one
transaction, so a failed request stores nothing and may be retried with the same key. Only successful (2xx)
outcomes are stored, like bench bookings (``bench_bookings/application/idempotent_writes.py``). Records live 24
hours.
"""

import hashlib
import json
from datetime import timedelta
from typing import Any, ClassVar
from uuid import UUID

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter
from rest_framework.response import Response
from rest_framework_api_key.permissions import KeyParser

from core.common.db.idempotency import try_claim_operation
from core.common.domain.errors import BadRequest, Conflict, ValidationFailed
from core.labs.models import RequisitionIdempotencyRecord

IDEMPOTENCY_KEY_HEADER = "Idempotency-Key"
IDEMPOTENCY_KEY_MAX_LENGTH = 64
RECORD_LIFETIME = timedelta(hours=24)

OPTIONAL_IDEMPOTENCY_KEY = OpenApiParameter(
    name=IDEMPOTENCY_KEY_HEADER,
    type=OpenApiTypes.UUID,
    location=OpenApiParameter.HEADER,
    required=False,
    description=(
        "Optional UUID (request standard WRT-8), kept for 24 hours. A repeat with the same key and body returns "
        "the first response with Idempotency-Replayed: true and creates nothing; the same key with another body "
        "or path returns 422 idempotency_key_reuse, and while the first request still runs 409 request_in_progress."
    ),
)


class InvalidIdempotencyKey(BadRequest):
    code = "invalid_idempotency_key"
    default_message = "Idempotency-Key must be a UUID."


class IdempotencyKeyReuse(ValidationFailed):
    code = "idempotency_key_reuse"
    default_message = "This Idempotency-Key was already used with a different request."


class IdempotentRequestInProgress(Conflict):
    code = "request_in_progress"
    default_message = "A request with this Idempotency-Key is still running. Retry shortly."


def idempotency_key(request: Any) -> str | None:
    """The request's key as a canonical UUID string, ``None`` when absent; anything else is a 400."""
    raw = request.headers.get(IDEMPOTENCY_KEY_HEADER)
    if raw is None:
        return None
    try:
        if not raw.strip() or len(raw) > IDEMPOTENCY_KEY_MAX_LENGTH:
            raise ValueError
        return str(UUID(raw.strip()))
    except ValueError, AttributeError:
        raise InvalidIdempotencyKey() from None


def credential_ref(request: Any) -> str:
    """Who the key belongs to: the user, or a hash of the API key (the key itself is never stored)."""
    user = getattr(request, "user", None)
    if getattr(user, "is_authenticated", False) and getattr(user, "pk", None) is not None:
        return f"user:{user.pk}"
    key = KeyParser().get(request)
    if key:
        return "api_key:" + hashlib.sha256(key.encode()).hexdigest()
    # Permission classes run before the handler, so an anonymous caller never gets here; refuse to share a scope.
    raise InvalidIdempotencyKey("Idempotency-Key needs an authenticated caller.")


def body_fingerprint(data: Any) -> str:
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"), cls=DjangoJSONEncoder)
    return hashlib.sha256(encoded.encode()).hexdigest()


class IdempotentCreateMixin:
    """Wrap ``handle_<method>`` of the listed methods in ``Idempotency-Key`` replay (JSON bodies only)."""

    idempotent_methods: ClassVar[tuple[str, ...]] = ("post",)

    async def _dispatch_sync_handler(self, method: str, request: Any, *args: Any, **kwargs: Any) -> Any:
        if method not in self.idempotent_methods or IDEMPOTENCY_KEY_HEADER not in request.headers:
            return await super()._dispatch_sync_handler(method, request, *args, **kwargs)
        handler = getattr(self, f"handle_{method}", None)
        if handler is None:
            return self.http_method_not_allowed(request, *args, **kwargs)
        return await self._run_sync(self._idempotent_call, handler, method, request, *args, **kwargs)

    def _idempotent_call(self, handler, method: str, request: Any, *args: Any, **kwargs: Any) -> Response:
        key = idempotency_key(request)
        credential = credential_ref(request)
        http_method = method.upper()
        path = request.path[:512]
        fingerprint = body_fingerprint(request.data)
        with transaction.atomic():
            if not try_claim_operation(f"idempotency:{credential}:{key}".encode()):
                raise IdempotentRequestInProgress()
            now = timezone.now()
            records = RequisitionIdempotencyRecord.objects.filter(credential_ref=credential, key=key)
            records.filter(expires_at__lte=now).delete()
            record = records.first()
            if record is not None:
                if (record.method, record.path, record.body_hash) != (http_method, path, fingerprint):
                    raise IdempotencyKeyReuse()
                replay = Response(record.response_body, status=record.status_code)
                replay = self._add_created_location(replay)
                replay["Idempotency-Replayed"] = "true"
                return replay

            response = handler(request, *args, **kwargs)
            if 200 <= response.status_code < 300 and isinstance(response.data, dict):
                RequisitionIdempotencyRecord.objects.create(
                    credential_ref=credential,
                    key=key,
                    method=http_method,
                    path=path,
                    body_hash=fingerprint,
                    state="completed",
                    status_code=response.status_code,
                    response_body=json.loads(json.dumps(response.data, cls=DjangoJSONEncoder)),
                    expires_at=now + RECORD_LIFETIME,
                )
        return response


__all__ = [
    "IDEMPOTENCY_KEY_HEADER",
    "OPTIONAL_IDEMPOTENCY_KEY",
    "IdempotencyKeyReuse",
    "IdempotentCreateMixin",
    "IdempotentRequestInProgress",
    "InvalidIdempotencyKey",
    "credential_ref",
    "idempotency_key",
]
