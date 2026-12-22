"""MECH-IDEMPOTENCY, HTTP half: ``Idempotency-Key`` per resp RW-6, req WRT-8 and req CHK-1 step 4.

A view opts in by declaring the header on its contract and wrapping its write:

    post_contract = operation("ThingCreate", ThingSerializer, request=..., created=True, idempotency="required")

    def handle_post(self, request):
        return self.idempotent(
            lambda: self._write(create_thing, project=True),
            authorize=lambda: ensure_can_create_thing(request.user, ...),  # object scope, CHK-1 step 3
        )

What it does, so features never hand-build it again (the mechanism gate counts every copy):

- reads the header: a canonical UUID (``8-4-4-4-12`` hex, any case), else ``400 invalid_idempotency_key``; a
  required header that is missing is ``400 idempotency_key_required``;
- scopes the key to the caller: ``user:<pk>`` for a user, or the ``idempotency_credential`` a non-user principal
  declares; any other caller gets ``400 idempotency_key_unsupported``;
- runs ``authorize`` (the object-level check, CHK-1 step 3) before the lookup, on the first request and on every
  replay, so a caller who lost access gets the same ``403``/``404`` a fresh request would;
- fingerprints method, full path (with query) and the parsed body (SHA-256). One key belongs to one request per
  caller: the same key with another method, path or body is ``422 idempotency_key_reuse``. For multipart bodies a
  file counts by name and size only;
- serializes requests that share a key with a nonblocking advisory lock: while the first still runs, the second
  gets ``409 request_in_progress``;
- runs the write in a savepoint inside a transaction that holds the lock, so external effects (network calls,
  ``delay()``) go through ``transaction.on_commit``. Every completed outcome is stored (status, body, ``Location``)
  except ``429`` and ``5xx``, which may be retried, and ``401``, which says nothing about the request and is over once
  the caller signs in again or gets a new key: any other ``4xx`` rolls its writes back but is stored, whether returned
  or raised as any exception the view's exception handler maps below ``500``;
- replays a stored outcome with ``Idempotency-Replayed: true`` without running the write or re-checking its
  preconditions; an error body carries the current request's ``request_id``.

Stored bodies are kept in clear text for ``IDEMPOTENCY_KEY_RETENTION_HOURS`` (24 by default) and purged hourly:
never use it on a response that carries a one-time secret (an enrollment grant, key material).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from datetime import timedelta
from typing import Any, Literal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter
from rest_framework.response import Response
from rest_framework.utils.encoders import JSONEncoder

from core.common.api.correlation import get_request_id
from core.common.api.permissions import is_authenticated
from core.common.db.idempotency import (
    KeyBusy,
    KeyRequest,
    KeyReused,
    StoredOutcome,
    execute_once,
    purge_expired_records,
)
from core.common.domain.errors import BadRequest, Conflict, ValidationFailed

HEADER = "Idempotency-Key"
REPLAYED_HEADER = "Idempotency-Replayed"
_META_KEY = "HTTP_IDEMPOTENCY_KEY"
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_NOT_STORED = frozenset({401, 429})
_SERVER_ERROR = 500

IdempotencyMode = Literal["optional", "required"]


def retention() -> timedelta:
    """How long a key is kept (RW-6 "documented period"): ``IDEMPOTENCY_KEY_RETENTION_HOURS``, default 24."""
    hours = float(getattr(settings, "IDEMPOTENCY_KEY_RETENTION_HOURS", 24))
    if hours <= 0:
        raise ImproperlyConfigured("IDEMPOTENCY_KEY_RETENTION_HOURS must be greater than 0.")
    return timedelta(hours=hours)


class IdempotencyKeyRequired(BadRequest):
    code = "idempotency_key_required"
    default_message = "This operation requires an Idempotency-Key header."


class InvalidIdempotencyKey(BadRequest):
    code = "invalid_idempotency_key"
    default_message = "Idempotency-Key must be one UUID such as 3f2b8c1e-4d5a-4b6c-9d7e-0a1b2c3d4e5f, sent once."


class IdempotencyKeyUnsupported(BadRequest):
    code = "idempotency_key_unsupported"
    default_message = "Idempotency-Key needs a caller with its own identity, such as a signed-in user."


class IdempotencyKeyReuse(ValidationFailed):
    code = "idempotency_key_reuse"
    default_message = "This Idempotency-Key was already used for a different request."


class RequestInProgress(Conflict):
    code = "request_in_progress"
    default_message = "A request with this Idempotency-Key is still running."


class MechanismIdempotencyParameter(OpenApiParameter):
    """The header as declared by this mechanism; hand-written ``Idempotency-Key`` parameters (the baseline's local
    copies) are plain ``OpenApiParameter`` and are not mistaken for it."""


def idempotency_key_parameter(mode: IdempotencyMode) -> OpenApiParameter:
    """The ``Idempotency-Key`` header parameter for an operation contract (``operation(idempotency=...)``)."""
    required = mode == "required"
    return MechanismIdempotencyParameter(
        name=HEADER,
        type=OpenApiTypes.UUID,
        location=OpenApiParameter.HEADER,
        required=required,
        description=(
            ("Required. " if required else "Optional. ")
            + "A UUID chosen by the client, kept per caller for a limited period (24 hours by default). A repeat "
            "with the same request returns the first response with `Idempotency-Replayed: true`; the same key with "
            "another request returns 422 `idempotency_key_reuse`; while the first request still runs, 409 "
            "`request_in_progress`."
        ),
    )


def contract_idempotency_mode(contract: Any) -> IdempotencyMode | None:
    """The mode an operation declares with ``operation(idempotency=...)``, or ``None``."""
    for parameter in getattr(contract, "parameters", ()) or ():
        if isinstance(parameter, MechanismIdempotencyParameter):
            return "required" if parameter.required else "optional"
    return None


def read_idempotency_key(request: Any, *, required: bool) -> str | None:
    """The normalized key from the header, ``None`` when absent and optional; raises a ``400`` problem otherwise."""
    raw = request.META.get(_META_KEY)
    if raw is None:
        if required:
            raise IdempotencyKeyRequired()
        return None
    # A comma means the header was sent more than once and joined by the server (req HDR-3): no match.
    if not isinstance(raw, str) or not _UUID.fullmatch(raw):
        raise InvalidIdempotencyKey()
    return raw.lower()


def request_credential(request: Any) -> str | None:
    """The scope a key belongs to: a principal's own ``idempotency_credential``, else ``user:<pk>`` for a user."""
    principal = getattr(request, "user", None)
    declared = getattr(principal, "idempotency_credential", None)
    if isinstance(declared, str) and declared:
        return declared
    if isinstance(principal, get_user_model()) and is_authenticated(principal) and principal.pk is not None:
        return f"user:{principal.pk}"
    return None


