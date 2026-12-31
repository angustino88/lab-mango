"""Signed command envelopes (docs/proposals/agent-remote-restart.md, "Envelope").

The agent verifies every command against a public key it pinned (installer or enrollment) before acting. The
private key is read only by the signing worker (``agents.commands.sign``); the web process holds public keys only.

Signed bytes, NUL-joined, ASCII except the hash input::

    labmango-agent-command-v1, backend_key, agent_uid, command_id, action,
    sha256_hex(canonical_json(params)), issued_at, expires_at

``canonical_json`` is UTF-8 JSON with sorted keys and no spaces. Times are UTC ``YYYY-MM-DDTHH:MM:SSZ``. Keys are
base64url DER SubjectPublicKeyInfo (as at enrollment); the signature is base64url without padding.
"""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils.crypto import constant_time_compare, salted_hmac

if TYPE_CHECKING:
    from core.agents.models import AgentCommand

COMMAND_SIGNATURE_CONTEXT = b"labmango-agent-command-v1"
ENVELOPE_VERSION = 1


@dataclass(frozen=True, slots=True)
class VerifyKey:
    key_id: str
    public_key: str  # base64url DER SubjectPublicKeyInfo


def wire_time(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def canonical_params(params: dict[str, Any]) -> bytes:
    return json.dumps(params, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def command_message(
    *,
    backend_key: str,
    agent_uid: str,
    command_id: str,
    action: str,
    params: dict[str, Any],
    issued_at: str,
    expires_at: str,
) -> bytes:
    """Bytes the signer signs and the agent verifies; the agent library must build the same bytes."""
    return b"\0".join(
        (
            COMMAND_SIGNATURE_CONTEXT,
            backend_key.encode("ascii"),
            agent_uid.encode("ascii"),
            command_id.encode("ascii"),
            action.encode("ascii"),
            hashlib.sha256(canonical_params(params)).hexdigest().encode("ascii"),
            issued_at.encode("ascii"),
            expires_at.encode("ascii"),
        )
    )


def verify_keys() -> tuple[VerifyKey, ...]:
    """``AGENT_COMMAND_VERIFY_KEYS``: ``key_id=base64url_spki`` pairs separated by ``;`` (two during rotation)."""
    raw = getattr(settings, "AGENT_COMMAND_VERIFY_KEYS", "") or ""
    keys = []
    for item in (part.strip() for part in raw.split(";")):
        if not item:
            continue
        key_id, _, public_key = item.partition("=")
        if not key_id or not public_key:
            raise ImproperlyConfigured("AGENT_COMMAND_VERIFY_KEYS entries are key_id=base64url_spki.")
        keys.append(VerifyKey(key_id=key_id.strip(), public_key=public_key.strip()))
    return tuple(keys)


def active_key_id() -> str:
    return getattr(settings, "AGENT_COMMAND_KEY_ID", "") or ""


def commands_enabled() -> bool:
    """Commands are offered only when the active signing key's public half is published to agents."""
    key_id = active_key_id()
    return bool(key_id) and any(key.key_id == key_id for key in verify_keys())


def request_mac(command: AgentCommand) -> str:
    """Proof that this application accepted the command: an HMAC under ``SECRET_KEY``, which the database never holds.

    It covers everything that decides what runs, where, until when and in whose name, so someone who can only write
    to the database cannot forge a row (or its author) that the signer accepts. It does not protect against a
    compromised application process, which holds ``SECRET_KEY``.
    """
    value = json.dumps(
        [
            settings.BACKEND_ID,
            str(command.agent.agent_uid),
            str(command.pk),
            command.agent_id,
            command.action,
            command.params,
            command.override_active_session,
            command.reason,
            command.created_by_id,
            command.expires_at.astimezone(UTC).isoformat(),
            *([command.override_booking_id] if command.override_booking_id is not None else []),
        ],
        sort_keys=True,
        separators=(",", ":"),
    )
    return salted_hmac("core.agents.commands.request", value, algorithm="sha256").hexdigest()


def request_mac_is_valid(command: AgentCommand) -> bool:
    return constant_time_compare(command.request_mac, request_mac(command))


def refuse_key_outside_signer() -> None:
    """Raise when this process was given the private key but is not the signer (design T3). Called at startup."""
    if getattr(settings, "AGENT_COMMAND_SIGNING_KEY_PATH", "") and not getattr(
        settings, "AGENT_COMMAND_IS_SIGNER", False
    ):
        raise ImproperlyConfigured(
            "AGENT_COMMAND_SIGNING_KEY_PATH is set on a process that is not the command signer. Set it only on the "
            "signer worker (AGENT_COMMAND_IS_SIGNER=True)."
        )


def check_signer_key() -> None:
    """On the signer, fail at startup (not at the first command) when the key is missing, unreadable or wrong."""
    if getattr(settings, "AGENT_COMMAND_IS_SIGNER", False):
        key_id, key = _signing_key()
        published = {item.key_id: item.public_key for item in verify_keys()}
        if published.get(key_id) != public_key_text(key.public_key()):
            raise ImproperlyConfigured(
                "AGENT_COMMAND_VERIFY_KEYS does not list the signing key's public half under AGENT_COMMAND_KEY_ID."
            )


def sign(message: bytes) -> tuple[str, str]:
    """Sign with the configured private key; returns ``(key_id, base64url signature)``. Signing worker only."""
    key_id, key = _signing_key()
    return key_id, _b64url(key.sign(message))


def _signing_key() -> tuple[str, Ed25519PrivateKey]:
    refuse_key_outside_signer()
    path = getattr(settings, "AGENT_COMMAND_SIGNING_KEY_PATH", "") or ""
    if not path or not active_key_id():
        raise ImproperlyConfigured("AGENT_COMMAND_SIGNING_KEY_PATH and AGENT_COMMAND_KEY_ID are required to sign.")
    try:
        key = serialization.load_pem_private_key(Path(path).read_bytes(), password=None)
    except (OSError, ValueError, TypeError) as error:
        raise ImproperlyConfigured(f"The agent command signing key cannot be read: {type(error).__name__}.") from error
    if not isinstance(key, Ed25519PrivateKey):
        raise ImproperlyConfigured("The agent command signing key must be Ed25519.")
    return active_key_id(), key


def public_key_text(key: Ed25519PublicKey) -> str:
    der = key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return _b64url(der)


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


__all__ = [
    "COMMAND_SIGNATURE_CONTEXT",
    "ENVELOPE_VERSION",
    "VerifyKey",
    "active_key_id",
    "canonical_params",
    "check_signer_key",
    "command_message",
    "commands_enabled",
    "public_key_text",
    "refuse_key_outside_signer",
    "request_mac",
    "request_mac_is_valid",
    "sign",
    "verify_keys",
    "wire_time",
]
