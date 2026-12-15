"""Authentication verifiers and principals for the internal routing sync API."""

from __future__ import annotations

import contextvars
import hashlib
import logging
import re
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import jwt
from django.conf import settings
from django.utils.crypto import constant_time_compare
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from jwt import PyJWK, PyJWKClient
from rest_framework import authentication, permissions, status
from rest_framework.exceptions import APIException
from rest_framework.request import Request

from core.routing.api import auth_failures as sync_auth_failures

logger = logging.getLogger(__name__)

# Signing keys (AUTH-14). The fetch runs on Django's shared sync thread (adrf runs ``initial`` there), so it
# must be short; a refresh for an unknown ``kid`` happens at most once a minute, and keys are re-read hourly
# so a key Entra withdraws stops being accepted.
JWKS_TIMEOUT_S = 5
JWKS_UNKNOWN_KID_REFRESH_S = 60
JWKS_COLD_RETRY_S = 10
JWKS_MAX_AGE_S = 3600
# Entra key IDs are short base64url-like strings; anything else is rejected before any key lookup.
_KID_RE = re.compile(r"^[A-Za-z0-9._~+/=-]{1,128}$")

# Entra access tokens are a few KB; a larger header is rejected before any parsing or hashing.
MAX_TOKEN_LENGTH = 16_384

_refresh_allowed: contextvars.ContextVar[bool] = contextvars.ContextVar("routing_sync_jwks_refresh", default=True)


@contextmanager
def jwks_refresh_suppressed() -> Iterator[None]:
    """Within this block, a token signed by an unknown key never triggers a signing-key fetch."""
    reset = _refresh_allowed.set(False)
    try:
        yield
    finally:
        _refresh_allowed.reset(reset)


class SigningKeyStore:
    """Signing keys of one JWKS URL, kept across Entra outages and refreshed with rate limits (AUTH-14).

    * A known ``kid`` is served from memory. Keys older than ``JWKS_MAX_AGE_S`` trigger a refresh; if the
      refresh fails, the previous keys keep working.
    * An unknown ``kid`` triggers a refresh at most once per ``JWKS_UNKNOWN_KID_REFRESH_S``.
    * A successful refresh replaces the whole set, so withdrawn keys are dropped.
    * With no keys yet and the endpoint unreachable, lookups raise ``PyJWKClientConnectionError`` (503),
      and the fetch is retried at most once per ``JWKS_COLD_RETRY_S``.
    """

    def __init__(self, url: str) -> None:
        self._client = PyJWKClient(url, cache_jwk_set=False, timeout=JWKS_TIMEOUT_S)
        self._keys: dict[str, PyJWK] = {}
        self._fetched_at: float | None = None
        self._attempted_at: float | None = None
        self._lock = threading.Lock()
        self._clock = time.monotonic

    def get_signing_key_from_jwt(self, token: str) -> PyJWK:
        kid = jwt.get_unverified_header(token).get("kid")
        if not isinstance(kid, str) or not _KID_RE.fullmatch(kid):
            raise jwt.PyJWKClientError("Token has no usable key ID.")
        with self._lock:
            now = self._clock()
            if self._should_refresh(kid, now):
                self._refresh(now)
            key = self._keys.get(kid)
            cold = self._fetched_at is None
        if key is not None:
            return key
        if cold:
            raise jwt.PyJWKClientConnectionError("No signing keys are available yet.")
        raise jwt.PyJWKClientError("Unknown signing key.")

    def _should_refresh(self, kid: str, now: float) -> bool:
        if self._fetched_at is None:
            return self._attempted_at is None or now - self._attempted_at >= JWKS_COLD_RETRY_S
        since_attempt = now - (self._attempted_at or 0.0)
        if kid not in self._keys:
            return _refresh_allowed.get() and since_attempt >= JWKS_UNKNOWN_KID_REFRESH_S
        return now - self._fetched_at >= JWKS_MAX_AGE_S and since_attempt >= JWKS_UNKNOWN_KID_REFRESH_S

    def _refresh(self, now: float) -> None:
        self._attempted_at = now
        try:
            keys = self._client.get_signing_keys()
        except (jwt.PyJWKClientError, jwt.PyJWTError, ValueError) as exc:
            # PyJWKClientConnectionError is a PyJWKClientError. Keep the previous keys (AUTH-14).
            logger.warning(
                "Routing sync signing-key refresh failed; keeping %d cached key(s).",
                len(self._keys),
                extra={"error_type": type(exc).__name__},
            )
            return
        self._keys = {key.key_id: key for key in keys if key.key_id}
        self._fetched_at = now


_JWKS_STORES: dict[str, SigningKeyStore] = {}
_JWKS_STORES_LOCK = threading.Lock()


def _get_jwks_client(url: str) -> SigningKeyStore:
    """Return the process-wide signing-key store for ``url``."""
    with _JWKS_STORES_LOCK:
        store = _JWKS_STORES.get(url)
        if store is None:
            store = _JWKS_STORES[url] = SigningKeyStore(url)
        return store


class _ReasonedAPIException(APIException):
    """API exception with a machine-readable ``reason`` for logs; the client sees only the generic detail."""

    default_reason = "invalid"

    def __init__(self, detail: Any = None, code: str | None = None, *, reason: str | None = None) -> None:
        super().__init__(detail, code)
        self.reason = reason or self.default_reason


class SyncAuthError(_ReasonedAPIException):
    status_code = status.HTTP_401_UNAUTHORIZED
    default_code = "unauthorized"
    default_detail = "Missing or invalid bearer token."


