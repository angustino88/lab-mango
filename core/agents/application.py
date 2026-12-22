"""Agent enrollment provisioning and proof-of-possession commands."""

import base64
import binascii
import hashlib
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone

from core.agents.contracts import CreateEnrollmentGrantInput, EnrollmentGrantIssued
from core.agents.exceptions import (
    AgentEnrollmentConflict,
    AgentEquipmentNotFound,
    AgentProofInvalid,
    AgentRequestUnauthenticated,
    EnrollmentGrantInvalid,
)
from core.agents.models import AgentIdentity, EnrollmentGrant
from core.common.contracts import ActorContext
from core.common.db.idempotency import try_claim_operation
from core.common.domain.errors import Conflict, Forbidden, ValidationFailed
from core.labs.features.equipment.public import lock_monitoring_computing
from core.labs.features.license_checks.public import (
    LicenseCheckRunAcknowledgment,
    LicenseCheckRunInput,
    report_license_check_run,
)
from core.labs.features.monitoring.contracts import DeviceObservationInput, ObservationAcknowledgment
from core.labs.features.monitoring.public import (
    InvalidateDeviceConnectionsInput,
    invalidate_device_connections,
    observation_operation_scope,
    observe_devices,
)
from core.labs.models import Equipment
from core.routing.public import publish_agent_identity

GRANT_PREFIX = "eg_"
ENROLLMENT_CONTEXT = b"labmango-enroll-v1"
REQUEST_SIGNATURE_CONTEXT = b"labmango-agent-request-v1"
_NONCE_MIN_BYTES = 16
_NONCE_MAX_CHARS = 64
# How long after its last heartbeat the service still counts as the one that reports for its computer.
SERVICE_REPORTS_FOR = timedelta(hours=24)


@dataclass(frozen=True, slots=True)
class SignedAgentRequest:
    """Evidence an agent presents on a device request (``X-Agent-*`` headers plus the request)."""

    agent_uid: str
    timestamp: str
    nonce: str
    signature: str
    method: str
    path: str
    body: bytes


@dataclass(frozen=True, slots=True)
class AuthenticatedAgent:
    identity: AgentIdentity
    # Signed with the desktop app's key, which any user of the computer can read: no command calls.
    is_app: bool = False


def agent_request_message(*, agent_uid: str, method: str, path: str, timestamp: str, nonce: str, body: bytes) -> bytes:
    """Bytes an agent signs for a device request; the device library must build the same bytes."""
    return b"\0".join(
        (
            REQUEST_SIGNATURE_CONTEXT,
            settings.BACKEND_ID.encode("ascii"),
            agent_uid.encode("ascii"),
            method.upper().encode("ascii"),
            path.encode("utf-8"),
            timestamp.encode("ascii"),
            nonce.encode("ascii"),
            hashlib.sha256(body).hexdigest().encode("ascii"),
        )
    )


def authenticate_agent_request(evidence: SignedAgentRequest) -> AuthenticatedAgent:
    """Verify a request signed with the identity's enrolled Ed25519 key, or with its desktop app's key.

    Interim device authentication until installation mTLS (docs/agent-platform/backend-api.md section 3)
    exists. Checks, all collapsed into one ``AgentRequestUnauthenticated``: canonical agent UID,
    timestamp within ``AGENT_REQUEST_MAX_SKEW_S``, nonce shape, an ACTIVE identity read from the
    database on every request (revocation applies to the next request), a valid signature, and a
    nonce not seen within the replay window. The replay guard is ``cache.add`` on the shared cache;
    the nonce is recorded only after the signature verifies, so forged requests cannot burn nonces.
    """
    denied = AgentRequestUnauthenticated("Agent request authentication failed.")
    try:
        agent_uid = UUID(evidence.agent_uid)
        timestamp = int(evidence.timestamp)
        nonce_bytes = _urlsafe_b64decode(evidence.nonce)
        signature = _urlsafe_b64decode(evidence.signature)
    except (ValueError, TypeError, binascii.Error) as error:
        raise denied from error
    if str(agent_uid) != evidence.agent_uid or not evidence.timestamp.isdigit():
        raise denied
    if len(nonce_bytes) < _NONCE_MIN_BYTES or len(evidence.nonce) > _NONCE_MAX_CHARS:
        raise denied
    max_skew = int(getattr(settings, "AGENT_REQUEST_MAX_SKEW_S", 300))
    if abs(timezone.now().timestamp() - timestamp) > max_skew:
        raise denied

    identity = (
        AgentIdentity.objects.select_related("equipment")
        .filter(agent_uid=agent_uid, state=AgentIdentity.State.ACTIVE)
        .first()
    )
    if identity is None:
        raise denied
    message = agent_request_message(
        agent_uid=evidence.agent_uid,
        method=evidence.method,
        path=evidence.path,
        timestamp=evidence.timestamp,
        nonce=evidence.nonce,
        body=evidence.body,
    )
    is_app = False
    if not _signed_by(identity.public_key, signature, message):
        is_app = bool(identity.app_public_key) and _signed_by(identity.app_public_key, signature, message)
        if not is_app:
            raise denied

    # Race guard: cache.add is atomic on the shared cache, so two concurrent replays cannot both win.
    if not cache.add(f"agents:request-nonce:{agent_uid}:{evidence.nonce}", 1, timeout=2 * max_skew + 1):
        raise denied
    return AuthenticatedAgent(identity=identity, is_app=is_app)


