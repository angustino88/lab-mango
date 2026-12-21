"""MECH-IDEMPOTENCY: the one implementation of ``Idempotency-Key`` (resp RW-6, req WRT-8, req CHK-1 step 4).

A view opts in by declaring the header on its contract and wrapping its write:

    post_contract = operation("ThingCreate", ThingSerializer, request=..., created=True, idempotency="required")

    def handle_post(self, request):
        return self.idempotent(lambda: self._write(create_thing, project=True))

What the mechanism does, so features never hand-build it again (the mechanism gate counts every copy):

- reads and validates the header: a UUID of at most 64 characters, else ``400 invalid_idempotency_key``; a
  required header that is missing is ``400 idempotency_key_required``;
- scopes the key to the credential (``user:<pk>``, or a principal's ``idempotency_credential``); a caller with
  neither gets ``400 idempotency_key_unsupported``;
- fingerprints method, full path and the parsed body (SHA-256), so the same key with another request is
  ``422 idempotency_key_reuse``;
- serializes requests that share a key with a nonblocking advisory lock: while the first still runs, the
  second gets ``409 request_in_progress``;
- runs the write in a savepoint and stores every completed outcome below ``500`` (status, body, ``Location``)
  in ``IdempotencyRecord`` in the same transaction as the write; a ``4xx`` outcome rolls its writes back but is
  still stored, a ``5xx`` or an unhandled error stores nothing so the key can be retried;
- replays a stored outcome with ``Idempotency-Replayed: true`` without running the write or re-checking its
  preconditions; an error body is replayed with the current request's ``request_id``.

Keys are kept for ``IDEMPOTENCY_KEY_RETENTION`` (24 hours by default); ``purge_expired_idempotency_records``
removes older rows and a lookup ignores them.

Not covered, on purpose: authorization runs before the lookup (CHK-1 steps 2 and 3) through the view's
permission classes, but an object-level check inside the write is not re-run on replay. A caller who lost access
to an object after the first request can therefore read the stored outcome of their own earlier request until
the key expires.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any, Literal
from uuid import UUID

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, transaction
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter
from rest_framework.response import Response

from core.common.api.correlation import get_request_id
from core.common.api.permissions import is_authenticated
from core.common.db.idempotency import try_claim_operation
from core.common.domain.errors import BadRequest, Conflict, DomainError, ValidationFailed
from core.common.models.idempotency import IDEMPOTENCY_KEY_MAX_LENGTH, IdempotencyRecord

HEADER = "Idempotency-Key"
REPLAYED_HEADER = "Idempotency-Replayed"
_META_KEY = "HTTP_IDEMPOTENCY_KEY"
_STORED_STATUS_LIMIT = 500
_PURGE_BATCH = 1000

IdempotencyMode = Literal["optional", "required"]


def retention() -> timedelta:
    """How long a key is kept (RW-6 "documented period"): ``IDEMPOTENCY_KEY_RETENTION_HOURS``, default 24."""
    return timedelta(hours=float(getattr(settings, "IDEMPOTENCY_KEY_RETENTION_HOURS", 24)))


class IdempotencyKeyRequired(BadRequest):
    code = "idempotency_key_required"
    default_message = "This operation requires an Idempotency-Key header."


class InvalidIdempotencyKey(BadRequest):
    code = "invalid_idempotency_key"
    default_message = "Idempotency-Key must be a UUID of at most 64 characters, sent once."


class IdempotencyKeyUnsupported(BadRequest):
    code = "idempotency_key_unsupported"
    default_message = "Idempotency-Key needs a caller with its own identity, such as a signed-in user."


class IdempotencyKeyReuse(ValidationFailed):
    code = "idempotency_key_reuse"
    default_message = "This Idempotency-Key was already used for a different request."


class RequestInProgress(Conflict):
    code = "request_in_progress"
    default_message = "A request with this Idempotency-Key is still running."


def idempotency_key_parameter(mode: IdempotencyMode) -> OpenApiParameter:
    """The ``Idempotency-Key`` header parameter for an operation contract (``operation(idempotency=...)``)."""
    required = mode == "required"
    return OpenApiParameter(
        name=HEADER,
        type=OpenApiTypes.UUID,
        location=OpenApiParameter.HEADER,
        required=required,
        description=(
            ("Required. " if required else "Optional. ")
            + "A UUID chosen by the client, kept per caller for 24 hours by default. A repeat with the same request returns "
            "the first response with `Idempotency-Replayed: true`; the same key with another request returns 422 "
            "`idempotency_key_reuse`; while the first request still runs, 409 `request_in_progress`."
        ),
    )


def contract_idempotency_mode(contract: Any) -> IdempotencyMode | None:
    """The mode an operation contract declares through its ``Idempotency-Key`` parameter, or ``None``."""
    for parameter in getattr(contract, "parameters", ()) or ():
        if getattr(parameter, "name", "").lower() == HEADER.lower() and parameter.location == OpenApiParameter.HEADER:
            return "required" if parameter.required else "optional"
    return None


def read_idempotency_key(request: Any, *, required: bool) -> str | None:
    """The normalized key from the header, ``None`` when absent and optional; raises a ``400`` problem otherwise."""
    raw = request.META.get(_META_KEY)
    if raw is None:
        if required:
            raise IdempotencyKeyRequired()
        return None
    if not isinstance(raw, str) or len(raw) > IDEMPOTENCY_KEY_MAX_LENGTH or "," in raw:
        # A comma means the header was sent more than once and joined by the server (req HDR-3).
        raise InvalidIdempotencyKey()
    try:
        return str(UUID(raw.strip()))
    except ValueError as error:
        raise InvalidIdempotencyKey() from error


def request_credential(request: Any) -> str | None:
    """The scope a key belongs to: a principal's own ``idempotency_credential``, else ``user:<pk>``."""
    principal = getattr(request, "user", None)
    declared = getattr(principal, "idempotency_credential", None)
    if isinstance(declared, str) and declared:
        return declared
    user_pk = getattr(principal, "pk", None)
    if is_authenticated(principal) and user_pk is not None:
        return f"user:{user_pk}"
    return None


