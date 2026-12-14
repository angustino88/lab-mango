"""Application write commands for scoped Audit Sessions (create, scan, update, complete, cancel)."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.labs.features.resource_audit.application.commands import (
    advisory_xact_lock,
    audit_result_to_item_status,
    create_audit_for_resource,
    ensure_authenticated_actor,
    normalize_audit_result,
    validate_idempotency_key,
)
from core.labs.features.resource_audit.exceptions import (
    AuditSessionClosedError,
    AuditSessionNotFoundError,
    IdempotencyKeyReuseError,
    InvalidAuditResultError,
    InvalidAuditScopeError,
    InvalidAuditSessionTransitionError,
)
from core.labs.features.resource_audit.queries.scope_expansion import (
    AuditScopeSpec,
    build_default_session_title,
    build_snapshot_for_resource,
    expand_audit_scope,
)
from core.labs.features.resource_audit.queries.selectors import resolve_resource_by_uid
from core.labs.features.resource_audit.queries.sessions import get_audit_session, get_session_summary
from core.labs.models.auditing.audit_session import (
    AuditSession,
    AuditSessionItem,
    AuditSessionItemMembership,
    AuditSessionItemStatus,
    AuditSessionStatus,
    ensure_audit_session_transition,
)
from core.labs.models.auditing.resource_audit import ResourceAudit
from core.labs.models.auditing.resource_change_log import ResourceChangeLog


@dataclass(frozen=True, slots=True)
class CreateAuditSessionInput:
    scope: AuditScopeSpec
    title: str = ""
    notes: str = ""
    idempotency_key: str | None = None


@dataclass(frozen=True, slots=True)
class CreatedAuditSession:
    session: AuditSession
    replayed: bool = False


@dataclass(frozen=True, slots=True)
class UpdateAuditSessionInput:
    session_id: int
    title: str | None = None
    notes: str | None = None


@dataclass(frozen=True, slots=True)
class RecordSessionScanInput:
    session_id: int
    resource_uid: str | uuid.UUID
    result: str = "PASS"
    remarks: str = ""
    audited_at: datetime | None = None
    idempotency_key: str | None = None


@dataclass(frozen=True, slots=True)
class RecordedSessionScan:
    audit: ResourceAudit
    item: AuditSessionItem
    summary: dict[str, Any]
    replayed: bool = False


@dataclass(frozen=True, slots=True)
class CompleteAuditSessionInput:
    session_id: int
    notes: str | None = None


@dataclass(frozen=True, slots=True)
class CancelAuditSessionInput:
    session_id: int
    notes: str | None = None


def _session_create_request_hash(command: CreateAuditSessionInput) -> str:
    s = command.scope
    body = {
        "title": command.title.strip(),
        "notes": command.notes.strip(),
        "scope_kind": s.scope_kind,
        "root_building_id": s.root_building_id,
        "root_room_id": s.root_room_id,
        "root_station_id": s.root_station_id,
        "root_bench_id": s.root_bench_id,
        "include_descendants": s.include_descendants,
        "include_licenses": s.include_licenses,
        "resource_types": sorted(s.resource_types),
        "department_id": s.department_id,
        "group_id": s.group_id,
        "owner_id": s.owner_id,
        "equipment_category_id": s.equipment_category_id,
        "equipment_kind_id": s.equipment_kind_id,
        "bench_group_id": s.bench_group_id,
        "license_category_id": s.license_category_id,
        "include_inactive": s.include_inactive,
        "resource_uids": sorted(str(u) for u in s.resource_uids),
        "source_session_id": s.source_session_id,
    }
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _session_scan_request_hash(command: RecordSessionScanInput) -> str:
    body = {
        "session_id": command.session_id,
        "resource_uid": str(command.resource_uid),
        "result": normalize_audit_result(command.result),
        "remarks": (command.remarks or "").strip(),
        "audited_at": command.audited_at.isoformat() if command.audited_at else None,
    }
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _validate_scope_relations(scope: AuditScopeSpec) -> None:
    if scope.group_id is not None and scope.department_id is not None:
        from core.labs.models.resource.base.resource import Group

        grp = Group.objects.filter(pk=scope.group_id).values("department_id").first()
        if grp is None:
            raise InvalidAuditScopeError(f"Group {scope.group_id} does not exist.")
        if grp["department_id"] != scope.department_id:
            raise InvalidAuditScopeError("The selected group does not belong to the selected department.")

    if scope.equipment_kind_id is not None and scope.equipment_category_id is not None:
        from core.labs.models.resource.equipment.reference_data import EquipmentKind

        kind = EquipmentKind.objects.filter(pk=scope.equipment_kind_id).values("category_id").first()
        if kind is None:
            raise InvalidAuditScopeError(f"Equipment kind {scope.equipment_kind_id} does not exist.")
        if kind["category_id"] != scope.equipment_category_id:
            raise InvalidAuditScopeError("The selected equipment kind does not belong to the selected category.")


def create_audit_session(command: CreateAuditSessionInput, *, actor: Any) -> CreatedAuditSession:
    """Create a scoped audit session and snapshot its expected items atomically (idempotent via Idempotency-Key)."""
    ensure_authenticated_actor(actor)
    key: str | None = None
    request_hash = ""
    if command.idempotency_key is not None:
        key = validate_idempotency_key(command.idempotency_key)
        request_hash = _session_create_request_hash(command)

    _validate_scope_relations(command.scope)

    with transaction.atomic():
        if key is not None:
            advisory_xact_lock(f"audit-session:{actor.pk}:{key}")
            existing = AuditSession.objects.filter(started_by=actor, idempotency_key=key).first()
            if existing is not None:
                if existing.request_hash != request_hash:
                    raise IdempotencyKeyReuseError("Idempotency-Key was already used with a different session scope.")
                return CreatedAuditSession(session=get_audit_session(existing.pk), replayed=True)

        expanded = expand_audit_scope(command.scope, enforce_limit=True)
        if not expanded:
            raise InvalidAuditScopeError("No auditable resources matched the selected scope.")

        s = command.scope
        title = command.title.strip() or build_default_session_title(s)

        session = AuditSession(
            title=title[:160],
            notes=command.notes.strip(),
            status=AuditSessionStatus.IN_PROGRESS.value,
            scope_kind=s.scope_kind,
            root_building_id=s.root_building_id,
            root_room_id=s.root_room_id,
            root_station_id=s.root_station_id,
            root_bench_id=s.root_bench_id,
            include_descendants=s.include_descendants,
            include_licenses=s.include_licenses,
            resource_types=list(s.resource_types),
            department_id=s.department_id,
            group_id=s.group_id,
            owner_id=s.owner_id,
            equipment_category_id=s.equipment_category_id,
            equipment_kind_id=s.equipment_kind_id,
            bench_group_id=s.bench_group_id,
            license_category_id=s.license_category_id,
            include_inactive=s.include_inactive,
            source_session_id=s.source_session_id,
            started_by=actor,
            started_at=timezone.now(),
            idempotency_key=key,
            request_hash=request_hash,
        )
        session.save(actor=actor)

        AuditSessionItem.objects.bulk_create(
            [
                AuditSessionItem(
                    session=session,
                    resource_content_type_id=item.content_type_id,
                    resource_object_id=item.object_id,
                    resource_uid=item.uid,
                    resource_type=item.resource_type,
                    membership=AuditSessionItemMembership.EXPECTED.value,
                    status=AuditSessionItemStatus.PENDING.value,
                    expected_parent_uid=item.parent_uid,
                    expected_sku=item.sku[:64],
                    expected_name=item.name[:255],
                    expected_serial_number=item.serial_number[:128],
                    expected_location_path=item.location_path[:255],
                    expected_category=item.category[:120],
                    expected_department=item.department[:120],
                    expected_group=item.group[:120],
                )
                for item in expanded
            ],
            batch_size=500,
        )

        return CreatedAuditSession(session=get_audit_session(session.pk), replayed=False)


@transaction.atomic
def update_audit_session(command: UpdateAuditSessionInput, *, actor: Any) -> AuditSession:
    """Update title or notes on an in-progress audit session."""
    ensure_authenticated_actor(actor)
    session = AuditSession.objects.select_for_update().filter(pk=command.session_id).first()
    if session is None:
        raise AuditSessionNotFoundError(f"Audit session {command.session_id} not found.")
    if session.status != AuditSessionStatus.IN_PROGRESS:
        raise AuditSessionClosedError("Completed or cancelled sessions cannot be edited.")

    update_fields = ["last_modified_by", "modified"]
    session.last_modified_by = actor
    if command.title is not None:
        cleaned = command.title.strip()
        if not cleaned:
            raise InvalidAuditScopeError("Session title cannot be blank.")
        session.title = cleaned[:160]
        update_fields.append("title")
    if command.notes is not None:
        session.notes = command.notes.strip()
        update_fields.append("notes")

    session.save(update_fields=update_fields)
    return get_audit_session(session.pk)


def record_session_scan(command: RecordSessionScanInput, *, actor: Any) -> RecordedSessionScan:
    """Record a scan/verdict inside an AuditSession atomically.

    Race guards (write-safety section 2):
    - Optional Idempotency-Key serialized by advisory lock ``resource-audit:{actor}:{key}`` and
      backed by ``resource_audit_idempotency_uniq``.
    - Locks ``AuditSession`` first (``select_for_update``), then ``AuditSessionItem`` (canonical lock order),
      serializing against concurrent scans of the same resource and against ``complete_audit_session``.
    """
    ensure_authenticated_actor(actor)
    norm_result = normalize_audit_result(command.result)
    item_status = audit_result_to_item_status(norm_result)

    key: str | None = None
    request_hash = ""
    if command.idempotency_key is not None:
        key = validate_idempotency_key(command.idempotency_key)
        request_hash = _session_scan_request_hash(command)

    with transaction.atomic():
        if key is not None:
            advisory_xact_lock(f"resource-audit:{actor.pk}:{key}")
            existing = (
                ResourceAudit.objects.select_related("auditor", "resource_content_type", "session")
                .filter(auditor=actor, idempotency_key=key)
                .first()
            )
            if existing is not None:
                if existing.request_hash != request_hash or existing.session_id != command.session_id:
                    raise IdempotencyKeyReuseError("Idempotency-Key was already used with a different request.")
                item = AuditSessionItem.objects.select_related(
                    "scanned_by", "latest_audit", "latest_audit__auditor"
                ).get(session_id=command.session_id, resource_uid=existing.resource_uid)
                return RecordedSessionScan(
                    audit=existing,
                    item=item,
                    summary=get_session_summary(command.session_id),
                    replayed=True,
                )

        session = AuditSession.objects.select_for_update().filter(pk=command.session_id).first()
        if session is None:
            raise AuditSessionNotFoundError(f"Audit session {command.session_id} not found.")
        if session.status != AuditSessionStatus.IN_PROGRESS:
            raise AuditSessionClosedError("Cannot record scans on a completed or cancelled audit session.")

        resource: Any = resolve_resource_by_uid(command.resource_uid)
        clean_remarks = (command.remarks or "").strip()

        existing_item = (
            AuditSessionItem.objects.select_for_update().filter(session=session, resource_uid=resource.uid).first()
        )

        if existing_item is None and norm_result == ResourceAudit.Result.MISSING.value:
            raise InvalidAuditResultError(
                "An out-of-scope resource scanned during a session cannot be recorded as MISSING."
            )
        if (
            existing_item is not None
            and existing_item.membership == AuditSessionItemMembership.UNEXPECTED
            and norm_result == ResourceAudit.Result.MISSING.value
        ):
            raise InvalidAuditResultError("An unexpected scanned item cannot be marked as MISSING.")

        audit = create_audit_for_resource(
            resource=resource,
            result=norm_result,
            remarks=clean_remarks,
            audited_at=command.audited_at,
            actor=actor,
            session=session,
            idempotency_key=key,
            request_hash=request_hash,
        )

        if existing_item is not None:
            existing_item.status = item_status
            existing_item.latest_audit = audit
            existing_item.scanned_at = audit.audited_at
            existing_item.scanned_by = actor
            existing_item.remarks = audit.remarks
            existing_item.save(
                update_fields=["status", "latest_audit", "scanned_at", "scanned_by", "remarks", "modified"]
            )
            item = existing_item
        else:
            snap = build_snapshot_for_resource(resource)
            try:
                with transaction.atomic():
                    item = AuditSessionItem.objects.create(
                        session=session,
                        resource_content_type_id=snap.content_type_id,
                        resource_object_id=snap.object_id,
                        resource_uid=snap.uid,
                        resource_type=snap.resource_type,
                        membership=AuditSessionItemMembership.UNEXPECTED.value,
                        status=item_status,
                        expected_parent_uid=snap.parent_uid,
                        expected_sku=snap.sku[:64],
                        expected_name=snap.name[:255],
                        expected_serial_number=snap.serial_number[:128],
                        expected_location_path=snap.location_path[:255],
                        expected_category=snap.category[:120],
                        expected_department=snap.department[:120],
                        expected_group=snap.group[:120],
                        latest_audit=audit,
                        scanned_at=audit.audited_at,
                        scanned_by=actor,
                        remarks=audit.remarks,
                    )
            except IntegrityError as exc:
                diag = getattr(exc.__cause__, "diag", None)
                if getattr(diag, "constraint_name", None) != "audit_session_item_resource_uniq":
                    raise
                item = AuditSessionItem.objects.select_for_update().get(session=session, resource_uid=resource.uid)
                item.status = item_status
                item.latest_audit = audit
                item.scanned_at = audit.audited_at
                item.scanned_by = actor
                item.remarks = audit.remarks
                item.save(update_fields=["status", "latest_audit", "scanned_at", "scanned_by", "remarks", "modified"])

        item = AuditSessionItem.objects.select_related("scanned_by", "latest_audit", "latest_audit__auditor").get(
            pk=item.pk
        )
        return RecordedSessionScan(
            audit=audit,
            item=item,
            summary=get_session_summary(session.pk),
            replayed=False,
        )


@transaction.atomic
def complete_audit_session(command: CompleteAuditSessionInput, *, actor: Any) -> AuditSession:
    """Complete an audit session: mark remaining pending expected items MISSING and write MISSING ResourceAudits."""
    ensure_authenticated_actor(actor)
    session = AuditSession.objects.select_for_update().filter(pk=command.session_id).first()
    if session is None:
        raise AuditSessionNotFoundError(f"Audit session {command.session_id} not found.")

    if session.status == AuditSessionStatus.COMPLETED:
        return get_audit_session(session.pk)

    try:
        ensure_audit_session_transition(current=session.status, target=AuditSessionStatus.COMPLETED.value)
    except ValidationError as exc:
        raise InvalidAuditSessionTransitionError(
            f"Cannot complete an audit session in '{session.status}' state."
        ) from exc

    now = timezone.now()
    pending_items = list(
        AuditSessionItem.objects.select_for_update()
        .filter(
            session=session,
            membership=AuditSessionItemMembership.EXPECTED.value,
            status=AuditSessionItemStatus.PENDING.value,
        )
        .order_by("pk")
    )

    if pending_items:
        missing_remark = f"Not found during audit: {session.title}"[:255]
        audits_to_create = [
            ResourceAudit(
                resource_content_type_id=item.resource_content_type_id,
                resource_object_id=item.resource_object_id,
                resource_uid=item.resource_uid,
                session=session,
                audited_at=now,
                auditor=actor,
                result=ResourceAudit.Result.MISSING.value,
                remarks=missing_remark,
                creator=actor,
                last_modified_by=actor,
            )
            for item in pending_items
        ]
        created_audits = ResourceAudit.objects.bulk_create(audits_to_create, batch_size=500)
        for item, audit in zip(pending_items, created_audits, strict=True):
            item.status = AuditSessionItemStatus.MISSING.value
            item.latest_audit = audit
            item.scanned_at = now
            item.scanned_by = actor
            item.remarks = missing_remark
            # bulk_update() skips pre_save(), so auto_now ``modified`` must be set explicitly.
            item.modified = now
        # Every other audit write path appends a ResourceChangeLog row (create_audit_for_resource);
        # keep the per-resource history complete for MISSING audits written at completion too.
        ResourceChangeLog.objects.bulk_create(
            [
                ResourceChangeLog(
                    resource_content_type_id=audit.resource_content_type_id,
                    resource_object_id=str(audit.resource_object_id),
                    action=ResourceChangeLog.Action.CREATE,
                    field_name="audit",
                    new_value={
                        "audit_id": audit.id,
                        "session_id": session.id,
                        "result": audit.result,
                        "remarks": audit.remarks,
                        "audited_at": now.isoformat(),
                        "resource_uid": str(audit.resource_uid),
                    },
                    creator=actor,
                    last_modified_by=actor,
                )
                for audit in created_audits
            ],
            batch_size=500,
        )
        AuditSessionItem.objects.bulk_update(
            pending_items,
            ["status", "latest_audit", "scanned_at", "scanned_by", "remarks", "modified"],
            batch_size=500,
        )

    session.status = AuditSessionStatus.COMPLETED.value
    session.completed_by = actor
    session.completed_at = now
    session.last_modified_by = actor
    update_fields = ["status", "completed_by", "completed_at", "last_modified_by", "modified"]
    if command.notes is not None:
        session.notes = command.notes.strip()
        update_fields.append("notes")
    session.save(update_fields=update_fields)

    return get_audit_session(session.pk)


@transaction.atomic
def cancel_audit_session(command: CancelAuditSessionInput, *, actor: Any) -> AuditSession:
    """Cancel an in-progress audit session while preserving all recorded ResourceAudit history."""
    ensure_authenticated_actor(actor)
    session = AuditSession.objects.select_for_update().filter(pk=command.session_id).first()
    if session is None:
        raise AuditSessionNotFoundError(f"Audit session {command.session_id} not found.")

    if session.status == AuditSessionStatus.CANCELLED:
        return get_audit_session(session.pk)

    try:
        ensure_audit_session_transition(current=session.status, target=AuditSessionStatus.CANCELLED.value)
    except ValidationError as exc:
        raise InvalidAuditSessionTransitionError(
            f"Cannot cancel an audit session in '{session.status}' state."
        ) from exc

    now = timezone.now()
    session.status = AuditSessionStatus.CANCELLED.value
    session.completed_by = actor
    session.completed_at = now
    session.last_modified_by = actor
    update_fields = ["status", "completed_by", "completed_at", "last_modified_by", "modified"]
    if command.notes is not None:
        session.notes = command.notes.strip()
        update_fields.append("notes")
    session.save(update_fields=update_fields)

    return get_audit_session(session.pk)


__all__ = (
    "CancelAuditSessionInput",
    "CompleteAuditSessionInput",
    "CreateAuditSessionInput",
    "CreatedAuditSession",
    "RecordSessionScanInput",
    "RecordedSessionScan",
    "UpdateAuditSessionInput",
    "cancel_audit_session",
    "complete_audit_session",
    "create_audit_session",
    "record_session_scan",
    "update_audit_session",
)