def _signed_by(public_key: str, signature: bytes, message: bytes) -> bool:
    try:
        key, _der = _public_key(public_key)
        key.verify(signature, message)
    except (ValueError, TypeError, InvalidSignature, AgentProofInvalid, UnicodeEncodeError):
        return False
    return True


def lock_current_identity(identity: AgentIdentity) -> AgentIdentity:
    """Lock the caller's identity row and make sure that the enrolled key which signed the request is still current.

    Call inside a transaction, before locking anything that belongs to the agent. A request signed with the old key
    can still be on its way when the computer is enrolled again or revoked.
    """
    current = AgentIdentity.objects.select_for_update().filter(pk=identity.pk).first()
    if (
        current is None
        or current.state != AgentIdentity.State.ACTIVE
        or current.public_key_sha256 != identity.public_key_sha256
        or current.enrolled_at != identity.enrolled_at
    ):
        raise AgentRequestUnauthenticated("Agent request authentication failed.")
    return current


@contextmanager
def agent_write(identity: AgentIdentity) -> Iterator[None]:
    """A transaction for what an agent writes about its own computer: refused if its key was replaced meanwhile.

    Locks the computer, then the identity, as device and license reports do; the write locks its rows after these.
    Telemetry batches do not use it: each sample is its own transaction there, and a sample accepted in the moment
    of a new enrollment still comes from the same computer.
    """
    with transaction.atomic():
        Equipment.objects.select_for_update(of=("self",)).filter(pk=identity.equipment_id).first()
        lock_current_identity(identity)
        yield


@transaction.atomic
def set_app_key(identity: AgentIdentity, *, public_key: str) -> AgentIdentity:
    """Register the key the computer's desktop app signs with, replacing an earlier one.

    ``identity`` is the caller authenticated with the enrolled key. Race guard: the identity row lock and the check
    that the enrolled key is still the one that signed; repeating the call changes nothing.
    """
    current = lock_current_identity(identity)
    try:
        _key, der = _public_key(public_key)
    except (ValueError, TypeError, AgentProofInvalid) as error:
        raise ValidationFailed("public_key must be a base64url Ed25519 public key.") from error
    digest = hashlib.sha256(der).hexdigest()
    if digest == current.public_key_sha256:
        raise ValidationFailed("The desktop app needs a key of its own.")
    if digest != current.app_public_key_sha256:
        current.app_public_key = public_key
        current.app_public_key_sha256 = digest
        current.save(update_fields=("app_public_key", "app_public_key_sha256", "modified"))
    return current


def refuse_app_report(identity: AgentIdentity) -> None:
    """The computer's service reports this itself: refuse the desktop app's report of the same thing.

    Every user of the computer can read the app's key, so its reports must not replace the service's. A computer where
    only the app runs keeps reporting through it.
    """
    seen = identity.service_last_seen_at
    if seen is not None and timezone.now() - seen < SERVICE_REPORTS_FOR:
        raise Forbidden("The service of this computer reports this itself.", code="reported_by_service")


