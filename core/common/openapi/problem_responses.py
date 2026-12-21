"""Shared mechanism for resp DOC-2: document the problem responses an operation can return.

`config.schema.ProjectAutoSchema` calls `reachable_problem_statuses` for every operation and documents each
status the operation does not already declare. A status is added only when the view's configuration makes it
reachable, so the document never claims a response the code cannot send. What is left undocumented stays a
finding of the schema gate (`contract_rules.required_problem_statuses`): an endpoint without a rate limit
(SEC-10), without a role or scope check (SEC-16), or that ignores unknown query keys (QRY-1).

Two declarations correct what static inspection cannot see:
- a permission class that only checks who the caller is sets `identity_only = True`, so it does not imply 403;
- a view whose handler bypasses a shared step names the statuses it cannot return in
  `openapi_unreachable_problems`, e.g. `frozenset({"415"})` for a handler that reads the raw body.
  The declaration covers every method of the view, so a view with several writes lists only statuses none of
  them can return.
"""

from __future__ import annotations

from typing import Any

from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import AND, NOT, OR, AllowAny, IsAuthenticated, IsAuthenticatedOrReadOnly

SAFE_METHODS = frozenset({"get", "head", "options"})
# Permissions that decide only "is there a caller": they never answer 403 to an authenticated caller.
_IDENTITY_ONLY_PERMISSIONS = (AllowAny, IsAuthenticated, IsAuthenticatedOrReadOnly)

DESCRIPTIONS = {
    "400": "The request is malformed: an unparseable body or an unknown query parameter (QRY-1).",
    "401": "Credentials are missing, invalid, or expired (SEC-1).",
    "403": "The caller is authenticated but not allowed to perform this operation (SEC-16).",
    "404": "No readable resource matches the path identifier (CHK-1).",
    "415": "The request body uses a media type this operation does not accept (SAF-3).",
    "422": "One or more fields are invalid (BDY-6, VAL-7).",
    "429": "The caller exceeded the rate limit; retry after `Retry-After` (SEC-10).",
}


def is_public(operation: dict[str, Any]) -> bool:
    """An operation is public when its security allows the empty requirement (same test as the schema gate)."""
    security = operation.get("security")
    return security is not None and (security == [] or {} in security)


def _checks_role(permission: Any) -> bool:
    """True when the permission can deny an authenticated caller; composed permissions are checked by operand."""
    if isinstance(permission, AND):
        return _checks_role(getattr(permission, "op1", None)) or _checks_role(getattr(permission, "op2", None))
    if isinstance(permission, OR):
        # `A | B` admits a caller either operand admits: it denies only when both operands can deny.
        return _checks_role(getattr(permission, "op1", None)) and _checks_role(getattr(permission, "op2", None))
    if isinstance(permission, NOT):
        return True
    if permission is None or getattr(permission, "identity_only", False):
        return False
    return not isinstance(permission, _IDENTITY_ONLY_PERMISSIONS)


class _UnknownAuthenticator:
    """Stands in for the authenticators of a view that cannot list them during schema generation."""

    def authenticate_header(self, request: Any) -> str:
        return "unknown"


def _safe_call(view: Any, name: str, *, on_error: list[Any] | None = None) -> list[Any]:
    getter = getattr(view, name, None)
    if not callable(getter):
        return []
    try:
        return list(getter())
    except Exception:  # noqa: BLE001 - a view that cannot build these during schema generation
        return [] if on_error is None else on_error


def _has_body(operation: dict[str, Any]) -> bool:
    """True when the operation documents a request body with a real schema; `{}` is the placeholder of a plain
    APIView that never reads the body."""
    content = (operation.get("requestBody") or {}).get("content") or {}
    return any((media or {}).get("schema") not in (None, {}) for media in content.values())


def _challenges(view: Any, authenticators: list[Any]) -> bool:
    """DRF answers an unauthenticated caller with 401 only when the first authenticator returns a challenge for
    `WWW-Authenticate`; otherwise it answers 403."""
    if not authenticators:
        return False
    header = getattr(authenticators[0], "authenticate_header", None)
    if not callable(header):
        return False
    try:
        return bool(header(getattr(view, "request", None)))
    except Exception:  # noqa: BLE001 - a challenge that needs a real request is assumed to exist
        return True


def _validates_query(view: Any, method: str) -> bool:
    """True when the operation declares a query contract, which the shared `validate_query` enforces (QRY-1)."""
    if not callable(getattr(view, "validate_query", None)):
        return False
    contract = getattr(type(view), f"{method}_contract", None)
    return getattr(contract, "query", None) is not None


def reachable_problem_statuses(view: Any, path: str, method: str, operation: dict[str, Any]) -> list[str]:
    """Problem statuses this operation can return, derived from the view, in ascending order."""
    method = method.lower()
    body_write = method in {"post", "put", "patch"} and _has_body(operation)
    permissions = _safe_call(view, "get_permissions")
    public = is_public(operation)

    # A view that cannot list its authenticators is assumed to have some, so 401 stays documented.
    authenticators = _safe_call(view, "get_authenticators", on_error=[_UnknownAuthenticator()])
    role_check = any(_checks_role(permission) for permission in permissions)

    statuses: list[str] = []
    if body_write or _validates_query(view, method):
        statuses.append("400")
    if not public and _challenges(view, authenticators):
        statuses.append("401")
    csrf_check = method not in SAFE_METHODS and any(isinstance(a, SessionAuthentication) for a in authenticators)
    if role_check or (not public and csrf_check):
        statuses.append("403")
    if "{" in path:
        statuses.append("404")
    if body_write:
        statuses.extend(["415", "422"])
    if _safe_call(view, "get_throttles"):
        statuses.append("429")
    unreachable: frozenset[str] = getattr(view, "openapi_unreachable_problems", frozenset())
    return [status for status in statuses if status not in unreachable]