class SyncForbiddenError(_ReasonedAPIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "forbidden"
    default_detail = "Authenticated caller lacks the sync-read scope."


class SyncUnavailableError(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_code = "unavailable"
    default_detail = "Identity provider is temporarily unavailable."


@dataclass(frozen=True, slots=True)
class RoutingSyncPrincipal:
    """Authenticated caller for the private routing sync stream."""

    auth_method: str  # "entra_app" | "static_token"
    is_authenticated: bool = True
    pk: str = "routing_sync"

    def __str__(self) -> str:
        return f"RoutingSyncPrincipal({self.auth_method})"


class RoutingSyncAuthentication(authentication.BaseAuthentication):
    """Strict Bearer authentication supporting Method A (Entra App Token) and Method B (Static Token)."""

    def authenticate(self, request: Request) -> tuple[RoutingSyncPrincipal, str] | None:
        auth_header = request.META.get("HTTP_AUTHORIZATION")
        if not auth_header:
            return None

        parts = auth_header.split()
        if len(parts) != 2 or parts[0].lower() != "bearer":
            raise SyncAuthError(reason="malformed_header")

        token = parts[1].strip()
        if not token or len(token) > MAX_TOKEN_LENGTH:
            raise SyncAuthError(reason="malformed_header")

        # Method B: static bearer token (AUTH-2): only SHA-256 digests are configured.
        static_hashes = getattr(settings, "ROUTING_SYNC_STATIC_TOKEN_HASHES", [])
        if static_hashes:
            token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
            matched = False
            for accepted_hash in static_hashes:
                # Check every digest so the time taken does not reveal which one matched.
                matched |= constant_time_compare(token_hash, str(accepted_hash).strip().lower())
            if matched:
                return RoutingSyncPrincipal(auth_method="static_token"), token

        # Method A: Entra application token (RS256, AUTH-12).
        try:
            unverified_header = jwt.get_unverified_header(token)
        except (jwt.PyJWTError, ValueError, TypeError) as exc:
            raise SyncAuthError(reason="invalid_token") from exc

        if unverified_header.get("alg") != "RS256":
            raise SyncAuthError(reason="wrong_algorithm")

        jwks_url = getattr(settings, "ROUTING_SYNC_JWKS_URL", getattr(settings, "AAD_JWKS_URL", ""))
        if not jwks_url:
            raise SyncAuthError(reason="entra_not_configured")

        jwks_client = _get_jwks_client(jwks_url)
        try:
            if sync_auth_failures.exceeded(request):
                # A caller over its failure budget cannot make the backend fetch signing keys (AUTH-9).
                with jwks_refresh_suppressed():
                    signing_key = jwks_client.get_signing_key_from_jwt(token)
            else:
                signing_key = jwks_client.get_signing_key_from_jwt(token)
        except jwt.PyJWKClientConnectionError as exc:
            logger.warning("Routing sync signing keys are unavailable.", extra={"error_type": type(exc).__name__})
            raise SyncUnavailableError() from exc
        except (jwt.PyJWKClientError, jwt.PyJWTError) as exc:
            raise SyncAuthError(reason="unknown_signing_key") from exc

        expected_audience = getattr(
            settings,
            "ROUTING_SYNC_AUDIENCE",
            f"api://labmango-{getattr(settings, 'BACKEND_ID', 'dept_a')}",
        )
        try:
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                audience=expected_audience,
                leeway=60,
                options={
                    "verify_exp": True,
                    "verify_nbf": True,
                    "verify_aud": True,
                    # A token without these claims is rejected rather than treated as never expiring.
                    "require": ["exp", "nbf", "iss", "aud"],
                },
            )
        except jwt.ExpiredSignatureError as exc:
            raise SyncAuthError(reason="expired") from exc
        except jwt.ImmatureSignatureError as exc:
            raise SyncAuthError(reason="not_yet_valid") from exc
        except jwt.InvalidAudienceError as exc:
            raise SyncAuthError(reason="wrong_audience") from exc
        except jwt.MissingRequiredClaimError as exc:
            raise SyncAuthError(reason="missing_claim") from exc
        except jwt.PyJWTError as exc:
            raise SyncAuthError(reason="invalid_signature") from exc

        allowed_tenants = getattr(settings, "ROUTING_SYNC_ENTRA_TENANT_IDS", [])
        issuer = payload.get("iss", "")
        valid_issuers = {f"https://login.microsoftonline.com/{tid}/v2.0" for tid in allowed_tenants}
        if issuer not in valid_issuers:
            raise SyncAuthError(reason="wrong_issuer")

        # Application-only check: no delegated scopes
        if "scp" in payload:
            raise SyncForbiddenError(reason="delegated_token")
        if payload.get("idtyp") and payload.get("idtyp") != "app":
            raise SyncForbiddenError(reason="not_application_token")

        required_role = getattr(settings, "ROUTING_SYNC_REQUIRED_ROLE", "Routing.Sync.Read")
        roles = payload.get("roles", [])
        # A string claim would make ``in`` a substring test.
        if not isinstance(roles, list) or required_role not in roles:
            raise SyncForbiddenError(reason="missing_role")

        return RoutingSyncPrincipal(auth_method="entra_app"), token

    def authenticate_header(self, request: Request) -> str:
        return "Bearer"


class IsRoutingSyncAuthenticated(permissions.BasePermission):
    """Requires caller to be an authenticated RoutingSyncPrincipal."""

    def has_permission(self, request: Request, view: Any) -> bool:
        principal = getattr(request, "user", None)
        if isinstance(principal, RoutingSyncPrincipal) and principal.is_authenticated:
            return True
        return False


class RoutingSyncAuthScheme(OpenApiAuthenticationExtension):
    target_class = "core.routing.api.authentication.RoutingSyncAuthentication"
    name = "routingSyncBearerAuth"

    def get_security_definition(self, auto_schema: Any) -> dict[str, Any]:
        return {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
        }