def request_fingerprint(request: Any) -> str:
    """SHA-256 over method, full path (with query) and the parsed body in canonical JSON."""
    body = json.dumps(_body_of(request), sort_keys=True, separators=(",", ":"), cls=JSONEncoder)
    material = "\0".join((request.method.upper(), request.get_full_path(), body))
    return hashlib.sha256(material.encode()).hexdigest()


def run_idempotent(
    request: Any,
    handler: Callable[[], Response],
    *,
    mode: IdempotencyMode,
    render_error: Callable[[Exception], Response | None],
    authorize: Callable[[], object] | None = None,
    credential: str | None = None,
) -> Response:
    """Run ``handler`` at most once per (credential, key) and replay its outcome for a repeat.

    ``render_error`` is the view's exception handler: an exception it maps below ``500`` is a completed outcome.
    ``authorize`` raises for a caller who may not act on the target; it runs before the lookup every time.
    Without a key (optional mode) ``authorize`` and ``handler`` simply run.
    """
    if authorize is not None:  # req CHK-1: object authorization (step 3) before the idempotency check (step 4)
        authorize()
    key = read_idempotency_key(request, required=mode == "required")
    if key is None:
        return handler()
    scope = credential or request_credential(request)
    if scope is None:
        raise IdempotencyKeyUnsupported()
    key_request = KeyRequest(
        credential=scope,
        key=key,
        method=request.method.upper(),
        path=request.path,
        fingerprint=request_fingerprint(request),
    )

    def run() -> tuple[Response, StoredOutcome]:
        response = _completed(handler, render_error)
        return response, _outcome_of(response)

    try:
        response, outcome = execute_once(
            key_request,
            run,
            keep=lambda stored: stored.status_code < _SERVER_ERROR and stored.status_code not in _NOT_STORED,
            retention=retention(),
        )
    except KeyBusy as error:
        raise RequestInProgress() from error
    except KeyReused as error:
        raise IdempotencyKeyReuse() from error
    return response if response is not None else _replay(request, outcome)


def purge_expired_idempotency_records(*, batch_size: int = 1000) -> int:
    """Delete expired ``Idempotency-Key`` records; returns how many were deleted."""
    return purge_expired_records(batch_size=batch_size)


def _completed(handler: Callable[[], Response], render_error: Callable[[Exception], Response | None]) -> Response:
    try:
        return handler()
    except Exception as error:
        rendered = render_error(error)
        if rendered is None or rendered.status_code >= _SERVER_ERROR:
            raise
        return rendered


def _outcome_of(response: Response) -> StoredOutcome:
    body = getattr(response, "data", None)
    return StoredOutcome(
        status_code=response.status_code,
        body=None if body is None else json.loads(json.dumps(body, cls=JSONEncoder)),
        location=response.get("Location") or "",
    )


def _replay(request: Any, outcome: StoredOutcome) -> Response:
    body = outcome.body
    if isinstance(body, dict) and isinstance(body.get("error"), dict) and "request_id" in body["error"]:
        body = {**body, "error": {**body["error"], "request_id": get_request_id(request)}}
    response = Response(body, status=outcome.status_code)
    if outcome.location:
        response["Location"] = outcome.location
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
    "MechanismIdempotencyParameter",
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
