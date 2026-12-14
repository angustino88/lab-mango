"""Labs access control: resolve what a user may do, and the endpoint policy that checks it.

Design: ``docs/proposals/role-based-access-redesign.md``. Three layers, each with one owner:

* **Role** (``core.users.roles``): who a person is. Assigned through their URS group
  (``URSGroup.labs_role``, edited by superusers in Django admin). A user's roles are the ``labs_role``
  values of the URS groups whose Django group they belong to, plus the roles those imply.
* **Permission** (``core.users.permissions``): what can be done. ``ROLE_PERMISSIONS`` maps roles to
  permissions; it is the access matrix.
* **Check** (this module): features call ``has_permission`` and endpoints declare a
  ``LabsAccessPolicy``. Nothing outside ``core.users`` checks a role
  (``tests/architecture/test_users_feature_boundaries.py``).

Deny by default: anonymous users, API keys, users without a mapped group and unknown permissions hold
nothing (inactive users cannot sign in). Superusers (platform owners) hold every permission. Django
``is_staff`` only opens the Django admin site and grants no Labs permission.

Roles are read from the database once per request and cached on the user instance. Code that changes a
user's groups and then re-checks access on the same instance must call ``clear_labs_roles_cache`` first.
Object-level rules (such as booking ownership) are enforced in the application layer, and querysets must
still be scoped by the caller.

**Department scope** (``docs/proposals/department-scope-within-a-workspace.md``): for the permissions in
``DEPARTMENT_SCOPED``, a Lab Coordinator may change only records of the departments they are assigned to
(``DepartmentAssignment``). Holders of ``department.assign`` (Lab Administrators) and superusers act for every
department; a record without a department is theirs only (DS7). Features pass the record's department id to
``require_permission``/``has_permission`` (``department=``) or call ``require_department_access``. While
``LABS_DEPARTMENT_SCOPE_ENFORCED`` is off, a refusal is only logged (``department_scope_would_deny``).
"""

import logging
from dataclasses import dataclass
from typing import Any, cast

from django.conf import settings
from django.db.models import Manager, Model, Q, QuerySet

from core.common.api.permissions import CapabilityPermission, is_authenticated
from core.common.cache import get_namespace_version, safe_cache_delete, safe_cache_get, safe_cache_set
from core.common.domain.errors import Forbidden
from core.users.models import DepartmentAssignment, URSGroup, User
from core.users.permissions import (
    ALL_PERMISSIONS,
    DEPARTMENT_SCOPED,
    LabsPermission,
    permissions_for_roles,
    roles_granting,
)
from core.users.roles import LabsRole

logger = logging.getLogger(__name__)

_ROLES_CACHE_ATTR = "_labs_roles_cache"
_SCOPE_CACHE_ATTR = "_labs_department_scope_cache"
_VALID_ROLES = frozenset(LabsRole.values)
USERS_ACCESS_CACHE_NAMESPACE = "users:access"


def _roles_cache_key(user_id: Any, version: int) -> str:
    return f"users:labs_roles:v{version}:{user_id}"


def effective_labs_roles(user: Any) -> frozenset[str]:
    """The Labs roles assigned to ``user`` through URS groups (or ``admin`` for superusers).

    Hierarchy expansion happens in ``permissions_for_roles`` when computing ``effective_permissions``, so an
    administrator's ``effective_roles.labs`` lists ``["admin"]`` while their ``effective_permissions.labs``
    includes every permission granted by ``admin``, ``coord`` and ``member``.
    """
    if not is_authenticated(user):
        return frozenset()
    if user.is_superuser:
        return frozenset({LabsRole.ADMIN.value})

    cached = getattr(user, _ROLES_CACHE_ATTR, None)
    if cached is not None:
        return cached

    cache_enabled = bool(getattr(settings, "API_AUTH_CACHE_ENABLED", False))
    cache_key: str | None = None
    if cache_enabled and getattr(user, "pk", None) is not None:
        ns_ver = get_namespace_version(USERS_ACCESS_CACHE_NAMESPACE)
        if ns_ver > 0:
            cache_key = _roles_cache_key(user.pk, ns_ver)
            cached_roles = safe_cache_get(cache_key)
            if cached_roles is not None:
                roles = frozenset(role for role in cached_roles if role in _VALID_ROLES)
                setattr(user, _ROLES_CACHE_ATTR, roles)
                return roles

    assigned_roles = URSGroup.objects.filter(group__user=user).values_list("labs_role", flat=True).distinct()
    roles = frozenset(role for role in assigned_roles if role in _VALID_ROLES)
    setattr(user, _ROLES_CACHE_ATTR, roles)
    if cache_key is not None:
        ttl = int(getattr(settings, "API_AUTH_CACHE_TTL", 120) or 120)
        safe_cache_set(cache_key, tuple(sorted(roles)), timeout=ttl)
    return roles