def request_fingerprint(request: Any) -> str:
    """SHA-256 over method, full path (with query) and the parsed body in canonical JSON."""
    body = json.dumps(_body_of(request), sort_keys=True, separators=(",", ":"), cls=DjangoJSONEncoder)
    material = "\0".join((request.method.upper(), request.get_full_path(), body))
    return hashlib.sha256(material.encode()).hexdigest()


class _RollBack(Exception):
    """Leaves the write's savepoint for a completed ``4xx`` outcome, which is stored but must not persist writes."""

    def __init__(self, response: Response) -> None:
        super().__init__(response.status_code)
        self.response = response


def run_idempotent(
    request: Any,
    handler: Callable[[], Response],
    *,
    mode: IdempotencyMode,
    render_error: Callable[[DomainError], Response | None],
    credential: str | None = None,
) -> Response:
    """Run ``handler`` at most once per (credential, key) and replay its outcome for a repeat.

    ``render_error`` turns a ``DomainError`` raised by the handler into its problem response (the view's
    exception handler), so a ``4xx`` raised as an exception is stored like one returned as a response.
    Without a key (optional mode) the handler simply runs.
    """
    key = read_idempotency_key(request, required=mode == "required")
    if key is None:
        return handler()
    scope = credential or request_credential(request)
    if scope is None:
        raise IdempotencyKeyUnsupported()
    fingerprint = request_fingerprint(request)

    with transaction.atomic():
        if not try_claim_operation(f"idempotency\0{scope}\0{key}".encode()):
            raise RequestInProgress()
        now = timezone.now()
        stored = IdempotencyRecord.objects.filter(credential=scope, key=key, expires_at__gt=now).first()
        if stored is not None:
            if stored.request_fingerprint != fingerprint:
                raise IdempotencyKeyReuse()
            return _replay(request, stored)
        IdempotencyRecord.objects.filter(credential=scope, key=key, expires_at__lte=now).delete()

        response = _run_in_savepoint(handler, render_error)
        if response.status_code < _STORED_STATUS_LIMIT:
            _store(request, response, scope=scope, key=key, fingerprint=fingerprint, now=now)
    return response


def purge_expired_idempotency_records(*, batch_size: int = _PURGE_BATCH) -> int:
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


def _run_in_savepoint(handler: Callable[[], Response], render_error: Callable[[DomainError], Response | None]):
    try:
        with transaction.atomic():
            try:
                response = handler()
            except DomainError as error:
                rendered = render_error(error)
                if rendered is None:
                    raise
                response = rendered
            if response.status_code >= 400:
                raise _RollBack(response)
    except _RollBack as rollback:
        return rollback.response
    return response


def _store(request: Any, response: Response, *, scope: str, key: str, fingerprint: str, now: Any) -> None:
    body = getattr(response, "data", None)
    try:
        with transaction.atomic():
            IdempotencyRecord.objects.create(
                credential=scope,
                key=key,
                method=request.method.upper(),
                path=request.path[:2048],
                request_fingerprint=fingerprint,
                status_code=response.status_code,
                response_body=None if body is None else json.loads(json.dumps(body, cls=DjangoJSONEncoder)),
                response_location=(response.get("Location") or "")[:2048],
                expires_at=now + retention(),
            )
    except IntegrityError as error:
        # The advisory lock makes this unreachable unless two keys collide on its 64-bit hash; the unique
        # constraint still refuses the second row, and the caller retries instead of seeing a 500.
        raise RequestInProgress() from error


def _replay(request: Any, stored: IdempotencyRecord) -> Response:
    body = stored.response_body
    if isinstance(body, dict) and isinstance(body.get("error"), dict) and "request_id" in body["error"]:
        body = {**body, "error": {**body["error"], "request_id": get_request_id(request)}}
    response = Response(body, status=stored.status_code)
    if stored.response_location:
        response["Location"] = stored.response_location
    response[REPLAYED_HEADER] = "true"
    return response


def _body_of(request: Any) -> Any:
    data: Any = getattr(request, "data", None)
    if hasattr(data, "lists"):  # QueryDict (form or multipart): keep repeated keys, describe uploaded files
        return {name: [_file_marker(value) for value in values] for name, values in data.lists()}
    return data if data is not None else {}


def _file_marker(value: Any) -> Any:
    if hasattr(value, "read") and hasattr(value, "size"):
        return {"file": getattr(value, "name", ""), "size": value.size}
    return value


__all__ = [
    "HEADER",
    "REPLAYED_HEADER",
    "IdempotencyKeyRequired",
    "IdempotencyKeyReuse",
    "IdempotencyKeyUnsupported",
    "IdempotencyMode",
    "InvalidIdempotencyKey",
    "RequestInProgress",
    "contract_idempotency_mode",
    "idempotency_key_parameter",
    "purge_expired_idempotency_records",
    "read_idempotency_key",
    "request_credential",
    "request_fingerprint",
    "retention",
    "run_idempotent",
]
