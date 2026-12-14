"""Read-only selectors and summary projections for AuditSession and AuditSessionItem."""

from __future__ import annotations

import uuid
from typing import Any

from django.db.models import Case, Count, IntegerField, Q, QuerySet, Value, When

from core.labs.features.resource_audit.exceptions import AuditSessionNotFoundError
from core.labs.models.auditing.audit_session import (
    AuditResourceType,
    AuditSession,
    AuditSessionItem,
    AuditSessionItemMembership,
    AuditSessionItemStatus,
)

_HIERARCHY_TYPE_ORDER: tuple[str, ...] = (
    AuditResourceType.ROOM.value,
    AuditResourceType.STATION.value,
    AuditResourceType.BENCH.value,
    AuditResourceType.EQUIPMENT.value,
    AuditResourceType.LICENSE.value,
)

_TYPE_SORT_ORDER = Case(
    When(resource_type=AuditResourceType.ROOM.value, then=Value(0)),
    When(resource_type=AuditResourceType.STATION.value, then=Value(1)),
    When(resource_type=AuditResourceType.BENCH.value, then=Value(2)),
    When(resource_type=AuditResourceType.EQUIPMENT.value, then=Value(3)),
    When(resource_type=AuditResourceType.LICENSE.value, then=Value(4)),
    default=Value(9),
    output_field=IntegerField(),
)


def _annotated_sessions_queryset() -> QuerySet[AuditSession]:
    expected = Q(items__membership=AuditSessionItemMembership.EXPECTED)
    return (
        AuditSession.objects.select_related(
            "root_building",
            "root_room",
            "root_station",
            "root_bench",
            "department",
            "group",
            "owner",
            "equipment_category",
            "equipment_kind",
            "bench_group",
            "license_category",
            "source_session",
            "started_by",
            "completed_by",
        )
        .annotate(
            expected_count=Count("items", filter=expected),
            pending_count=Count("items", filter=expected & Q(items__status=AuditSessionItemStatus.PENDING)),
            pass_count=Count("items", filter=expected & Q(items__status=AuditSessionItemStatus.PASS)),
            fail_count=Count("items", filter=expected & Q(items__status=AuditSessionItemStatus.FAIL)),
            missing_count=Count("items", filter=expected & Q(items__status=AuditSessionItemStatus.MISSING)),
            not_assessed_count=Count(
                "items",
                filter=expected & Q(items__status=AuditSessionItemStatus.NOT_ASSESSED),
            ),
            unexpected_count=Count("items", filter=Q(items__membership=AuditSessionItemMembership.UNEXPECTED)),
        )
        .order_by("-started_at", "-id")
    )


def list_audit_sessions(
    *,
    status: str | None = None,
    scope_kind: str | None = None,
    started_by_id: int | None = None,
    search: str | None = None,
) -> QuerySet[AuditSession]:
    """List audit sessions with live SQL reconciliation counts."""
    qs = _annotated_sessions_queryset()
    if status:
        qs = qs.filter(status=status.strip().lower())
    if scope_kind:
        qs = qs.filter(scope_kind=scope_kind.strip().lower())
    if started_by_id is not None:
        qs = qs.filter(started_by_id=started_by_id)
    if search:
        qs = qs.filter(Q(title__icontains=search) | Q(notes__icontains=search))
    return qs


def get_audit_session(session_id: int) -> AuditSession:
    """Retrieve one audit session with live SQL reconciliation counts."""
    session = _annotated_sessions_queryset().filter(pk=session_id).first()
    if session is None:
        raise AuditSessionNotFoundError(f"Audit session {session_id} not found.")
    return session


def get_session_summary(session_id: int) -> dict[str, Any]:
    """Compute live reconciliation summary + by-type breakdown for a session in 1 SQL query."""
    rows = list(
        AuditSessionItem.objects.filter(session_id=session_id)
        .values("resource_type")
        .annotate(
            expected_count=Count("id", filter=Q(membership=AuditSessionItemMembership.EXPECTED)),
            pending_count=Count(
                "id",
                filter=Q(membership=AuditSessionItemMembership.EXPECTED, status=AuditSessionItemStatus.PENDING),
            ),
            pass_count=Count(
                "id",
                filter=Q(membership=AuditSessionItemMembership.EXPECTED, status=AuditSessionItemStatus.PASS),
            ),
            fail_count=Count(
                "id",
                filter=Q(membership=AuditSessionItemMembership.EXPECTED, status=AuditSessionItemStatus.FAIL),
            ),
            missing_count=Count(
                "id",
                filter=Q(membership=AuditSessionItemMembership.EXPECTED, status=AuditSessionItemStatus.MISSING),
            ),
            not_assessed_count=Count(
                "id",
                filter=Q(membership=AuditSessionItemMembership.EXPECTED, status=AuditSessionItemStatus.NOT_ASSESSED),
            ),
            unexpected_count=Count("id", filter=Q(membership=AuditSessionItemMembership.UNEXPECTED)),
        )
    )
    # Hierarchy order (room → station → bench → equipment → license), matching the item list ordering.
    order_index = {rt: idx for idx, rt in enumerate(_HIERARCHY_TYPE_ORDER)}
    rows.sort(key=lambda r: order_index.get(r["resource_type"], 99))

    expected = sum(r["expected_count"] for r in rows)
    pending = sum(r["pending_count"] for r in rows)
    passed = sum(r["pass_count"] for r in rows)
    failed = sum(r["fail_count"] for r in rows)
    missing = sum(r["missing_count"] for r in rows)
    not_assessed = sum(r["not_assessed_count"] for r in rows)
    unexpected = sum(r["unexpected_count"] for r in rows)
    audited = passed + failed + missing + not_assessed
    progress_pct = round((audited / expected) * 100) if expected > 0 else 100

    return {
        "expected_count": expected,
        "audited_count": audited,
        "pending_count": pending,
        "pass_count": passed,
        "fail_count": failed,
        "missing_count": missing,
        "not_assessed_count": not_assessed,
        "unexpected_count": unexpected,
        "progress_pct": progress_pct,
        "by_type": rows,
    }


def list_audit_session_items(
    session_id: int,
    *,
    membership: str | None = None,
    status: str | None = None,
    resource_type: str | None = None,
    parent_uid: uuid.UUID | None = None,
    search: str | None = None,
) -> QuerySet[AuditSessionItem]:
    """List items in an audit session in deterministic hierarchy order."""
    if not AuditSession.objects.filter(pk=session_id).exists():
        raise AuditSessionNotFoundError(f"Audit session {session_id} not found.")

    qs = (
        AuditSessionItem.objects.filter(session_id=session_id)
        .select_related("scanned_by", "latest_audit", "latest_audit__auditor", "resource_content_type")
        .annotate(_type_order=_TYPE_SORT_ORDER)
    )
    if membership:
        qs = qs.filter(membership=membership.strip().lower())
    if status:
        qs = qs.filter(status=status.strip().lower())
    if resource_type:
        qs = qs.filter(resource_type=resource_type.strip().lower())
    if parent_uid is not None:
        qs = qs.filter(expected_parent_uid=parent_uid)
    if search:
        qs = qs.filter(
            Q(expected_sku__icontains=search)
            | Q(expected_name__icontains=search)
            | Q(expected_serial_number__icontains=search)
            | Q(expected_location_path__icontains=search)
            | Q(remarks__icontains=search)
        )
    return qs.order_by("_type_order", "expected_sku", "id")


__all__ = (
    "get_audit_session",
    "get_session_summary",
    "list_audit_session_items",
    "list_audit_sessions",
)
