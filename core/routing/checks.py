"""Fail at deploy, not on the first sync request, when the routing sync credentials are misconfigured.

Only this backend's own settings are checked; nothing here names the Router (AUTH-11).
"""

from __future__ import annotations

import re
from uuid import UUID

from django.conf import settings
from django.core.checks import CheckMessage, Error, Tags, Warning, register

_SHA256_HEX = re.compile(r"^[0-9a-f]{64}$")
MAX_STATIC_TOKEN_HASHES = 2  # AUTH-2: the current token and, during rotation, the next one.


@register(Tags.security)
def check_routing_sync_static_tokens(app_configs, **kwargs):
    hashes = list(getattr(settings, "ROUTING_SYNC_STATIC_TOKEN_HASHES", []) or [])
    errors = []
    bad = [index for index, value in enumerate(hashes) if not _SHA256_HEX.fullmatch(str(value))]
    if bad:
        errors.append(
            Error(
                "ROUTING_SYNC_STATIC_TOKEN_HASHES must hold SHA-256 digests: 64 lowercase hex characters "
                f"(entries {', '.join(str(i + 1) for i in bad)} are not). Never list the token itself.",
                id="routing.E001",
            )
        )
    if len(hashes) > MAX_STATIC_TOKEN_HASHES:
        errors.append(
            Error(
                f"ROUTING_SYNC_STATIC_TOKEN_HASHES accepts at most {MAX_STATIC_TOKEN_HASHES} digests "
                "(current and next during rotation); remove retired tokens.",
                id="routing.E002",
            )
        )
    if len(set(hashes)) != len(hashes):
        errors.append(Error("ROUTING_SYNC_STATIC_TOKEN_HASHES lists a digest twice.", id="routing.E003"))
    return errors


@register(Tags.security)
def check_routing_sync_entra(app_configs, **kwargs):
    """Method A settings (AUTH-12, AUTH-13), checked where production settings apply (SSO-only)."""
    if not getattr(settings, "ENTRA_SSO_ONLY", False):
        return []
    errors: list[CheckMessage] = []
    tenants = [str(t).strip() for t in getattr(settings, "ROUTING_SYNC_ENTRA_TENANT_IDS", []) or []]
    canonical = []
    for tenant in tenants:
        try:
            canonical.append(str(UUID(tenant)))
        except ValueError:
            errors.append(Error(f"ROUTING_SYNC_ENTRA_TENANT_IDS entry {tenant!r} is not a UUID.", id="routing.E004"))
    if not tenants:
        errors.append(Error("ROUTING_SYNC_ENTRA_TENANT_IDS must list at least one tenant.", id="routing.E004"))
    allowed_jwks = {f"https://login.microsoftonline.com/{tenant}/discovery/v2.0/keys" for tenant in canonical}
    if canonical and getattr(settings, "ROUTING_SYNC_JWKS_URL", "") not in allowed_jwks:
        errors.append(
            Error(
                "ROUTING_SYNC_JWKS_URL must be the signing-key URL of a configured tenant "
                "(https://login.microsoftonline.com/<tenant>/discovery/v2.0/keys).",
                id="routing.E005",
            )
        )
    audience = str(getattr(settings, "ROUTING_SYNC_AUDIENCE", "") or "").strip()
    if not audience:
        errors.append(Error("ROUTING_SYNC_AUDIENCE is required (AUTH-13).", id="routing.E006"))
    elif audience != f"api://labmango-{getattr(settings, 'BACKEND_ID', '')}":
        errors.append(
            Warning(
                f"ROUTING_SYNC_AUDIENCE {audience!r} is not api://labmango-<BACKEND_ID>; make sure no other "
                "backend accepts the same audience (AUTH-13).",
                id="routing.W001",
            )
        )
    if not str(getattr(settings, "ROUTING_SYNC_REQUIRED_ROLE", "") or "").strip():
        errors.append(Error("ROUTING_SYNC_REQUIRED_ROLE is required (AUTH-15).", id="routing.E007"))
    return errors