def effective_permissions(user: Any) -> frozenset[str]:
    """Every Labs permission ``user`` holds (at most one query per request, shared with the roles)."""
    if is_authenticated(user) and user.is_superuser:
        return ALL_PERMISSIONS
    return permissions_for_roles(effective_labs_roles(user))


class DepartmentScopeDenied(Forbidden):
    """The user holds the permission, but not for the record's department."""

    code = "department_scope"
    default_message = "You can change only records of the departments you are assigned to."


@dataclass(frozen=True, slots=True)
class DepartmentScope:
    """The departments a user may change: every one, or a fixed set of ids."""

    every_department: bool
    department_ids: frozenset[int]

    def covers(self, department_id: int | None) -> bool:
        """Whether a record of ``department_id`` may be changed; ``None`` (no department) needs every one."""
        if self.every_department:
            return True
        return department_id is not None and department_id in self.department_ids


EVERY_DEPARTMENT = DepartmentScope(every_department=True, department_ids=frozenset())
NO_DEPARTMENT = DepartmentScope(every_department=False, department_ids=frozenset())

# Marks "no department given" in ``has_permission``/``require_permission`` (``None`` means "no department").
_ANY_DEPARTMENT: Any = object()


def _departments() -> Manager[Model]:
    """The labs Department manager, reached through the assignment FK so users does not import labs."""
    model = DepartmentAssignment._meta.get_field("department").related_model
    assert isinstance(model, type) and issubclass(model, Model)
    return model._default_manager


def department_scope(user: Any) -> DepartmentScope:
    """The departments ``user`` may change (at most two queries per request, cached on the user).

    Superusers and holders of ``department.assign`` get every department. Others get their
    ``DepartmentAssignment`` rows; with none, and ``LABS_DEPARTMENT_SCOPE_SINGLE_DEPARTMENT`` on, the only
    active department when the workspace has exactly one (DS10).
    """
    if not is_authenticated(user):
        return NO_DEPARTMENT
    if user.is_superuser or LabsPermission.DEPARTMENT_ASSIGN in effective_permissions(user):
        return EVERY_DEPARTMENT
    cached = getattr(user, _SCOPE_CACHE_ATTR, None)
    if cached is not None:
        return cached
    ids = frozenset(DepartmentAssignment.objects.filter(user_id=user.pk).values_list("department_id", flat=True))
    if not ids and getattr(settings, "LABS_DEPARTMENT_SCOPE_SINGLE_DEPARTMENT", True):
        active = list(_departments().filter(active=True).values_list("pk", flat=True)[:2])
        if len(active) == 1:
            ids = frozenset(active)
    scope = DepartmentScope(every_department=False, department_ids=ids)
    setattr(user, _SCOPE_CACHE_ATTR, scope)
    return scope


def _department_allowed(user: Any, permission: LabsPermission, department_id: int | None) -> bool:
    if permission not in DEPARTMENT_SCOPED or department_scope(user).covers(department_id):
        return True
    if getattr(settings, "LABS_DEPARTMENT_SCOPE_ENFORCED", False):
        return False
    logger.info(
        "department_scope_would_deny",
        extra={"user_id": getattr(user, "pk", None), "permission": str(permission), "department_id": department_id},
    )
    return True


