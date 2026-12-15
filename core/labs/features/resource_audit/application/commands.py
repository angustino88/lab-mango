"""Application write commands for single-resource audits (by UID, with idempotency)."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.db import connection, transaction
from django.utils import timezone

from core.labs.features.resource_audit.exceptions import (
    AuditPermissionDeniedError,
    AuditSessionClosedError,
    IdempotencyKeyReuseError,
    InvalidAuditResultError,
    InvalidIdempotencyKeyError,
    ResourceAuditNotFoundError,
)
from core.labs.features.resource_audit.queries.selectors import resolve_resource_by_uid
from core.labs.models.auditing.audit_session import (
    AuditSession,
    AuditSessionItem,
    AuditSessionItemMembership,
    AuditSessionItemStatus,
    AuditSessionStatus,
)
from core.labs.models.auditing.resource_audit import ResourceAudit
from core.labs.models.auditing.resource_change_log import ResourceChangeLog

MAX_IDEMPOTENCY_KEY_LENGTH = 128

_RESULT_TO_ITEM_STATUS: dict[str, str] = {
    ResourceAudit.Result.PASS.value: AuditSessionItemStatus.PASS.value,
    ResourceAudit.Result.FAIL.value: AuditSessionItemStatus.FAIL.value,
    ResourceAudit.Result.MISSING.value: AuditSessionItemStatus.MISSING.value,
    ResourceAudit.Result.NOT_ASSESSED.value: AuditSessionItemStatus.NOT_ASSESSED.value,
}


@dataclass(frozen=True, slots=True)
class RecordAuditByUidInput:
    uid: str | uuid.UUID
    resource_type: str | None = None
    result: str = "PASS"
    remarks: str = ""
    audited_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class RecordedAudit:
    """Result of an idempotent record: the audit and whether it was stored by an earlier request."""

    audit: ResourceAudit
    replayed: bool = False


@dataclass(frozen=True, slots=True)
class UpdateResourceAuditInput:
    audit_id: int
    result: str | None = None
    remarks: str | None = None
    audited_at: datetime | None = None


def normalize_audit_result(result_raw: str) -> str:
    cleaned = (result_raw or "").strip().upper()
    if cleaned in ("PASS", "PASSED", "OK"):
        return ResourceAudit.Result.PASS.value
    if cleaned in ("FAIL", "FAILED", "NOK"):
        return ResourceAudit.Result.FAIL.value
    if cleaned in ("MISSING", "NOT_FOUND", "NOT FOUND"):
        return ResourceAudit.Result.MISSING.value
    if cleaned in ("NOT_ASSESSED", "NOT-ASSESSED", "NOT ASSESSED"):
        return ResourceAudit.Result.NOT_ASSESSED.value
    raise InvalidAuditResultError(
        f"Invalid audit result '{result_raw}'. Expected one of: PASS, FAIL, MISSING, NOT_ASSESSED."
    )


def audit_result_to_item_status(result: str) -> str:
    return _RESULT_TO_ITEM_STATUS[normalize_audit_result(result)]


def ensure_authenticated_actor(actor: Any) -> None:
    if not actor or not getattr(actor, "is_authenticated", False):
        raise AuditPermissionDeniedError("Authentication required to perform an audit action.")


def advisory_xact_lock(key: str) -> None:
    number = int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], "big", signed=True)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [number])


def validate_idempotency_key(idempotency_key: str) -> str:
    key = (idempotency_key or "").strip()
    if not key or len(key) > MAX_IDEMPOTENCY_KEY_LENGTH:
        raise InvalidIdempotencyKeyError(f"Idempotency-Key must be 1 to {MAX_IDEMPOTENCY_KEY_LENGTH} characters.")
    return key


def create_audit_for_resource(
    *,
    resource: Any,
    result: str,
    remarks: str,
    audited_at: datetime | None,
    actor: Any,
    session: AuditSession | None = None,
    idempotency_key: str | None = None,
    request_hash: str = "",
) -> ResourceAudit:
    norm_result = normalize_audit_result(result)
    when = audited_at or timezone.now()
    clean_remarks = (remarks or "").strip()

    audit = resource.record_audit(
        auditor=actor,
        result=norm_result,
        remarks=clean_remarks,
        audited_at=when,
        session=session,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
    )

    ResourceChangeLog.objects.create(
        resource=resource,
        action=ResourceChangeLog.Action.CREATE,
        field_name="audit",
        new_value={
            "audit_id": audit.id,
            "session_id": session.id if session is not None else None,
            "result": norm_result,
            "remarks": clean_remarks,
            "audited_at": when.isoformat(),
            "resource_uid": str(resource.uid),
        },
        creator=actor,
        last_modified_by=actor,
    )
    return audit


@transaction.atomic
def record_audit_by_uid(command: RecordAuditByUidInput, *, actor: Any) -> ResourceAudit:
    """Record an ad-hoc audit for a resource identified by its system UUID."""
    ensure_authenticated_actor(actor)
    resource = resolve_resource_by_uid(command.uid, resource_type=command.resource_type)
    return create_audit_for_resource(
        resource=resource,
        result=command.result,
        remarks=command.remarks,
        audited_at=command.audited_at,
        actor=actor,
    )


def _uid_request_hash(command: RecordAuditByUidInput) -> str:
    body = {
        "uid": str(command.uid),
        "resource_type": command.resource_type,
        "result": normalize_audit_result(command.result),
        "remarks": (command.remarks or "").strip(),
        "audited_at": command.audited_at.isoformat() if command.audited_at else None,
    }
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def record_audit_by_uid_once(
    command: RecordAuditByUidInput,
    *,
    actor: Any,
    idempotency_key: str,
) -> RecordedAudit:
    """Record an ad-hoc audit by UID at most once per (auditor, Idempotency-Key) (RW-6)."""
    ensure_authenticated_actor(actor)
    key = validate_idempotency_key(idempotency_key)
    request_hash = _uid_request_hash(command)
    with transaction.atomic():
        advisory_xact_lock(f"resource-audit:{actor.pk}:{key}")
        existing = (
            ResourceAudit.objects.select_related("auditor", "resource_content_type", "session")
            .filter(auditor=actor, idempotency_key=key)
            .first()
        )
        if existing is not None:
            if existing.request_hash != request_hash:
                raise IdempotencyKeyReuseError("Idempotency-Key was already used with a different request.")
            return RecordedAudit(audit=existing, replayed=True)
        resource = resolve_resource_by_uid(command.uid, resource_type=command.resource_type)
        audit = create_audit_for_resource(
            resource=resource,
            result=command.result,
            remarks=command.remarks,
            audited_at=command.audited_at,
            actor=actor,
            idempotency_key=key,
            request_hash=request_hash,
        )
        return RecordedAudit(audit=audit)


@transaction.atomic
def update_resource_audit(command: UpdateResourceAuditInput, *, actor: Any) -> ResourceAudit:
    """Update fields on an existing audit record (blocked if belonging to a closed session)."""
    ensure_authenticated_actor(actor)

    audit = (
        ResourceAudit.objects.select_related("auditor", "resource_content_type", "session")
        .filter(pk=command.audit_id)
        .first()
    )
    if audit is None:
        raise ResourceAuditNotFoundError(f"Resource audit with ID {command.audit_id} not found.")

    session: AuditSession | None = None
    if audit.session_id is not None:
        session = AuditSession.objects.select_for_update().get(pk=audit.session_id)
        if session.status != AuditSessionStatus.IN_PROGRESS:
            raise AuditSessionClosedError("Audits in a completed or cancelled session cannot be edited.")

    update_fields = ["last_modified_by"]
    audit.last_modified_by = actor
    old_state = {"result": audit.result, "remarks": audit.remarks}

    if command.result is not None:
        norm = normalize_audit_result(command.result)
        if session is not None:
            linked_item = AuditSessionItem.objects.filter(
                session=session,
                latest_audit_id=audit.pk,
            ).first()
            if (
                linked_item is not None
                and linked_item.membership == AuditSessionItemMembership.UNEXPECTED
                and norm == ResourceAudit.Result.MISSING.value
            ):
                raise InvalidAuditResultError("An unexpected scanned item cannot be marked as MISSING.")
        audit.result = norm
        update_fields.append("result")

    if command.remarks is not None:
        audit.remarks = command.remarks.strip()
        update_fields.append("remarks")

    if command.audited_at is not None:
        audit.audited_at = command.audited_at
        update_fields.append("audited_at")

    audit.save(update_fields=update_fields)

    if session is not None:
        linked_item = (
            AuditSessionItem.objects.select_for_update().filter(session=session, latest_audit_id=audit.pk).first()
        )
        if linked_item is not None:
            linked_item.status = audit_result_to_item_status(audit.result)
            linked_item.remarks = audit.remarks
            linked_item.scanned_at = audit.audited_at
            linked_item.save(update_fields=["status", "remarks", "scanned_at", "modified"])

    if audit.resource:
        ResourceChangeLog.objects.create(
            resource=audit.resource,
            action=ResourceChangeLog.Action.UPDATE,
            field_name="audit",
            old_value=old_state,
            new_value={"result": audit.result, "remarks": audit.remarks},
            creator=actor,
            last_modified_by=actor,
        )

    return audit


@transaction.atomic
def delete_resource_audit(audit_id: int, *, actor: Any) -> None:
    """Delete a resource audit record (blocked if belonging to a closed session)."""
    ensure_authenticated_actor(actor)

    audit = ResourceAudit.objects.select_related("session").filter(pk=audit_id).first()
    if audit is None:
        raise ResourceAuditNotFoundError(f"Resource audit with ID {audit_id} not found.")

    session: AuditSession | None = None
    if audit.session_id is not None:
        session = AuditSession.objects.select_for_update().get(pk=audit.session_id)
        if session.status != AuditSessionStatus.IN_PROGRESS:
            raise AuditSessionClosedError("Audits in a completed or cancelled session cannot be deleted.")

    res = audit.resource
    resource_uid = audit.resource_uid
    old_state = {"audit_id": audit.id, "result": audit.result, "remarks": audit.remarks}

    linked_item = None
    if session is not None:
        linked_item = (
            AuditSessionItem.objects.select_for_update().filter(session=session, latest_audit_id=audit.pk).first()
        )

    audit.delete()

    if session is not None and linked_item is not None:
        previous = (
            ResourceAudit.objects.filter(session=session, resource_uid=resource_uid)
            .order_by("-audited_at", "-id")
            .first()
        )
        if previous is not None:
            linked_item.latest_audit = previous
            linked_item.status = audit_result_to_item_status(previous.result)
            linked_item.scanned_at = previous.audited_at
            linked_item.scanned_by_id = previous.auditor_id
            linked_item.remarks = previous.remarks
            linked_item.save(
                update_fields=["latest_audit", "status", "scanned_at", "scanned_by", "remarks", "modified"]
            )
        elif linked_item.membership == AuditSessionItemMembership.UNEXPECTED:
            linked_item.delete()
        else:
            linked_item.latest_audit = None
            linked_item.status = AuditSessionItemStatus.PENDING.value
            linked_item.scanned_at = None
            linked_item.scanned_by = None
            linked_item.remarks = ""
            linked_item.save(
                update_fields=["latest_audit", "status", "scanned_at", "scanned_by", "remarks", "modified"]
            )

    if res:
        ResourceChangeLog.objects.create(
            resource=res,
            action=ResourceChangeLog.Action.DELETE,
            field_name="audit",
            old_value=old_state,
            creator=actor,
            last_modified_by=actor,
        )
