"""Department scope for Labs writes (``docs/proposals/department-scope-within-a-workspace.md``).

A Lab Coordinator changes only resources and records of the departments they are assigned to; Lab
Administrators act for every department, and a resource without a department is theirs only (DS7). Who may
act for which department is decided in ``core.users``; this module only says which department a Labs record
belongs to and asks.

Application services call these after locking the record and applying the change, before saving it, so a
refusal rolls the transaction back:

* create: ``require_resource_write(actor, resource)`` (the department the new resource will have);
* update: ``before = department_of(resource)`` before applying, then
  ``require_department_write(actor, before, department_of(resource))`` (a move needs both, DS8);
* delete, lifecycle, status, placement, loans and other commands: ``require_resource_write(actor, resource)``.

Only signed-in users are scoped (``core.users.public.require_department_access``).
"""

from typing import Any

from django.db.models import Q, QuerySet

from core.labs.models import Bench, Equipment, Group, License, Room, Station
from core.labs.models.resource.base.generic_links import resource_content_types
from core.users.public import LabsPermission, require_department_access, scoped_department_ids

# Root resource models: records that point at a resource through a generic relation use these content types.
_RESOURCE_MODELS = (Room, Station, Bench, Equipment, License)


def department_of(record: Any) -> int | None:
    """The department a resource belongs to: its own, else its group's (as ``ResourceModel.clean`` fills it)."""
    department_id = getattr(record, "department_id", None)
    if department_id is None and getattr(record, "group_id", None) is not None:
        department_id = Group.objects.filter(pk=record.group_id).values_list("department_id", flat=True).first()
    return department_id


def require_department_write(
    actor: Any,
    *department_ids: int | None,
    permission: LabsPermission = LabsPermission.LAB_OPERATIONS_MANAGE,
) -> None:
    """Refuse unless ``actor`` may change records of every one of ``department_ids`` (``None``: no department)."""
    require_department_access(actor, permission, *dict.fromkeys(department_ids))


def require_resource_write(
    actor: Any,
    *records: Any,
    permission: LabsPermission = LabsPermission.LAB_OPERATIONS_MANAGE,
) -> None:
    """Refuse unless ``actor`` may change every one of ``records`` (resources, or anything with a department)."""
    require_department_write(actor, *(department_of(record) for record in records), permission=permission)


def limit_to_departments_of_resources(
    queryset: QuerySet,
    actor: Any,
    *,
    permission: LabsPermission,
    type_field: str = "resource_type",
    id_field: str = "resource_id",
) -> QuerySet:
    """``queryset`` limited to records whose resource (a generic relation) is in ``actor``'s departments.

    For scoped reads such as expenses (Q2). Unchanged when ``actor`` is not limited (enforcement off, API key,
    system caller, administrator); a resource without a department is then excluded for a coordinator (DS7).
    """
    department_ids = scoped_department_ids(actor, permission)
    if department_ids is None:
        return queryset
    allowed = Q(pk__in=[])
    for model in _RESOURCE_MODELS:
        resource_ids = model._base_manager.filter(department_id__in=department_ids).values("pk")
        allowed |= Q(**{f"{type_field}__in": resource_content_types(model), f"{id_field}__in": resource_ids})
    return queryset.filter(allowed)


__all__ = [
    "department_of",
    "limit_to_departments_of_resources",
    "require_department_write",
    "require_resource_write",
]