def record_agent_heartbeat(
    identity: AgentIdentity, *, agent_version: str | None = None, is_app: bool = False
) -> datetime:
    """Record liveness for an authenticated identity; never revives a non-active identity.

    Single conditional UPDATE: if the identity was revoked or enrolled again after authentication, nothing is written.
    When ``agent_version`` is provided (e.g. after an agent auto-update), it is updated atomically.
    """
    now = timezone.now()
    updates: dict[str, Any] = {
        "last_seen_at": now,
        "modified": now,
    }
    if not is_app:
        updates["service_last_seen_at"] = now
    cleaned_version = (agent_version or "").strip()
    if cleaned_version:
        updates["agent_version"] = cleaned_version[:64]
    updated = AgentIdentity.objects.filter(
        pk=identity.pk,
        state=AgentIdentity.State.ACTIVE,
        public_key_sha256=identity.public_key_sha256,
        enrolled_at=identity.enrolled_at,
    ).update(**updates)
    if not updated:
        raise AgentRequestUnauthenticated("Agent request authentication failed.")
    first_heartbeat = identity.last_seen_at is None
    version_changed = bool(cleaned_version and cleaned_version[:64] != identity.agent_version)
    if first_heartbeat or version_changed:
        from core.websocket.publish_service import schedule_computing_monitoring_signal

        schedule_computing_monitoring_signal(
            identity.equipment_id,
            "agent_state_changed",
            {"state": identity.state},
        )
    return now


@transaction.atomic
def require_active_agent_identity(agent_uid: UUID, *, actor: Any = None) -> AgentIdentity:
    """Resolve and lock the active identity named by an agent credential.

    ``actor`` is accepted for a consistent application boundary; identity selection depends only
    on the credential UID and persisted active state.
    """
    try:
        return AgentIdentity.objects.select_for_update().get(agent_uid=agent_uid, state=AgentIdentity.State.ACTIVE)
    except AgentIdentity.DoesNotExist as error:
        raise AgentEnrollmentConflict("Agent identity is not active.") from error


def _urlsafe_b64decode(value: str) -> bytes:
    if not value or any(
        char not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_=" for char in value
    ):
        raise ValueError("Invalid base64url value.")
    padded = value + "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _public_key(raw: str) -> tuple[Ed25519PublicKey, bytes]:
    """Parse a base64url DER SubjectPublicKeyInfo Ed25519 public key."""
    der = _urlsafe_b64decode(raw)
    key = serialization.load_der_public_key(der)
    if not isinstance(key, Ed25519PublicKey):
        raise AgentProofInvalid("Only Ed25519 enrollment keys are accepted.")
    return key, der


