"""Audit catalog v2: compact, cursor-paged list of auditable resources with hierarchy, taxonomy, and last audit."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.core import signing
from django.db.models import (
    CharField,
    DateTimeField,
    Exists,
    F,
    FilteredRelation,
    Model,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    UUIDField,
    Value,
)
from django.db.models.functions import Coalesce
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from core.labs.features.resource_audit.exceptions import InvalidCatalogCursorError
from core.labs.models.auditing.resource_audit import ResourceAudit
from core.labs.models.resource.base.downtime import condition_expression, outer_windows
from core.labs.models.resource.bench.bench import Bench
from core.labs.models.resource.equipment.assignment import EquipmentAssignment
from core.labs.models.resource.equipment.equipment import Equipment
from core.labs.models.resource.license.assignment import LicenseAssignment
from core.labs.models.resource.license.license import License, LicenseStatusRecord
from core.labs.models.resource.location.room import Room
from core.labs.models.resource.location.station import Station

CATALOG_PAGE_SIZE_DEFAULT = 500
CATALOG_PAGE_SIZE_MAX = 1000
_CURSOR_SALT = "labs.resource_audit.catalog.v2"

# Fixed order: the cursor stores the index of the type it stopped in.
CATALOG_RESOURCE_TYPES: tuple[str, ...] = ("equipment", "bench", "station", "room", "license")


@dataclass(frozen=True, slots=True)
class AuditCatalogPage:
    items: list[dict[str, Any]]
    page_size: int
    next_cursor: str | None
    server_time: datetime


_STATUS_RECORDS: dict[str, tuple[type[Model], str]] = {
    "license": (LicenseStatusRecord, "license"),
}

_DOWNTIME_MODELS: dict[str, type[Model]] = {
    "equipment": Equipment,
    "bench": Bench,
    "station": Station,
    "room": Room,
}


def _latest_status(resource_type: str) -> Coalesce:
    model, owner = _STATUS_RECORDS[resource_type]
    records = model._default_manager.filter(**{owner: OuterRef("pk")})
    newest = records.order_by("-created", "-id").values("status")[:1]
    return Coalesce(Subquery(newest), Value(""))


def _latest_audit_subqueries() -> dict[str, Subquery]:
    newest = ResourceAudit.objects.filter(resource_uid=OuterRef("uid")).order_by("-audited_at", "-id")
    return {
        "last_audit_at": Subquery(newest.values("audited_at")[:1], output_field=DateTimeField()),
        "last_audit_result": Subquery(newest.values("result")[:1], output_field=CharField()),
    }


def _license_primary_equipment_subquery() -> Subquery:
    active = LicenseAssignment.objects.filter(
        license=OuterRef("pk"),
        unassigned_at__isnull=True,
    ).order_by("-assigned_at", "-id")
    return Subquery(active.values("equipment__uid")[:1], output_field=UUIDField())


def _base_columns() -> tuple[str, ...]:
    # Explicit columns only: License.identifier (secret license key) is NEVER selected.
    return (
        "id",
        "uid",
        "sku",
        "name",
        "modified",
        "deleted_at",
        "department_id",
        "department__name",
        "group_id",
        "group__name",
        "owner_id",
        "owner__username",
        "owner__display_name",
        "owner__name",
        "owner__first_name",
        "owner__last_name",
    )


def _typed_querysets() -> dict[str, QuerySet]:
    blank = Value("")
    no_expiry = Value(None, output_field=DateTimeField())
    audit_ann = _latest_audit_subqueries()

    equipment_qs = (
        Equipment.all_objects.all()
        .annotate(
            active_placement=FilteredRelation(
                "bench_assignments",
                condition=Q(bench_assignments__unassigned_at__isnull=True),
            ),
            serial=F("serial_number"),
            label=F("log_label"),
            state=F("lifecycle_state"),
            item_condition=condition_expression(Equipment),
            expires=no_expiry,
            **audit_ann,
        )
        .values(
            *_base_columns(),
            "serial",
            "label",
            "state",
            "item_condition",
            "expires",
            "last_audit_at",
            "last_audit_result",
            "kind_id",
            "kind__name",
            "kind__category_id",
            "kind__category__name",
            "active_placement__bench_id",
            "active_placement__bench__uid",
            "active_placement__bench__name",
            "active_placement__bench__setup_location_id",
            "active_placement__bench__setup_location__uid",
            "active_placement__bench__setup_location__name",
            "active_placement__bench__setup_location__room_id",
            "active_placement__bench__setup_location__room__uid",
            "active_placement__bench__setup_location__room__name",
            "active_placement__bench__setup_location__room__building_id",
            "active_placement__bench__setup_location__room__building__name",
            "active_placement__station_id",
            "active_placement__station__uid",
            "active_placement__station__name",
            "active_placement__station__room_id",
            "active_placement__station__room__uid",
            "active_placement__station__room__name",
            "active_placement__station__room__building_id",
            "active_placement__station__room__building__name",
            "active_placement__room_id",
            "active_placement__room__uid",
            "active_placement__room__name",
            "active_placement__room__building_id",
            "active_placement__room__building__name",
            "active_placement__location_note",
        )
    )

    bench_qs = (
        Bench.all_objects.all()
        .annotate(
            serial=blank,
            state=F("lifecycle_status"),
            item_condition=condition_expression(Bench),
            expires=no_expiry,
            **audit_ann,
        )
        .values(
            *_base_columns(),
            "serial",
            "state",
            "item_condition",
            "expires",
            "last_audit_at",
            "last_audit_result",
            "bench_group_id",
            "bench_group__name",
            "type_id",
            "type__name",
            "setup_location_id",
            "setup_location__uid",
            "setup_location__name",
            "setup_location__room_id",
            "setup_location__room__uid",
            "setup_location__room__name",
            "setup_location__room__building_id",
            "setup_location__room__building__name",
        )
    )

    station_qs = (
        Station.all_objects.all()
        .annotate(
            serial=blank,
            state=F("lifecycle_status"),
            item_condition=condition_expression(Station),
            expires=no_expiry,
            **audit_ann,
        )
        .values(
            *_base_columns(),
            "serial",
            "state",
            "item_condition",
            "expires",
            "last_audit_at",
            "last_audit_result",
            "type_id",
            "type__name",
            "room_id",
            "room__uid",
            "room__name",
            "room__building_id",
            "room__building__name",
        )
    )

    room_qs = (
        Room.all_objects.all()
        .annotate(
            serial=blank,
            state=F("lifecycle_status"),
            item_condition=condition_expression(Room),
            expires=no_expiry,
            **audit_ann,
        )
        .values(
            *_base_columns(),
            "serial",
            "state",
            "item_condition",
            "expires",
            "last_audit_at",
            "last_audit_result",
            "building_id",
            "building__name",
            "floor",
        )
    )

    license_qs = (
        License.all_objects.all()
        .annotate(
            serial=F("serial_number"),
            state=_latest_status("license"),
            item_condition=blank,
            expires=F("expiry_date"),
            primary_equipment_uid=_license_primary_equipment_subquery(),
            **audit_ann,
        )
        .values(
            *_base_columns(),
            "serial",
            "state",
            "item_condition",
            "expires",
            "primary_equipment_uid",
            "last_audit_at",
            "last_audit_result",
            "category_id",
            "category__name",
            "type_id",
            "type__name",
        )
    )

    return {
        "equipment": equipment_qs,
        "bench": bench_qs,
        "station": station_qs,
        "room": room_qs,
        "license": license_qs,
    }


def _changed_since(resource_type: str, since: datetime) -> Q:
    """Detect row changes, deletions, placement/parent renames, status updates, and new audits since ``since``."""
    condition = (
        Q(modified__gte=since)
        | Q(deleted_at__gte=since)
        | Q(department__modified__gte=since)
        | Q(group__modified__gte=since)
        | Q(Exists(ResourceAudit.objects.filter(resource_uid=OuterRef("uid"), audited_at__gte=since)))
    )
    if resource_type == "equipment":
        condition |= Q(
            Exists(
                EquipmentAssignment.all_placements.filter(
                    equipment=OuterRef("pk"),
                ).filter(Q(modified__gte=since) | Q(assigned_at__gte=since) | Q(unassigned_at__gte=since))
            )
        )
        condition |= Q(kind__modified__gte=since) | Q(kind__category__modified__gte=since)
    elif resource_type == "bench":
        condition |= (
            Q(setup_location__modified__gte=since)
            | Q(setup_location__room__modified__gte=since)
            | Q(bench_group__modified__gte=since)
        )
    elif resource_type == "station":
        condition |= Q(room__modified__gte=since) | Q(room__building__modified__gte=since)
    elif resource_type == "room":
        condition |= Q(building__modified__gte=since)
    elif resource_type == "license":
        condition |= Q(
            Exists(
                LicenseAssignment.objects.filter(license=OuterRef("pk")).filter(
                    Q(modified__gte=since) | Q(assigned_at__gte=since) | Q(unassigned_at__gte=since)
                )
            )
        )
        condition |= Q(category__modified__gte=since)

    if resource_type in _STATUS_RECORDS:
        model, owner = _STATUS_RECORDS[resource_type]
        condition |= Q(Exists(model._default_manager.filter(**{owner: OuterRef("pk"), "created__gte": since})))
    if resource_type in _DOWNTIME_MODELS:
        now = timezone.now()
        windows = outer_windows(_DOWNTIME_MODELS[resource_type]).filter(
            Q(modified__gte=since)
            | Q(starts_at__gte=since, starts_at__lte=now)
            | Q(ends_at__gte=since, ends_at__lte=now)
        )
        condition |= Q(Exists(windows))
    return condition


def _rel(rel_id: int | None, name: str | None) -> dict[str, Any] | None:
    if rel_id is None:
        return None
    return {"id": rel_id, "name": (name or "").strip()}


def _uid_rel(rel_id: int | None, uid: Any, name: str | None) -> dict[str, Any] | None:
    if rel_id is None or uid is None:
        return None
    return {"id": rel_id, "uid": uid, "name": (name or "").strip()}


def _owner_rel(row: dict[str, Any]) -> dict[str, Any] | None:
    owner_id = row.get("owner_id")
    if owner_id is None:
        return None
    username = (row.get("owner__username") or "").strip()
    display = (row.get("owner__display_name") or "").strip() or (row.get("owner__name") or "").strip()
    if not display:
        full = f"{row.get('owner__first_name') or ''} {row.get('owner__last_name') or ''}".strip()
        display = full or username
    return {"id": owner_id, "username": username, "display_name": display}


def _join_path(*parts: str | None) -> str:
    seen: list[str] = []
    for raw in parts:
        cleaned = (raw or "").strip()
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    return " · ".join(seen)


def _extract_hierarchy(resource_type: str, row: dict[str, Any]) -> dict[str, Any]:
    building = None
    room = None
    station = None
    bench = None
    parent_uid = None
    location_path = ""

    if resource_type == "equipment":
        b_id = row.get("active_placement__bench_id")
        s_id = row.get("active_placement__station_id")
        r_id = row.get("active_placement__room_id")
        note = (row.get("active_placement__location_note") or "").strip()
        if b_id is not None:
            bench = _uid_rel(b_id, row.get("active_placement__bench__uid"), row.get("active_placement__bench__name"))
            station = _uid_rel(
                row.get("active_placement__bench__setup_location_id"),
                row.get("active_placement__bench__setup_location__uid"),
                row.get("active_placement__bench__setup_location__name"),
            )
            room = _uid_rel(
                row.get("active_placement__bench__setup_location__room_id"),
                row.get("active_placement__bench__setup_location__room__uid"),
                row.get("active_placement__bench__setup_location__room__name"),
            )
            building = _rel(
                row.get("active_placement__bench__setup_location__room__building_id"),
                row.get("active_placement__bench__setup_location__room__building__name"),
            )
            parent_uid = row.get("active_placement__bench__uid")
        elif s_id is not None:
            station = _uid_rel(
                s_id,
                row.get("active_placement__station__uid"),
                row.get("active_placement__station__name"),
            )
            room = _uid_rel(
                row.get("active_placement__station__room_id"),
                row.get("active_placement__station__room__uid"),
                row.get("active_placement__station__room__name"),
            )
            building = _rel(
                row.get("active_placement__station__room__building_id"),
                row.get("active_placement__station__room__building__name"),
            )
            parent_uid = row.get("active_placement__station__uid")
        elif r_id is not None:
            room = _uid_rel(r_id, row.get("active_placement__room__uid"), row.get("active_placement__room__name"))
            building = _rel(
                row.get("active_placement__room__building_id"),
                row.get("active_placement__room__building__name"),
            )
            parent_uid = row.get("active_placement__room__uid")

        location_path = _join_path(
            room["name"] if room else (building["name"] if building else None),
            station["name"] if station else None,
            bench["name"] if bench else None,
            note or None,
        )

    elif resource_type == "bench":
        station = _uid_rel(
            row.get("setup_location_id"),
            row.get("setup_location__uid"),
            row.get("setup_location__name"),
        )
        room = _uid_rel(
            row.get("setup_location__room_id"),
            row.get("setup_location__room__uid"),
            row.get("setup_location__room__name"),
        )
        building = _rel(
            row.get("setup_location__room__building_id"),
            row.get("setup_location__room__building__name"),
        )
        parent_uid = row.get("setup_location__uid")
        location_path = _join_path(
            room["name"] if room else None,
            station["name"] if station else None,
        )

    elif resource_type == "station":
        room = _uid_rel(row.get("room_id"), row.get("room__uid"), row.get("room__name"))
        building = _rel(row.get("room__building_id"), row.get("room__building__name"))
        parent_uid = row.get("room__uid")
        location_path = _join_path(
            building["name"] if building else None,
            room["name"] if room else None,
        )

    elif resource_type == "room":
        building = _rel(row.get("building_id"), row.get("building__name"))
        floor = (row.get("floor") or "").strip()
        location_path = _join_path(
            building["name"] if building else None,
            f"Floor {floor}" if floor else None,
        )

    elif resource_type == "license":
        parent_uid = row.get("primary_equipment_uid")

    return {
        "building": building,
        "room": room,
        "station": station,
        "bench": bench,
        "parent_uid": parent_uid,
        "location_path": location_path,
    }


def _extract_taxonomy(resource_type: str, row: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if resource_type == "equipment":
        return (
            _rel(row.get("kind__category_id"), row.get("kind__category__name")),
            _rel(row.get("kind_id"), row.get("kind__name")),
        )
    if resource_type == "bench":
        return (
            _rel(row.get("bench_group_id"), row.get("bench_group__name")),
            _rel(row.get("type_id"), row.get("type__name")),
        )
    if resource_type == "station":
        return (_rel(row.get("type_id"), row.get("type__name")), None)
    if resource_type == "license":
        return (
            _rel(row.get("category_id"), row.get("category__name")),
            _rel(row.get("type_id"), row.get("type__name")),
        )
    return (None, None)


def _project(resource_type: str, row: dict[str, Any]) -> dict[str, Any]:
    hierarchy = _extract_hierarchy(resource_type, row)
    category, kind = _extract_taxonomy(resource_type, row)
    last_audit = None
    if row.get("last_audit_at") is not None and row.get("last_audit_result"):
        last_audit = {
            "audited_at": row["last_audit_at"],
            "result": row["last_audit_result"],
        }
    return {
        "id": row["id"],
        "uid": row["uid"],
        "resource_type": resource_type,
        "sku": row["sku"] or "",
        "name": row["name"] or "",
        "serial_number": row["serial"] or "",
        "log_label": row.get("label") or "",
        "status": row["state"] or "",
        "condition": row["item_condition"] or "",
        "category": category,
        "kind": kind,
        "department": _rel(row.get("department_id"), row.get("department__name")),
        "group": _rel(row.get("group_id"), row.get("group__name")),
        "owner": _owner_rel(row),
        "hierarchy": hierarchy,
        "location": hierarchy["location_path"],
        "expiry_date": row["expires"],
        "last_audit": last_audit,
        "updated_at": max(filter(None, (row["modified"], row["deleted_at"]))),
        "deleted": row["deleted_at"] is not None,
    }


def _encode(
    *, type_index: int, after_id: int, changed_since: datetime | None, server_time: datetime, page_size: int
) -> str:
    return signing.dumps(
        {
            "t": type_index,
            "a": after_id,
            "c": changed_since.isoformat() if changed_since else None,
            "s": server_time.isoformat(),
            "p": page_size,
        },
        salt=_CURSOR_SALT,
    )


def _decode(cursor: str) -> tuple[int, int, datetime | None, datetime, int]:
    try:
        payload = signing.loads(cursor, salt=_CURSOR_SALT)
        type_index, after_id, page_size = int(payload["t"]), int(payload["a"]), int(payload["p"])
        changed_since = parse_datetime(payload["c"]) if payload["c"] else None
        server_time = parse_datetime(payload["s"])
    except (signing.BadSignature, KeyError, TypeError, ValueError) as error:
        raise InvalidCatalogCursorError("The cursor is invalid or was not issued by this server.") from error
    if server_time is None or not 0 <= type_index < len(CATALOG_RESOURCE_TYPES) or after_id < 0:
        raise InvalidCatalogCursorError("The cursor is invalid or was not issued by this server.")
    if not 1 <= page_size <= CATALOG_PAGE_SIZE_MAX:
        raise InvalidCatalogCursorError("The cursor is invalid or was not issued by this server.")
    return type_index, after_id, changed_since, server_time, page_size


def list_audit_catalog(
    *,
    changed_since: datetime | None = None,
    cursor: str | None = None,
    page_size: int = CATALOG_PAGE_SIZE_DEFAULT,
) -> AuditCatalogPage:
    """Return one page of auditable resources of every type, ordered by (type, id)."""
    if cursor is not None:
        start_type, after_id, changed_since, server_time, page_size = _decode(cursor)
    else:
        if not 1 <= page_size <= CATALOG_PAGE_SIZE_MAX:
            raise InvalidCatalogCursorError(f"page_size must be between 1 and {CATALOG_PAGE_SIZE_MAX}.")
        start_type, after_id, server_time = 0, 0, timezone.now()

    querysets = _typed_querysets()
    items: list[dict[str, Any]] = []
    next_cursor: str | None = None

    for type_index in range(start_type, len(CATALOG_RESOURCE_TYPES)):
        resource_type = CATALOG_RESOURCE_TYPES[type_index]
        qs = querysets[resource_type]
        if changed_since is None:
            qs = qs.filter(deleted_at__isnull=True)
        else:
            qs = qs.filter(_changed_since(resource_type, changed_since))
        if type_index == start_type and after_id:
            qs = qs.filter(id__gt=after_id)
        remaining = page_size - len(items)
        rows = list(qs.order_by("id")[: remaining + 1])
        has_more = len(rows) > remaining
        batch = rows[:remaining]
        items.extend(_project(resource_type, row) for row in batch)
        if has_more:
            next_cursor = _encode(
                type_index=type_index,
                after_id=batch[-1]["id"],
                changed_since=changed_since,
                server_time=server_time,
                page_size=page_size,
            )
            break
        if len(items) == page_size and type_index + 1 < len(CATALOG_RESOURCE_TYPES):
            next_cursor = _encode(
                type_index=type_index + 1,
                after_id=0,
                changed_since=changed_since,
                server_time=server_time,
                page_size=page_size,
            )
            break

    return AuditCatalogPage(items=items, page_size=page_size, next_cursor=next_cursor, server_time=server_time)


__all__ = (
    "CATALOG_PAGE_SIZE_DEFAULT",
    "CATALOG_PAGE_SIZE_MAX",
    "CATALOG_RESOURCE_TYPES",
    "AuditCatalogPage",
    "list_audit_catalog",
)