def has_permission(user: Any, permission: LabsPermission, *, department: Any = _ANY_DEPARTMENT) -> bool:
    """Whether ``user`` holds ``permission``. API keys and anonymous users hold none.

    With ``department`` (a department id, or ``None`` for a record without one), a department-scoped
    permission must also cover that department (module docstring).
    """
    if permission not in effective_permissions(user):
        return False
    if department is _ANY_DEPARTMENT:
        return True
    return _department_allowed(user, permission, department)


def require_permission(
    user: Any,
    permission: LabsPermission,
    *,
    message: str | None = None,
    department: Any = _ANY_DEPARTMENT,
) -> None:
    """Raise ``Forbidden`` (code ``permission_denied``) unless ``user`` holds ``permission``.

    With ``department``, raise ``DepartmentScopeDenied`` (code ``department_scope``) when the permission is
    held but not for that department. Features that already publish a specific error code keep raising their
    own error after ``has_permission``.
    """
    if permission not in effective_permissions(user):
        raise Forbidden(message)
    if department is not _ANY_DEPARTMENT and not _department_allowed(user, permission, department):
        raise DepartmentScopeDenied()


def require_department_access(actor: Any, permission: LabsPermission, *department_ids: int | None) -> None:
    """Refuse a change to records of ``department_ids`` unless ``actor`` may act for every one of them.

    For application services whose endpoint policy already decided who holds ``permission``: the scope only
    narrows what a holder may change. Only signed-in holders are scoped: API keys (no user, off in production),
    system jobs (no actor) and users acting through another rule (for example a member's own booking) were
    authorized by the endpoint or the caller. A move between departments passes both (DS8).
    """
    if not is_authenticated(actor) or permission not in effective_permissions(actor):
        return
    for department_id in department_ids:
        if not _department_allowed(actor, permission, department_id):
            raise DepartmentScopeDenied()


def scoped_department_ids(user: Any, permission: LabsPermission) -> frozenset[int] | None:
    """The departments ``user`` is limited to when using ``permission``, or ``None`` when not limited.

    Not limited while enforcement is off, for API keys and system callers (not signed-in users), for users
    who do not hold ``permission`` (the endpoint decided), for permissions outside ``DEPARTMENT_SCOPED``, and
    for users acting for every department. For scoped reads (finance, Q2) and write pickers.
    """
    if (
        not getattr(settings, "LABS_DEPARTMENT_SCOPE_ENFORCED", False)
        or not is_authenticated(user)
        or permission not in DEPARTMENT_SCOPED
        or permission not in effective_permissions(user)
    ):
        return None
    scope = department_scope(user)
    return None if scope.every_department else scope.department_ids


def scope_queryset(
    queryset: QuerySet,
    user: Any,
    *,
    permission: LabsPermission = LabsPermission.LAB_OPERATIONS_MANAGE,
    field: str = "department",
) -> QuerySet:
    """``queryset`` limited to records of the departments ``user`` may use ``permission`` for.

    ``field`` names the department relation. Unchanged when ``scoped_department_ids`` is ``None``.
    """
    department_ids = scoped_department_ids(user, permission)
    if department_ids is None:
        return queryset
    return queryset.filter(**{f"{field}__in": department_ids})


def effective_departments(user: Any) -> dict[str, Any]:
    """The departments ``user`` may change, for ``GET /api/users/me``.

    ``{"has_all_departments": bool, "is_enforced": bool, "departments": [{"id", "name"}]}``:
    ``has_all_departments`` for administrators and superusers (``departments`` then empty); ``is_enforced``
    mirrors ``LABS_DEPARTMENT_SCOPE_ENFORCED``.
    """
    scope = department_scope(user)
    departments: list[dict[str, Any]] = []
    if not scope.every_department and scope.department_ids:
        departments = [
            {"id": pk, "name": name}
            for pk, name in _departments().filter(pk__in=scope.department_ids)
            .order_by("name")
            .values_list("pk", "name")
        ]
    return {
        "has_all_departments": scope.every_department,
        "is_enforced": bool(getattr(settings, "LABS_DEPARTMENT_SCOPE_ENFORCED", False)),
        "departments": departments,
    }


