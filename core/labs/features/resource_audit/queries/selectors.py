"""Read queries and selectors for resource audits."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.db.models import QuerySet

from core.common.queries.text_search import text_search_q
from core.labs.features.resource_audit.exceptions import ResourceNotFoundError
from core.labs.models.auditing.resource_audit import ResourceAudit


def _get_target_model(resource_type: str | None):
    if not resource_type:
        return None
    type_lower = resource_type.lower().strip()
    if type_lower in ("bench", "benches"):
        from core.labs.models.resource.bench.bench import Bench

        return Bench
    if type_lower in ("room", "rooms"):
        from core.labs.models.resource.location.room import Room

        return Room
    if type_lower in ("station", "stations"):
        from core.labs.models.resource.location.station import Station

        return Station
    if type_lower in ("license", "licenses"):
        from core.labs.models.resource.license.license import License

        return License
    if type_lower in ("equipment", "equipments"):
        from core.labs.models.resource.equipment.equipment import Equipment

        return Equipment
    ct = ContentType.objects.filter(app_label="labs", model=type_lower).first()
    if ct:
        return ct.model_class()
    raise ResourceNotFoundError(f"Unsupported resource type '{resource_type}'.")


def get_resource_audit(audit_id: int) -> ResourceAudit | None:
    """Retrieve an audit by primary key."""
    return (
        ResourceAudit.objects.select_related("auditor", "resource_content_type", "session").filter(pk=audit_id).first()
    )


def resolve_resource_by_uid(
    uid: str | uuid.UUID,
    *,
    resource_type: str | None = None,
) -> models.Model:
    """Resolve an active lab resource by its immutable UUID."""
    from core.labs.models.resource.bench.bench import Bench
    from core.labs.models.resource.equipment.equipment import Equipment
    from core.labs.models.resource.license.license import License
    from core.labs.models.resource.location.room import Room
    from core.labs.models.resource.location.station import Station

    try:
        uid_val = uuid.UUID(str(uid))
    except (ValueError, TypeError, AttributeError) as err:
        raise ResourceNotFoundError(f"Invalid UUID: '{uid}'") from err

    target_model = _get_target_model(resource_type)
    if target_model is not None:
        res = target_model.objects.filter(uid=uid_val, deleted_at__isnull=True).first()
    else:
        res = (
            Equipment.objects.filter(uid=uid_val, deleted_at__isnull=True).first()
            or Bench.objects.filter(uid=uid_val, deleted_at__isnull=True).first()
            or License.objects.filter(uid=uid_val, deleted_at__isnull=True).first()
            or Room.objects.filter(uid=uid_val, deleted_at__isnull=True).first()
            or Station.objects.filter(uid=uid_val, deleted_at__isnull=True).first()
        )
    if res is None:
        raise ResourceNotFoundError(f"Resource with UID '{uid}' not found.")
    return res


def list_audits_by_uid(
    uid: str | uuid.UUID,
    *,
    resource_type: str | None = None,
    result: str | None = None,
) -> QuerySet[ResourceAudit]:
    """List audits for a resource identified by immutable UUID."""
    resource = resolve_resource_by_uid(uid, resource_type=resource_type)
    ct = ContentType.objects.get_for_model(resource, for_concrete_model=False)
    qs = (
        ResourceAudit.objects.filter(
            resource_content_type=ct,
            resource_object_id=resource.pk,
        )
        .select_related("auditor", "resource_content_type", "session")
        .prefetch_related("resource")
    )
    if result:
        qs = qs.filter(result=result.upper())
    return qs.order_by("-audited_at", "-id")


def get_latest_audit_by_uid(
    uid: str | uuid.UUID,
    *,
    resource_type: str | None = None,
) -> ResourceAudit | None:
    """Retrieve latest audit for a resource resolved by UID."""
    return list_audits_by_uid(uid, resource_type=resource_type).first()


def list_all_resource_audits(
    *,
    resource_type: str | None = None,
    result: str | None = None,
    auditor_id: int | None = None,
    session_id: int | None = None,
    audited_at_gte: datetime | None = None,
    audited_at_lt: datetime | None = None,
    search: str | None = None,
) -> QuerySet[ResourceAudit]:
    """List resource audits globally with optional filtering."""
    qs = (
        ResourceAudit.objects.select_related("auditor", "resource_content_type", "session")
        .prefetch_related("resource")
        .all()
    )

    if resource_type:
        type_lower = resource_type.lower().strip()
        ct = ContentType.objects.filter(app_label="labs", model=type_lower).first()
        if ct:
            qs = qs.filter(resource_content_type=ct)
        else:
            return qs.none()

    if result:
        qs = qs.filter(result=result.upper())

    if auditor_id is not None:
        qs = qs.filter(auditor_id=auditor_id)

    if session_id is not None:
        qs = qs.filter(session_id=session_id)

    if audited_at_gte is not None:
        qs = qs.filter(audited_at__gte=audited_at_gte)

    if audited_at_lt is not None:
        qs = qs.filter(audited_at__lt=audited_at_lt)

    if search:
        qs = qs.filter(text_search_q(search, ("remarks", "auditor__username", "auditor__display_name")))

    return qs.order_by("-audited_at", "-id")


def get_audit_result_options() -> list[dict[str, Any]]:
    """Return flat options array strictly conforming to system /options standard."""
    return [
        {"id": 1, "sku": ResourceAudit.Result.PASS.value, "name": ResourceAudit.Result.PASS.label},
        {"id": 2, "sku": ResourceAudit.Result.FAIL.value, "name": ResourceAudit.Result.FAIL.label},
        {"id": 3, "sku": ResourceAudit.Result.MISSING.value, "name": ResourceAudit.Result.MISSING.label},
        {"id": 4, "sku": ResourceAudit.Result.NOT_ASSESSED.value, "name": ResourceAudit.Result.NOT_ASSESSED.label},
    ]