def _grant_digest(grant: str) -> str:
    return hashlib.sha256(grant.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class EnrollAgentInput:
    grant: str
    public_key: str
    key_storage: str
    fingerprint: str
    agent_version: str
    proof: str


@transaction.atomic
def create_enrollment_grant(
    command: CreateEnrollmentGrantInput,
    *,
    actor: Any,
) -> EnrollmentGrantIssued:
    """Create pending agent identity and return a one-time grant exactly once."""
    if command.ttl_minutes < 1 or command.ttl_minutes > 60:
        raise ValueError("Enrollment grant TTL must be between 1 and 60 minutes.")

    try:
        equipment = Equipment.objects.select_for_update(of=("self",)).get(
            uid=command.equipment_uid, deleted_at__isnull=True, computing_profile__isnull=False
        )
    except Equipment.DoesNotExist as error:
        raise AgentEquipmentNotFound("Computing equipment was not found.") from error
    # Expired bootstrap identities are never valid credentials and should not strand re-enrollment.
    now = timezone.now()
    # A pending identity is stranded only when it has no usable grant left. A join on "some grant
    # expired" also matched identities that still held a fresh grant (e.g. after a recovery grant).
    usable_grant = EnrollmentGrant.objects.filter(
        agent=OuterRef("pk"),
        used_at__isnull=True,
        revoked_at__isnull=True,
        expires_at__gt=now,
    )
    AgentIdentity.objects.filter(equipment=equipment, state=AgentIdentity.State.PENDING).exclude(
        Exists(usable_grant)
    ).update(state=AgentIdentity.State.REVOKED, modified=now)
    if AgentIdentity.objects.filter(equipment=equipment, state=AgentIdentity.State.ACTIVE).exists():
        raise AgentEnrollmentConflict("Equipment already has an active agent.")
    if AgentIdentity.objects.filter(equipment=equipment, state=AgentIdentity.State.PENDING).exists():
        raise AgentEnrollmentConflict("Equipment already has a pending agent enrollment.")

    try:
        identity = AgentIdentity(equipment=equipment)
        identity.save(actor=actor)
    except IntegrityError as error:
        raise AgentEnrollmentConflict("Equipment already has a pending or active agent.") from error
    clear_grant = GRANT_PREFIX + secrets.token_urlsafe(32)
    expires_at = timezone.now() + timedelta(minutes=command.ttl_minutes)
    EnrollmentGrant(
        agent=identity,
        token_hash=_grant_digest(clear_grant),
        expires_at=expires_at,
    ).save(actor=actor)
    from core.websocket.publish_service import schedule_computing_monitoring_signal

    schedule_computing_monitoring_signal(
        equipment.pk,
        "agent_state_changed",
        {"state": identity.state},
    )
    return EnrollmentGrantIssued(
        agent_uid=identity.agent_uid,
        equipment_uid=equipment.uid,
        grant=clear_grant,
        expires_at=expires_at,
    )


@transaction.atomic
def issue_grant_for_agent(agent_id: int, ttl_minutes: int, *, actor: Any) -> EnrollmentGrantIssued:
    """Issue a new or recovery enrollment grant for an existing agent, revoking prior unredeemed grants."""
    if ttl_minutes < 1 or ttl_minutes > 60:
        raise ValueError("Enrollment grant TTL must be between 1 and 60 minutes.")

    agent = AgentIdentity.objects.select_for_update().get(pk=agent_id)
    if agent.state in (AgentIdentity.State.REVOKED, AgentIdentity.State.DECOMMISSIONED):
        raise AgentEnrollmentConflict("Cannot issue enrollment grant for revoked or decommissioned agent.")

    now = timezone.now()
    EnrollmentGrant.objects.filter(agent=agent, used_at__isnull=True, revoked_at__isnull=True).update(
        revoked_at=now,
        modified=now,
    )
    if agent.state != AgentIdentity.State.PENDING:
        # Recovery of an ACTIVE agent denies the old key until re-enrollment, so routing must drop
        # the live claim in the same transaction (lock order: identity -> SyncState -> projection).
        agent.state = AgentIdentity.State.PENDING
        agent.save(actor=actor, update_fields=("state", "modified"))
        invalidate_device_connections(
            InvalidateDeviceConnectionsInput(agent.equipment_id),
            actor=ActorContext(
                str(agent.agent_uid), "system", frozenset({"monitoring:invalidate"}), frozenset({agent.equipment_id})
            ),
        )
        publish_agent_identity(agent)

    clear_grant = GRANT_PREFIX + secrets.token_urlsafe(32)
    expires_at = now + timedelta(minutes=ttl_minutes)
    EnrollmentGrant(
        agent=agent,
        token_hash=_grant_digest(clear_grant),
        expires_at=expires_at,
    ).save(actor=actor)
    from core.websocket.publish_service import schedule_computing_monitoring_signal

    schedule_computing_monitoring_signal(
        agent.equipment_id,
        "agent_state_changed",
        {"state": agent.state},
    )
    return EnrollmentGrantIssued(
        agent_uid=agent.agent_uid,
        equipment_uid=agent.equipment.uid,
        grant=clear_grant,
        expires_at=expires_at,
    )


@transaction.atomic
def revoke_enrollment_grant(grant_id: int, *, actor: Any) -> None:
    """Revoke an unused grant; an already redeemed grant is immutable."""
    grant = EnrollmentGrant.objects.select_for_update().filter(pk=grant_id).first()
    if grant is None:
        raise EnrollmentGrantInvalid("Enrollment grant is invalid.")
    if grant.used_at is not None:
        raise EnrollmentGrantInvalid("A redeemed enrollment grant cannot be revoked.")
    if grant.revoked_at is None:
        grant.revoked_at = timezone.now()
        grant.save(actor=actor, update_fields=("revoked_at", "modified"))
        identity = AgentIdentity.objects.select_for_update().get(pk=grant.agent_id)
        if not EnrollmentGrant.objects.filter(
            agent=grant.agent,
            used_at__isnull=True,
            revoked_at__isnull=True,
            expires_at__gt=timezone.now(),
        ).exists():
            if identity.state == AgentIdentity.State.PENDING:
                identity.state = AgentIdentity.State.REVOKED
                identity.save(actor=actor, update_fields=("state", "modified"))
        from core.websocket.publish_service import schedule_computing_monitoring_signal

        schedule_computing_monitoring_signal(
            identity.equipment_id,
            "agent_state_changed",
            {"state": identity.state},
        )


@transaction.atomic
def transition_agent_state(agent_uid: UUID, state: str, *, actor: Any) -> AgentIdentity:
    """Revoke or decommission an enrolled identity without deleting its audit record."""
    allowed = {AgentIdentity.State.REVOKED, AgentIdentity.State.DECOMMISSIONED}
    if state not in allowed:
        raise ValueError("Only revoked or decommissioned terminal states are supported.")
    try:
        identity = AgentIdentity.objects.select_for_update().get(agent_uid=agent_uid)
    except AgentIdentity.DoesNotExist as error:
        raise AgentEnrollmentConflict("Agent identity was not found.") from error
    if identity.state in {AgentIdentity.State.REVOKED, AgentIdentity.State.DECOMMISSIONED}:
        return identity
    if identity.state != AgentIdentity.State.ACTIVE:
        raise AgentEnrollmentConflict("Only an active agent can be revoked or decommissioned.")
    identity.state = state
    identity.save(actor=actor, update_fields=("state", "modified"))
    invalidate_device_connections(
        InvalidateDeviceConnectionsInput(identity.equipment_id),
        actor=ActorContext(
            str(identity.agent_uid), "system", frozenset({"monitoring:invalidate"}), frozenset({identity.equipment_id})
        ),
    )
    publish_agent_identity(identity)
    now = timezone.now()
    EnrollmentGrant.objects.filter(agent=identity, used_at__isnull=True, revoked_at__isnull=True).update(
        revoked_at=now,
        modified=now,
    )
    from core.websocket.publish_service import schedule_computing_monitoring_signal

    schedule_computing_monitoring_signal(
        identity.equipment_id,
        "agent_state_changed",
        {"state": identity.state},
    )
    return identity


@transaction.atomic
def enroll_agent(command: EnrollAgentInput) -> AgentIdentity:
    """Redeem a one-time grant using a proof signed by the device-held private key."""
    if not command.grant.startswith(GRANT_PREFIX):
        raise EnrollmentGrantInvalid("Enrollment grant is invalid.")
    try:
        grant_record = (
            EnrollmentGrant.objects.select_for_update()
            .select_related("agent__equipment")
            .get(token_hash=_grant_digest(command.grant))
        )
    except EnrollmentGrant.DoesNotExist as error:
        raise EnrollmentGrantInvalid("Enrollment grant is invalid.") from error
    # Global agent write order: equipment (grant creation) -> grant -> identity ->
    # routing SyncState -> projection. Lock the identity explicitly after the
    # grant; select_related() above is only for reading the equipment relation.
    identity = AgentIdentity.objects.select_for_update().get(pk=grant_record.agent_id)
    if identity.state != AgentIdentity.State.PENDING:
        raise EnrollmentGrantInvalid("Enrollment grant is invalid.")
    grant_record.agent = identity
    if not grant_record.is_usable or grant_record.agent.state != AgentIdentity.State.PENDING:
        raise EnrollmentGrantInvalid("Enrollment grant is invalid.")

    try:
        key, der = _public_key(command.public_key)
        proof = _urlsafe_b64decode(command.proof)
        signed_message = b"\0".join(
            (
                ENROLLMENT_CONTEXT,
                settings.BACKEND_ID.encode("ascii"),
                str(grant_record.agent.agent_uid).encode("ascii"),
                _grant_digest(command.grant).encode("ascii"),
                der,
            )
        )
        key.verify(proof, signed_message)
    except (ValueError, TypeError, InvalidSignature, UnicodeEncodeError) as error:
        raise AgentProofInvalid("Enrollment proof is invalid.") from error

    digest = hashlib.sha256(der).hexdigest()
    # The identity's own previous key is not a conflict: recovery may re-enroll the same device key.
    if AgentIdentity.objects.filter(public_key_sha256=digest).exclude(pk=identity.pk).exists():
        raise AgentEnrollmentConflict("This public key is already enrolled.")
    if command.key_storage not in AgentIdentity.KeyStorage.values:
        raise ValueError("Unsupported key storage tier.")
    if len(command.fingerprint) > 128 or len(command.agent_version) > 64:
        raise ValueError("Enrollment metadata exceeds the permitted length.")
    if not command.agent_version.strip():
        raise ValueError("Agent version is required.")

    invalidate_device_connections(
        InvalidateDeviceConnectionsInput(identity.equipment_id),
        actor=ActorContext(
            str(identity.agent_uid), "system", frozenset({"monitoring:invalidate"}), frozenset({identity.equipment_id})
        ),
    )
    identity.activate(
        public_key=command.public_key,
        public_key_sha256=digest,
        key_storage=command.key_storage,
        agent_version=command.agent_version,
    )
    identity.fingerprint = command.fingerprint
    try:
        identity.save(
            update_fields=(
                "public_key",
                "public_key_sha256",
                "app_public_key",
                "app_public_key_sha256",
                "service_last_seen_at",
                "key_algorithm",
                "key_storage",
                "agent_version",
                "state",
                "enrolled_at",
                "fingerprint",
                "modified",
            )
        )
    except IntegrityError as error:
        cause = error.__cause__ or error
        constraint_name = getattr(getattr(cause, "diag", None), "constraint_name", None)
        if constraint_name == "agent_one_live_per_equipment":
            raise AgentEnrollmentConflict("Equipment already has a pending or active agent.") from error
        if constraint_name == "agent_public_key_sha256_uniq":
            raise AgentEnrollmentConflict("This public key is already enrolled.") from error
        raise
    # Identity is locked by this command before routing takes its stream lock.
    publish_agent_identity(identity)
    grant_record.used_at = timezone.now()
    grant_record.save(update_fields=("used_at", "modified"))
    from core.websocket.publish_service import schedule_computing_monitoring_signal

    schedule_computing_monitoring_signal(
        identity.equipment_id,
        "agent_state_changed",
        {"state": identity.state},
    )
    return identity


@dataclass(frozen=True, slots=True)
class ReportDeviceObservationsInput:
    identity: AgentIdentity
    observation: DeviceObservationInput


@transaction.atomic
def report_device_observations(command: ReportDeviceObservationsInput, *, actor: object) -> ObservationAcknowledgment:
    """Equipment -> identity -> monitoring; locks fence key rotation and revocation.

    Recheck the authenticated key and enrollment, not just ACTIVE state. Lifecycle
    invalidation takes the same identity lock before monitoring cursor updates.
    """
    identity = command.identity
    observation = command.observation
    scope = observation_operation_scope(
        computing_id=identity.equipment_id,
        generation_key=observation.generation_key,
        batch_key=observation.batch_key,
    )
    if not try_claim_operation(scope):
        raise Conflict("This request is still running.", code="request_in_progress")
    lock_monitoring_computing(identity.equipment_id)
    current = AgentIdentity.objects.select_for_update().get(pk=identity.pk)
    if (
        current.state != AgentIdentity.State.ACTIVE
        or current.public_key_sha256 != identity.public_key_sha256
        or current.enrolled_at != identity.enrolled_at
        or current.equipment_id != identity.equipment_id
    ):
        raise AgentRequestUnauthenticated("Agent request authentication failed.")
    if observation.generation_key != current.monitoring_generation_key:
        raise Conflict("Fetch the current monitoring policy before reporting.", code="observation_generation_mismatch")
    scoped_actor = ActorContext(
        str(current.agent_uid), "agent", frozenset({"monitoring:report"}), frozenset({current.equipment_id})
    )
    return observe_devices(observation, actor=scoped_actor)


@dataclass(frozen=True, slots=True)
class ReportLicenseCheckRunInput:
    identity: AgentIdentity
    run: LicenseCheckRunInput


@transaction.atomic
def report_license_check(command: ReportLicenseCheckRunInput) -> LicenseCheckRunAcknowledgment:
    """Equipment -> identity -> license checks, the same lock order as device observations.

    The identity is rechecked under its lock so a revoked or re-keyed agent cannot write licenses.
    """
    identity = command.identity
    lock_monitoring_computing(identity.equipment_id)
    current = AgentIdentity.objects.select_for_update().get(pk=identity.pk)
    if (
        current.state != AgentIdentity.State.ACTIVE
        or current.public_key_sha256 != identity.public_key_sha256
        or current.enrolled_at != identity.enrolled_at
        or current.equipment_id != identity.equipment_id
        or command.run.computing_id != current.equipment_id
    ):
        raise AgentRequestUnauthenticated("Agent request authentication failed.")
    return report_license_check_run(command.run)