def is_lab_operator(user: Any) -> bool:
    """Whether ``user`` is a lab operator (holds lab operations authority). For wording, not for rules."""
    return has_permission(user, LabsPermission.LAB_OPERATIONS_MANAGE)


def users_with_permission(permission: LabsPermission) -> QuerySet[User]:
    """Active users who hold ``permission`` through a role, or as superusers. One query; usable as a subquery."""
    granting = roles_granting(permission)
    return (
        User.objects.filter(is_active=True)
        .filter(Q(is_superuser=True) | Q(groups__ursgroup__labs_role__in=granting))
        .distinct()
    )


def lab_operators_without_departments() -> QuerySet[User]:
    """Active lab operators who would act for no department (rollout step 2 of department scope).

    Holders of ``department.assign`` and superusers act for every department and are not listed. Empty when
    ``LABS_DEPARTMENT_SCOPE_SINGLE_DEPARTMENT`` covers a workspace with exactly one active department.
    """
    if getattr(settings, "LABS_DEPARTMENT_SCOPE_SINGLE_DEPARTMENT", True):
        if _departments().filter(active=True).count() == 1:
            return User.objects.none()
    every_department = users_with_permission(LabsPermission.DEPARTMENT_ASSIGN).values("pk")
    return (
        users_with_permission(LabsPermission.LAB_OPERATIONS_MANAGE)
        .exclude(pk__in=every_department)
        .exclude(pk__in=DepartmentAssignment.objects.values("user_id"))
        .order_by("username")
    )


def clear_labs_roles_cache(user: Any) -> None:
    """Drop the cached roles on ``user`` after its groups or role mappings change."""
    for attr in (_ROLES_CACHE_ATTR, _SCOPE_CACHE_ATTR):
        if hasattr(user, attr):
            delattr(user, attr)
    if getattr(settings, "API_AUTH_CACHE_ENABLED", False) and getattr(user, "pk", None) is not None:
        ns_ver = get_namespace_version(USERS_ACCESS_CACHE_NAMESPACE)
        if ns_ver > 0:
            safe_cache_delete(_roles_cache_key(user.pk, ns_ver))


class LabsAccessPolicy(CapabilityPermission):
    """DRF permission for Labs endpoints: one permission for reads, one for writes (``None`` denies).

    Create policies with ``LabsAccessPolicy.of`` and name them after what they protect; compose with
    ``HasAPIKeyAccess`` (``HasAPIKeyAccess | policy``) only where machine clients are allowed.
    """

    def resolve_capabilities(self, user: Any) -> frozenset[str]:
        return effective_permissions(user)

    @classmethod
    def of(
        cls,
        name: str,
        *,
        read: LabsPermission | None,
        write: LabsPermission | None,
    ) -> type["LabsAccessPolicy"]:
        policy = cast(type[LabsAccessPolicy], cls.requiring(read=read, write=write, name=name))
        policy.__doc__ = f"Reads: {read.value if read else 'nobody'}. Writes: {write.value if write else 'nobody'}."
        return policy


__all__ = [
    "EVERY_DEPARTMENT",
    "NO_DEPARTMENT",
    "DepartmentScope",
    "DepartmentScopeDenied",
    "LabsAccessPolicy",
    "LabsPermission",
    "clear_labs_roles_cache",
    "department_scope",
    "effective_departments",
    "effective_labs_roles",
    "effective_permissions",
    "has_permission",
    "is_lab_operator",
    "lab_operators_without_departments",
    "require_department_access",
    "require_permission",
    "scope_queryset",
    "scoped_department_ids",
    "users_with_permission",
]
