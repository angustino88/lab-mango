"""Unified scope expansion engine for Audit Sessions (container subtrees, facet filters, custom picks, preview)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from django.contrib.contenttypes.models import ContentType
from django.db.models import FilteredRelation, Q

from core.labs.features.resource_audit.exceptions import (
    AuditScopeTooLargeError,
    AuditSessionNotFoundError,
    InvalidAuditScopeError,
    ResourceNotFoundError,
)
from core.labs.models.auditing.audit_session import (
    AuditResourceType,
    AuditScopeKind,
    AuditSession,
    AuditSessionItem,
    AuditSessionItemStatus,
    AuditSessionStatus,
)
from core.labs.models.resource.base.status import ResourceLifecycleStatus
from core.labs.models.resource.bench.bench import Bench
from core.labs.models.resource.equipment.assignment import EquipmentAssignment
from core.labs.models.resource.equipment.equipment import Equipment, EquipmentLifecycleState
from core.labs.models.resource.license.assignment import LicenseAssignment
from core.labs.models.resource.license.license import License
from core.labs.models.resource.location.room import Building, Room
from core.labs.models.resource.location.station import Station

MAX_AUDIT_SESSION_ITEMS = 5000
MAX_CUSTOM_RESOURCE_UIDS = 500
PREVIEW_SAMPLE_LIMIT = 12

TYPE_ORDER: tuple[str, ...] = (
    AuditResourceType.ROOM.value,
    AuditResourceType.STATION.value,
    AuditResourceType.BENCH.value,
    AuditResourceType.EQUIPMENT.value,
    AuditResourceType.LICENSE.value,
)


@dataclass(frozen=True, slots=True)
class AuditScopeSpec:
    scope_kind: str
    root_building_id: int | None = None
    root_room_id: int | None = None
    root_station_id: int | None = None
    root_bench_id: int | None = None
    include_descendants: bool = True
    include_licenses: bool = True
    resource_types: tuple[str, ...] = ()
    department_id: int | None = None
    group_id: int | None = None
    owner_id: int | None = None
    equipment_category_id: int | None = None
    equipment_kind_id: int | None = None
    bench_group_id: int | None = None
    license_category_id: int | None = None
    include_inactive: bool = False
    resource_uids: tuple[uuid.UUID, ...] = ()
    source_session_id: int | None = None


@dataclass(frozen=True, slots=True)
class ExpandedScopeItem:
    resource_type: str
    content_type_id: int
    object_id: int
    uid: uuid.UUID
    sku: str
    name: str
    serial_number: str
    parent_uid: uuid.UUID | None
    location_path: str
    category: str
    department: str
    group: str


@dataclass(frozen=True, slots=True)
class AuditScopePreview:
    total_count: int
    by_type: dict[str, int]
    is_over_limit: bool
    limit: int
    sample_items: list[ExpandedScopeItem]
    overlapping_sessions: list[AuditSession]


def _join_path(*parts: str | None) -> str:
    seen: list[str] = []
    for raw in parts:
        cleaned = (raw or "").strip()
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    return " · ".join(seen)


def _content_type_ids() -> dict[str, int]:
    cts = ContentType.objects.get_for_models(Room, Station, Bench, Equipment, License, for_concrete_models=False)
    return {
        AuditResourceType.ROOM.value: cts[Room].pk,
        AuditResourceType.STATION.value: cts[Station].pk,
        AuditResourceType.BENCH.value: cts[Bench].pk,
        AuditResourceType.EQUIPMENT.value: cts[Equipment].pk,
        AuditResourceType.LICENSE.value: cts[License].pk,
    }


def _effective_resource_types(spec: AuditScopeSpec) -> set[str]:
    if spec.resource_types:
        allowed = set(spec.resource_types)
    else:
        allowed = set(TYPE_ORDER)
        # If the user picked type-specific taxonomy filters in FILTER mode without specifying resource_types,
        # automatically narrow to the types those taxonomy filters describe.
        if spec.scope_kind == AuditScopeKind.FILTER:
            narrowed: set[str] = set()
            if spec.equipment_category_id or spec.equipment_kind_id:
                narrowed.add(AuditResourceType.EQUIPMENT.value)
            if spec.bench_group_id:
                narrowed.add(AuditResourceType.BENCH.value)
            if spec.license_category_id:
                narrowed.add(AuditResourceType.LICENSE.value)
            if narrowed:
                allowed = narrowed

    if spec.scope_kind == AuditScopeKind.CONTAINER and not spec.include_licenses:
        allowed.discard(AuditResourceType.LICENSE.value)
    return allowed


def _common_filters(spec: AuditScopeSpec) -> Q:
    q = Q(deleted_at__isnull=True)
    if spec.department_id is not None:
        q &= Q(department_id=spec.department_id)
    if spec.group_id is not None:
        q &= Q(group_id=spec.group_id)
    if spec.owner_id is not None:
        q &= Q(owner_id=spec.owner_id)
    return q


def _project_rooms(
    qs,
    *,
    ct_id: int,
    parent_override: dict[uuid.UUID, uuid.UUID | None] | None = None,
) -> list[ExpandedScopeItem]:
    rows = qs.values(
        "id",
        "uid",
        "sku",
        "name",
        "floor",
        "building__name",
        "department__name",
        "group__name",
    ).order_by("sku", "id")
    items: list[ExpandedScopeItem] = []
    for row in rows:
        loc = _join_path(row["building__name"], f"Floor {row['floor']}" if (row["floor"] or "").strip() else None)
        items.append(
            ExpandedScopeItem(
                resource_type=AuditResourceType.ROOM.value,
                content_type_id=ct_id,
                object_id=row["id"],
                uid=row["uid"],
                sku=row["sku"] or "",
                name=row["name"] or "",
                serial_number="",
                parent_uid=parent_override.get(row["uid"]) if parent_override else None,
                location_path=loc,
                category="Room",
                department=row["department__name"] or "",
                group=row["group__name"] or "",
            )
        )
    return items


def _project_stations(
    qs,
    *,
    ct_id: int,
    visible_parent_uids: set[uuid.UUID] | None = None,
) -> list[ExpandedScopeItem]:
    rows = qs.values(
        "id",
        "uid",
        "sku",
        "name",
        "type__name",
        "room__uid",
        "room__name",
        "room__building__name",
        "department__name",
        "group__name",
    ).order_by("sku", "id")
    items: list[ExpandedScopeItem] = []
    for row in rows:
        raw_parent = row["room__uid"]
        parent_uid = raw_parent if (visible_parent_uids is None or raw_parent in visible_parent_uids) else None
        items.append(
            ExpandedScopeItem(
                resource_type=AuditResourceType.STATION.value,
                content_type_id=ct_id,
                object_id=row["id"],
                uid=row["uid"],
                sku=row["sku"] or "",
                name=row["name"] or "",
                serial_number="",
                parent_uid=parent_uid,
                location_path=_join_path(row["room__building__name"], row["room__name"]),
                category=row["type__name"] or "",
                department=row["department__name"] or "",
                group=row["group__name"] or "",
            )
        )
    return items


def _project_benches(
    qs,
    *,
    ct_id: int,
    visible_parent_uids: set[uuid.UUID] | None = None,
) -> list[ExpandedScopeItem]:
    rows = qs.values(
        "id",
        "uid",
        "sku",
        "name",
        "bench_group__name",
        "type__name",
        "setup_location__uid",
        "setup_location__name",
        "setup_location__room__name",
        "department__name",
        "group__name",
    ).order_by("sku", "id")
    items: list[ExpandedScopeItem] = []
    for row in rows:
        raw_parent = row["setup_location__uid"]
        parent_uid = raw_parent if (visible_parent_uids is None or raw_parent in visible_parent_uids) else None
        items.append(
            ExpandedScopeItem(
                resource_type=AuditResourceType.BENCH.value,
                content_type_id=ct_id,
                object_id=row["id"],
                uid=row["uid"],
                sku=row["sku"] or "",
                name=row["name"] or "",
                serial_number="",
                parent_uid=parent_uid,
                location_path=_join_path(row["setup_location__room__name"], row["setup_location__name"]),
                category=row["bench_group__name"] or row["type__name"] or "",
                department=row["department__name"] or "",
                group=row["group__name"] or "",
            )
        )
    return items


def _project_equipment(
    qs,
    *,
    ct_id: int,
    visible_parent_uids: set[uuid.UUID] | None = None,
) -> list[ExpandedScopeItem]:
    rows = (
        qs.annotate(
            active_placement=FilteredRelation(
                "bench_assignments",
                condition=Q(bench_assignments__unassigned_at__isnull=True),
            )
        )
        .values(
            "id",
            "uid",
            "sku",
            "name",
            "serial_number",
            "kind__category__name",
            "kind__name",
            "department__name",
            "group__name",
            "active_placement__bench__uid",
            "active_placement__bench__name",
            "active_placement__bench__setup_location__name",
            "active_placement__bench__setup_location__room__name",
            "active_placement__station__uid",
            "active_placement__station__name",
            "active_placement__station__room__name",
            "active_placement__room__uid",
            "active_placement__room__name",
            "active_placement__location_note",
        )
        .order_by("sku", "id")
    )
    items: list[ExpandedScopeItem] = []
    for row in rows:
        bench_uid = row["active_placement__bench__uid"]
        station_uid = row["active_placement__station__uid"]
        room_uid = row["active_placement__room__uid"]
        raw_parent = bench_uid or station_uid or room_uid
        parent_uid = raw_parent if (visible_parent_uids is None or raw_parent in visible_parent_uids) else None

        if bench_uid:
            loc = _join_path(
                row["active_placement__bench__setup_location__room__name"],
                row["active_placement__bench__setup_location__name"],
                row["active_placement__bench__name"],
                row["active_placement__location_note"],
            )
        elif station_uid:
            loc = _join_path(
                row["active_placement__station__room__name"],
                row["active_placement__station__name"],
                row["active_placement__location_note"],
            )
        elif room_uid:
            loc = _join_path(row["active_placement__room__name"], row["active_placement__location_note"])
        else:
            loc = (row["active_placement__location_note"] or "").strip()

        items.append(
            ExpandedScopeItem(
                resource_type=AuditResourceType.EQUIPMENT.value,
                content_type_id=ct_id,
                object_id=row["id"],
                uid=row["uid"],
                sku=row["sku"] or "",
                name=row["name"] or "",
                serial_number=row["serial_number"] or "",
                parent_uid=parent_uid,
                location_path=loc,
                category=_join_path(row["kind__category__name"], row["kind__name"]),
                department=row["department__name"] or "",
                group=row["group__name"] or "",
            )
        )
    return items


def _project_licenses(
    qs,
    *,
    ct_id: int,
    parent_by_license_id: dict[int, uuid.UUID | None] | None = None,
) -> list[ExpandedScopeItem]:
    rows = qs.values(
        "id",
        "uid",
        "sku",
        "name",
        "serial_number",
        "category__name",
        "type__name",
        "department__name",
        "group__name",
    ).order_by("sku", "id")
    items: list[ExpandedScopeItem] = []
    for row in rows:
        parent_uid = parent_by_license_id.get(row["id"]) if parent_by_license_id else None
        items.append(
            ExpandedScopeItem(
                resource_type=AuditResourceType.LICENSE.value,
                content_type_id=ct_id,
                object_id=row["id"],
                uid=row["uid"],
                sku=row["sku"] or "",
                name=row["name"] or "",
                serial_number=row["serial_number"] or "",
                parent_uid=parent_uid,
                location_path="",
                category=_join_path(row["category__name"], row["type__name"]),
                department=row["department__name"] or "",
                group=row["group__name"] or "",
            )
        )
    return items


def _expand_container_ids(
    *,
    building_ids: set[int],
    room_ids: set[int],
    station_ids: set[int],
    bench_ids: set[int],
    include_descendants: bool,
    include_licenses: bool,
    include_inactive: bool,
) -> tuple[set[int], set[int], set[int], set[int], dict[int, uuid.UUID | None]]:
    """Expand container roots downward into descendant room, station, bench, equipment, and license IDs."""
    r_ids = set(room_ids)
    s_ids = set(station_ids)
    b_ids = set(bench_ids)
    eq_ids: set[int] = set()
    license_parents: dict[int, uuid.UUID | None] = {}

    lifecycle_q = Q() if include_inactive else Q(lifecycle_status=ResourceLifecycleStatus.IN_SERVICE)
    eq_lifecycle_q = Q() if include_inactive else Q(equipment__lifecycle_state=EquipmentLifecycleState.IN_SERVICE)

    if building_ids:
        r_ids.update(
            Room.objects.filter(building_id__in=building_ids, deleted_at__isnull=True)
            .filter(lifecycle_q)
            .values_list("id", flat=True)
        )

    if include_descendants:
        if r_ids:
            s_ids.update(
                Station.objects.filter(room_id__in=r_ids, deleted_at__isnull=True)
                .filter(lifecycle_q)
                .values_list("id", flat=True)
            )
        if s_ids:
            b_ids.update(
                Bench.objects.filter(setup_location_id__in=s_ids, deleted_at__isnull=True)
                .filter(lifecycle_q)
                .values_list("id", flat=True)
            )

        placement_q = Q()
        if b_ids:
            placement_q |= Q(bench_id__in=b_ids)
        if s_ids:
            placement_q |= Q(station_id__in=s_ids)
        if r_ids:
            placement_q |= Q(room_id__in=r_ids)

        if placement_q:
            eq_ids.update(
                EquipmentAssignment.all_placements.filter(
                    placement_q,
                    unassigned_at__isnull=True,
                    equipment__deleted_at__isnull=True,
                )
                .filter(eq_lifecycle_q)
                .values_list("equipment_id", flat=True)
            )

        if include_licenses and eq_ids:
            for lic_id, eq_uid in (
                LicenseAssignment.objects.filter(
                    equipment_id__in=eq_ids,
                    unassigned_at__isnull=True,
                    license__deleted_at__isnull=True,
                )
                .order_by("id")
                .values_list("license_id", "equipment__uid")
            ):
                license_parents.setdefault(lic_id, eq_uid)

    return r_ids, s_ids, b_ids, eq_ids, license_parents


def validate_scope_spec(spec: AuditScopeSpec) -> None:
    """Validate structural coherence of an AuditScopeSpec before expanding."""
    if spec.scope_kind not in AuditScopeKind.values:
        raise InvalidAuditScopeError(f"Unsupported scope_kind '{spec.scope_kind}'.")

    for rt in spec.resource_types:
        if rt not in AuditResourceType.values:
            raise InvalidAuditScopeError(f"Unsupported resource_type '{rt}'.")

    roots = [
        spec.root_building_id is not None,
        spec.root_room_id is not None,
        spec.root_station_id is not None,
        spec.root_bench_id is not None,
    ]
    if sum(roots) > 1:
        raise InvalidAuditScopeError("Select at most one container root (building, room, station, or bench).")

    if spec.scope_kind == AuditScopeKind.CONTAINER and sum(roots) != 1:
        raise InvalidAuditScopeError("Container audits require exactly one root building, room, station, or bench.")

    if spec.scope_kind == AuditScopeKind.CUSTOM:
        if not spec.resource_uids and spec.source_session_id is None:
            raise InvalidAuditScopeError("Custom audits require resource_uids or source_session_id.")
        if len(spec.resource_uids) > MAX_CUSTOM_RESOURCE_UIDS:
            raise InvalidAuditScopeError(f"Select at most {MAX_CUSTOM_RESOURCE_UIDS} explicit resources.")

    if spec.scope_kind == AuditScopeKind.FILTER:
        has_any_filter = any(
            (
                spec.resource_types,
                spec.department_id is not None,
                spec.group_id is not None,
                spec.owner_id is not None,
                spec.equipment_category_id is not None,
                spec.equipment_kind_id is not None,
                spec.bench_group_id is not None,
                spec.license_category_id is not None,
            )
        )
        if not has_any_filter:
            raise InvalidAuditScopeError("Filter audits require at least one filter criterion.")


def _assert_root_exists(spec: AuditScopeSpec) -> None:
    if spec.root_building_id is not None:
        if not Building.objects.filter(pk=spec.root_building_id).exists():
            raise ResourceNotFoundError(f"Building {spec.root_building_id} not found.")
    elif spec.root_room_id is not None:
        if not Room.objects.filter(pk=spec.root_room_id, deleted_at__isnull=True).exists():
            raise ResourceNotFoundError(f"Room {spec.root_room_id} not found.")
    elif spec.root_station_id is not None:
        if not Station.objects.filter(pk=spec.root_station_id, deleted_at__isnull=True).exists():
            raise ResourceNotFoundError(f"Station {spec.root_station_id} not found.")
    elif spec.root_bench_id is not None:
        if not Bench.objects.filter(pk=spec.root_bench_id, deleted_at__isnull=True).exists():
            raise ResourceNotFoundError(f"Bench {spec.root_bench_id} not found.")


def expand_audit_scope(
    spec: AuditScopeSpec,
    *,
    enforce_limit: bool = True,
) -> list[ExpandedScopeItem]:
    """Expand an AuditScopeSpec into a deduplicated, tree-ordered list of ExpandedScopeItem rows."""
    validate_scope_spec(spec)
    ct_ids = _content_type_ids()
    allowed_types = _effective_resource_types(spec)
    common_q = _common_filters(spec)
    lifecycle_q = Q() if spec.include_inactive else Q(lifecycle_status=ResourceLifecycleStatus.IN_SERVICE)
    eq_lifecycle_q = Q() if spec.include_inactive else Q(lifecycle_state=EquipmentLifecycleState.IN_SERVICE)

    items_by_uid: dict[uuid.UUID, ExpandedScopeItem] = {}

    if spec.scope_kind == AuditScopeKind.CONTAINER:
        _assert_root_exists(spec)
        r_ids, s_ids, b_ids, eq_ids, lic_parents = _expand_container_ids(
            building_ids={spec.root_building_id} if spec.root_building_id is not None else set(),
            room_ids={spec.root_room_id} if spec.root_room_id is not None else set(),
            station_ids={spec.root_station_id} if spec.root_station_id is not None else set(),
            bench_ids={spec.root_bench_id} if spec.root_bench_id is not None else set(),
            include_descendants=spec.include_descendants,
            include_licenses=spec.include_licenses,
            include_inactive=spec.include_inactive,
        )

        # Project in top-down order so visible_parent_uids contains every ancestor included in the session.
        visible_uids: set[uuid.UUID] = set()
        if AuditResourceType.ROOM.value in allowed_types and r_ids:
            room_qs = Room.objects.filter(pk__in=r_ids).filter(common_q)
            for item in _project_rooms(room_qs, ct_id=ct_ids[AuditResourceType.ROOM.value]):
                items_by_uid[item.uid] = item
                visible_uids.add(item.uid)

        if AuditResourceType.STATION.value in allowed_types and s_ids:
            st_qs = Station.objects.filter(pk__in=s_ids).filter(common_q)
            for item in _project_stations(
                st_qs,
                ct_id=ct_ids[AuditResourceType.STATION.value],
                visible_parent_uids=visible_uids,
            ):
                items_by_uid[item.uid] = item
                visible_uids.add(item.uid)

        if AuditResourceType.BENCH.value in allowed_types and b_ids:
            b_qs = Bench.objects.filter(pk__in=b_ids).filter(common_q)
            if spec.bench_group_id is not None:
                b_qs = b_qs.filter(bench_group_id=spec.bench_group_id)
            for item in _project_benches(
                b_qs,
                ct_id=ct_ids[AuditResourceType.BENCH.value],
                visible_parent_uids=visible_uids,
            ):
                items_by_uid[item.uid] = item
                visible_uids.add(item.uid)

        if AuditResourceType.EQUIPMENT.value in allowed_types and eq_ids:
            eq_qs = Equipment.objects.filter(pk__in=eq_ids).filter(common_q)
            if spec.equipment_category_id is not None:
                eq_qs = eq_qs.filter(kind__category_id=spec.equipment_category_id)
            if spec.equipment_kind_id is not None:
                eq_qs = eq_qs.filter(kind_id=spec.equipment_kind_id)
            for item in _project_equipment(
                eq_qs,
                ct_id=ct_ids[AuditResourceType.EQUIPMENT.value],
                visible_parent_uids=visible_uids,
            ):
                items_by_uid[item.uid] = item
                visible_uids.add(item.uid)

        if AuditResourceType.LICENSE.value in allowed_types and lic_parents:
            lic_qs = License.objects.filter(pk__in=lic_parents.keys()).filter(common_q)
            if spec.license_category_id is not None:
                lic_qs = lic_qs.filter(category_id=spec.license_category_id)
            filtered_parents = {lid: (puid if puid in visible_uids else None) for lid, puid in lic_parents.items()}
            for item in _project_licenses(
                lic_qs,
                ct_id=ct_ids[AuditResourceType.LICENSE.value],
                parent_by_license_id=filtered_parents,
            ):
                items_by_uid[item.uid] = item
                visible_uids.add(item.uid)

    elif spec.scope_kind == AuditScopeKind.CUSTOM:
        target_uids = list(dict.fromkeys(spec.resource_uids))
        if spec.source_session_id is not None:
            if not AuditSession.objects.filter(pk=spec.source_session_id).exists():
                raise AuditSessionNotFoundError(f"Source audit session {spec.source_session_id} not found.")
            followup_uids = list(
                AuditSessionItem.objects.filter(
                    session_id=spec.source_session_id,
                    status__in=(AuditSessionItemStatus.MISSING, AuditSessionItemStatus.FAIL),
                )
                .order_by("id")
                .values_list("resource_uid", flat=True)
            )
            for uid in followup_uids:
                if uid not in target_uids:
                    target_uids.append(uid)

        if not target_uids:
            return []

        r_ids = set(Room.objects.filter(uid__in=target_uids, deleted_at__isnull=True).values_list("id", flat=True))
        s_ids = set(Station.objects.filter(uid__in=target_uids, deleted_at__isnull=True).values_list("id", flat=True))
        b_ids = set(Bench.objects.filter(uid__in=target_uids, deleted_at__isnull=True).values_list("id", flat=True))
        eq_ids = set(
            Equipment.objects.filter(uid__in=target_uids, deleted_at__isnull=True).values_list("id", flat=True)
        )
        lic_ids = set(
            License.objects.filter(uid__in=target_uids, deleted_at__isnull=True).values_list("id", flat=True)
        )

        # If caller explicitly passed resource_uids (not just follow-up where an item might later be deleted),
        # ensure every explicitly requested UID exists.
        if spec.resource_uids:
            found_count = len(r_ids) + len(s_ids) + len(b_ids) + len(eq_ids) + len(lic_ids)
            if found_count < len(set(spec.resource_uids)):
                raise ResourceNotFoundError("One or more selected resource UIDs could not be found.")

        custom_lic_parents: dict[int, uuid.UUID | None] = {lid: None for lid in lic_ids}

        if spec.include_descendants and (r_ids or s_ids or b_ids):
            exp_r, exp_s, exp_b, exp_eq, exp_lic_parents = _expand_container_ids(
                building_ids=set(),
                room_ids=r_ids,
                station_ids=s_ids,
                bench_ids=b_ids,
                include_descendants=True,
                include_licenses=spec.include_licenses,
                include_inactive=spec.include_inactive,
            )
            r_ids |= exp_r
            s_ids |= exp_s
            b_ids |= exp_b
            eq_ids |= exp_eq
            for lid, puid in exp_lic_parents.items():
                custom_lic_parents.setdefault(lid, puid)

        if spec.include_licenses and eq_ids and spec.include_descendants:
            for lid, eq_uid in (
                LicenseAssignment.objects.filter(
                    equipment_id__in=eq_ids,
                    unassigned_at__isnull=True,
                    license__deleted_at__isnull=True,
                )
                .order_by("id")
                .values_list("license_id", "equipment__uid")
            ):
                custom_lic_parents.setdefault(lid, eq_uid)

        visible_uids = set()
        if r_ids:
            for item in _project_rooms(Room.objects.filter(pk__in=r_ids), ct_id=ct_ids[AuditResourceType.ROOM.value]):
                items_by_uid[item.uid] = item
                visible_uids.add(item.uid)
        if s_ids:
            for item in _project_stations(
                Station.objects.filter(pk__in=s_ids),
                ct_id=ct_ids[AuditResourceType.STATION.value],
                visible_parent_uids=visible_uids,
            ):
                items_by_uid[item.uid] = item
                visible_uids.add(item.uid)
        if b_ids:
            for item in _project_benches(
                Bench.objects.filter(pk__in=b_ids),
                ct_id=ct_ids[AuditResourceType.BENCH.value],
                visible_parent_uids=visible_uids,
            ):
                items_by_uid[item.uid] = item
                visible_uids.add(item.uid)
        if eq_ids:
            for item in _project_equipment(
                Equipment.objects.filter(pk__in=eq_ids),
                ct_id=ct_ids[AuditResourceType.EQUIPMENT.value],
                visible_parent_uids=visible_uids,
            ):
                items_by_uid[item.uid] = item
                visible_uids.add(item.uid)
        if custom_lic_parents:
            filtered_parents = {
                lid: (puid if puid in visible_uids else None) for lid, puid in custom_lic_parents.items()
            }
            for item in _project_licenses(
                License.objects.filter(pk__in=custom_lic_parents.keys()),
                ct_id=ct_ids[AuditResourceType.LICENSE.value],
                parent_by_license_id=filtered_parents,
            ):
                items_by_uid[item.uid] = item
                visible_uids.add(item.uid)

    else:
        # FILTER or ALL
        visible_uids = set()
        if AuditResourceType.ROOM.value in allowed_types:
            room_qs = Room.objects.filter(common_q).filter(lifecycle_q)
            for item in _project_rooms(room_qs, ct_id=ct_ids[AuditResourceType.ROOM.value]):
                items_by_uid[item.uid] = item
                visible_uids.add(item.uid)

        if AuditResourceType.STATION.value in allowed_types:
            st_qs = Station.objects.filter(common_q).filter(lifecycle_q)
            for item in _project_stations(
                st_qs,
                ct_id=ct_ids[AuditResourceType.STATION.value],
                visible_parent_uids=visible_uids,
            ):
                items_by_uid[item.uid] = item
                visible_uids.add(item.uid)

        if AuditResourceType.BENCH.value in allowed_types:
            b_qs = Bench.objects.filter(common_q).filter(lifecycle_q)
            if spec.bench_group_id is not None:
                b_qs = b_qs.filter(bench_group_id=spec.bench_group_id)
            for item in _project_benches(
                b_qs,
                ct_id=ct_ids[AuditResourceType.BENCH.value],
                visible_parent_uids=visible_uids,
            ):
                items_by_uid[item.uid] = item
                visible_uids.add(item.uid)

        if AuditResourceType.EQUIPMENT.value in allowed_types:
            eq_qs = Equipment.objects.filter(common_q).filter(eq_lifecycle_q)
            if spec.equipment_category_id is not None:
                eq_qs = eq_qs.filter(kind__category_id=spec.equipment_category_id)
            if spec.equipment_kind_id is not None:
                eq_qs = eq_qs.filter(kind_id=spec.equipment_kind_id)
            for item in _project_equipment(
                eq_qs,
                ct_id=ct_ids[AuditResourceType.EQUIPMENT.value],
                visible_parent_uids=visible_uids,
            ):
                items_by_uid[item.uid] = item
                visible_uids.add(item.uid)

        if AuditResourceType.LICENSE.value in allowed_types:
            lic_qs = License.objects.filter(common_q)
            if spec.license_category_id is not None:
                lic_qs = lic_qs.filter(category_id=spec.license_category_id)
            for item in _project_licenses(lic_qs, ct_id=ct_ids[AuditResourceType.LICENSE.value]):
                items_by_uid[item.uid] = item
                visible_uids.add(item.uid)

    items = list(items_by_uid.values())
    if enforce_limit and len(items) > MAX_AUDIT_SESSION_ITEMS:
        raise AuditScopeTooLargeError(
            f"Scope resolved {len(items)} items (maximum {MAX_AUDIT_SESSION_ITEMS}). Narrow by room, category, or group."
        )
    return items


def find_overlapping_open_sessions(spec: AuditScopeSpec) -> list[AuditSession]:
    """Return up to 5 in-progress sessions matching the same container root or identical facet scope."""
    qs = AuditSession.objects.filter(status=AuditSessionStatus.IN_PROGRESS).select_related(
        "started_by",
        "root_building",
        "root_room",
        "root_station",
        "root_bench",
        "department",
        "group",
        "equipment_category",
        "equipment_kind",
    )
    if spec.scope_kind == AuditScopeKind.CONTAINER:
        if spec.root_building_id is not None:
            qs = qs.filter(root_building_id=spec.root_building_id)
        elif spec.root_room_id is not None:
            qs = qs.filter(root_room_id=spec.root_room_id)
        elif spec.root_station_id is not None:
            qs = qs.filter(root_station_id=spec.root_station_id)
        elif spec.root_bench_id is not None:
            qs = qs.filter(root_bench_id=spec.root_bench_id)
        return list(qs[:5])

    if spec.scope_kind == AuditScopeKind.FILTER:
        filter_q = Q(scope_kind=AuditScopeKind.FILTER)
        for field_name, val in (
            ("department_id", spec.department_id),
            ("group_id", spec.group_id),
            ("owner_id", spec.owner_id),
            ("equipment_category_id", spec.equipment_category_id),
            ("equipment_kind_id", spec.equipment_kind_id),
            ("bench_group_id", spec.bench_group_id),
            ("license_category_id", spec.license_category_id),
        ):
            filter_q &= Q(**{field_name: val}) if val is not None else Q(**{f"{field_name}__isnull": True})
        return list(qs.filter(filter_q)[:5])

    if spec.scope_kind == AuditScopeKind.ALL:
        return list(qs.filter(scope_kind=AuditScopeKind.ALL)[:5])

    return []


def preview_audit_scope(spec: AuditScopeSpec) -> AuditScopePreview:
    """Dry-run scope expansion: returns counts by resource type, sample items, and overlapping open sessions."""
    items = expand_audit_scope(spec, enforce_limit=False)
    by_type = {rt: 0 for rt in TYPE_ORDER}
    for item in items:
        by_type[item.resource_type] = by_type.get(item.resource_type, 0) + 1
    overlapping = find_overlapping_open_sessions(spec)
    return AuditScopePreview(
        total_count=len(items),
        by_type=by_type,
        is_over_limit=len(items) > MAX_AUDIT_SESSION_ITEMS,
        limit=MAX_AUDIT_SESSION_ITEMS,
        sample_items=items[:PREVIEW_SAMPLE_LIMIT],
        overlapping_sessions=overlapping,
    )


def build_snapshot_for_resource(resource: Any) -> ExpandedScopeItem:
    """Build an ExpandedScopeItem snapshot for any single saved lab resource (used for unexpected session scans)."""
    ct_ids = _content_type_ids()
    if isinstance(resource, Room):
        return _project_rooms(Room.objects.filter(pk=resource.pk), ct_id=ct_ids[AuditResourceType.ROOM.value])[0]
    if isinstance(resource, Station):
        return _project_stations(
            Station.objects.filter(pk=resource.pk), ct_id=ct_ids[AuditResourceType.STATION.value]
        )[0]
    if isinstance(resource, Bench):
        return _project_benches(Bench.objects.filter(pk=resource.pk), ct_id=ct_ids[AuditResourceType.BENCH.value])[0]
    if isinstance(resource, Equipment):
        return _project_equipment(
            Equipment.objects.filter(pk=resource.pk), ct_id=ct_ids[AuditResourceType.EQUIPMENT.value]
        )[0]
    if isinstance(resource, License):
        return _project_licenses(
            License.objects.filter(pk=resource.pk), ct_id=ct_ids[AuditResourceType.LICENSE.value]
        )[0]
    raise ResourceNotFoundError("Unsupported resource type for audit session snapshot.")


def build_default_session_title(spec: AuditScopeSpec) -> str:
    """Generate a concise human-readable default title when the caller omits ``title``."""
    if spec.scope_kind == AuditScopeKind.CONTAINER:
        if spec.root_bench_id is not None:
            name = Bench.objects.filter(pk=spec.root_bench_id).values_list("name", flat=True).first()
            return f"{name or 'Bench'} — Bench Setup"[:160]
        if spec.root_station_id is not None:
            name = Station.objects.filter(pk=spec.root_station_id).values_list("name", flat=True).first()
            return f"{name or 'Station'} — Station Audit"[:160]
        if spec.root_room_id is not None:
            name = Room.objects.filter(pk=spec.root_room_id).values_list("name", flat=True).first()
            return f"{name or 'Room'} — Room Audit"[:160]
        if spec.root_building_id is not None:
            name = Building.objects.filter(pk=spec.root_building_id).values_list("name", flat=True).first()
            return f"{name or 'Building'} — Building Audit"[:160]

    if spec.scope_kind == AuditScopeKind.CUSTOM:
        if spec.source_session_id is not None:
            src_title = AuditSession.objects.filter(pk=spec.source_session_id).values_list("title", flat=True).first()
            return f"Follow-up: {src_title or f'Session #{spec.source_session_id}'}"[:160]
        return f"Selected Resources ({len(set(spec.resource_uids))})"

    if spec.scope_kind == AuditScopeKind.ALL:
        return "Full Inventory Audit"

    parts: list[str] = []
    if spec.equipment_kind_id is not None:
        from core.labs.models.resource.equipment.reference_data import EquipmentKind

        val = EquipmentKind.objects.filter(pk=spec.equipment_kind_id).values_list("name", flat=True).first()
        if val:
            parts.append(val)
    elif spec.equipment_category_id is not None:
        from core.labs.models.resource.equipment.reference_data import EquipmentCategory

        val = EquipmentCategory.objects.filter(pk=spec.equipment_category_id).values_list("name", flat=True).first()
        if val:
            parts.append(val)
    if spec.bench_group_id is not None:
        from core.labs.models.resource.bench.bench_group import BenchGroup

        val = BenchGroup.objects.filter(pk=spec.bench_group_id).values_list("name", flat=True).first()
        if val:
            parts.append(val)
    if spec.license_category_id is not None:
        from core.labs.models.resource.license.license import LicenseCategory

        val = LicenseCategory.objects.filter(pk=spec.license_category_id).values_list("name", flat=True).first()
        if val:
            parts.append(val)
    if spec.group_id is not None:
        from core.labs.models.resource.base.resource import Group

        val = Group.objects.filter(pk=spec.group_id).values_list("name", flat=True).first()
        if val:
            parts.append(val)
    elif spec.department_id is not None:
        from core.labs.models.resource.base.resource import Department

        val = Department.objects.filter(pk=spec.department_id).values_list("name", flat=True).first()
        if val:
            parts.append(val)
    if not parts and spec.resource_types:
        parts.extend(rt.capitalize() for rt in spec.resource_types)
    return (" · ".join(parts) + " Audit" if parts else "Filtered Inventory Audit")[:160]


__all__ = (
    "MAX_AUDIT_SESSION_ITEMS",
    "MAX_CUSTOM_RESOURCE_UIDS",
    "PREVIEW_SAMPLE_LIMIT",
    "TYPE_ORDER",
    "AuditScopePreview",
    "AuditScopeSpec",
    "ExpandedScopeItem",
    "build_default_session_title",
    "build_snapshot_for_resource",
    "expand_audit_scope",
    "find_overlapping_open_sessions",
    "preview_audit_scope",
    "validate_scope_spec",
)
