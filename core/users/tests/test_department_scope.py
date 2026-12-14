"""Department scope within a workspace (docs/proposals/department-scope-within-a-workspace.md)."""

import logging

import pytest
from django.contrib.auth.models import AnonymousUser

from core.labs.models import Department
from core.users.access import (
    DepartmentScopeDenied,
    clear_labs_roles_cache,
    department_scope,
    effective_departments,
    has_permission,
    lab_operators_without_departments,
    require_department_access,
    require_permission,
    scope_queryset,
    scoped_department_ids,
)
from core.users.models import DepartmentAssignment
from core.users.permissions import DEPARTMENT_SCOPED, ROLE_PERMISSIONS, LabsPermission, render_access_matrix
from core.users.roles import LabsRole
from tests.factories import UserFactory, grant_labs_role

pytestmark = pytest.mark.django_db

OPS = LabsPermission.LAB_OPERATIONS_MANAGE


@pytest.fixture()
def departments():
    return Department.objects.create(name="Alpha"), Department.objects.create(name="Beta")


@pytest.fixture()
def coordinator(departments):
    user = grant_labs_role(UserFactory(), "coord")
    DepartmentAssignment.objects.create(user=user, department=departments[0])
    return user


@pytest.fixture()
def enforced(settings):
    settings.LABS_DEPARTMENT_SCOPE_ENFORCED = True
    return settings


def test_scoped_permissions_are_operator_permissions_and_shown_in_the_matrix():
    coordinator_grants = ROLE_PERMISSIONS[LabsRole.COORDINATOR]
    assert DEPARTMENT_SCOPED <= coordinator_grants
    assert LabsPermission.DEPARTMENT_ASSIGN in ROLE_PERMISSIONS[LabsRole.ADMIN]
    matrix = render_access_matrix()
    assert "Department scoped" in matrix
    assert f"| `{OPS.value}` |" in matrix


def test_coordinator_covers_only_assigned_departments(coordinator, departments, enforced):
    alpha, beta = departments
    scope = department_scope(coordinator)
    assert not scope.every_department
    assert scope.department_ids == frozenset({alpha.pk})
    assert has_permission(coordinator, OPS, department=alpha.pk)
    assert not has_permission(coordinator, OPS, department=beta.pk)
    # A record without a department belongs to administrators only (DS7).
    assert not has_permission(coordinator, OPS, department=None)
    # Without a department the check is the plain permission check.
    assert has_permission(coordinator, OPS)


def test_administrators_and_superusers_act_for_every_department(departments, enforced):
    admin = grant_labs_role(UserFactory(), "admin")
    superuser = UserFactory(is_superuser=True)
    for user in (admin, superuser):
        assert department_scope(user).every_department
        assert has_permission(user, OPS, department=departments[1].pk)
        assert has_permission(user, OPS, department=None)
        assert scoped_department_ids(user, OPS) is None


def test_unscoped_permission_ignores_the_department(coordinator, departments, enforced):
    # Reads and member permissions are never limited.
    assert has_permission(coordinator, LabsPermission.DASHBOARD_READ, department=departments[1].pk)


def test_require_permission_refuses_with_department_scope_code(coordinator, departments, enforced):
    require_permission(coordinator, OPS, department=departments[0].pk)
    with pytest.raises(DepartmentScopeDenied) as raised:
        require_permission(coordinator, OPS, department=departments[1].pk)
    assert raised.value.code == "department_scope"


def test_require_department_access_needs_every_department_of_a_move(coordinator, departments, enforced):
    alpha, beta = departments
    require_department_access(coordinator, OPS, alpha.pk)
    with pytest.raises(DepartmentScopeDenied):
        require_department_access(coordinator, OPS, alpha.pk, beta.pk)


def test_require_department_access_leaves_others_to_the_endpoint(departments, enforced):
    member = grant_labs_role(UserFactory(), "member")
    for actor in (None, AnonymousUser(), member):
        require_department_access(actor, OPS, departments[1].pk)


def test_enforcement_off_only_logs(coordinator, departments, settings, caplog):
    settings.LABS_DEPARTMENT_SCOPE_ENFORCED = False
    with caplog.at_level(logging.INFO, logger="core.users.access"):
        require_department_access(coordinator, OPS, departments[1].pk)
    assert any(record.getMessage() == "department_scope_would_deny" for record in caplog.records)
    assert scoped_department_ids(coordinator, OPS) is None


def test_coordinator_without_assignment_acts_for_nothing(departments, enforced):
    user = grant_labs_role(UserFactory(), "coord")
    assert department_scope(user).department_ids == frozenset()
    with pytest.raises(DepartmentScopeDenied):
        require_department_access(user, OPS, departments[0].pk)
    assert user in lab_operators_without_departments()


def test_single_department_workspace_needs_no_assignment(enforced):
    only = Department.objects.create(name="Only")
    user = grant_labs_role(UserFactory(), "coord")
    assert department_scope(user).department_ids == frozenset({only.pk})
    assert not lab_operators_without_departments().exists()
    enforced.LABS_DEPARTMENT_SCOPE_SINGLE_DEPARTMENT = False
    clear_labs_roles_cache(user)
    assert department_scope(user).department_ids == frozenset()


def test_assignment_change_applies_after_the_request_cache_is_cleared(coordinator, departments, enforced):
    beta = departments[1]
    assert not has_permission(coordinator, OPS, department=beta.pk)
    DepartmentAssignment.objects.create(user=coordinator, department=beta)
    clear_labs_roles_cache(coordinator)
    assert has_permission(coordinator, OPS, department=beta.pk)


def test_scope_queryset_limits_only_when_enforced(coordinator, departments, settings):
    queryset = Department.objects.all()
    settings.LABS_DEPARTMENT_SCOPE_ENFORCED = False
    assert scope_queryset(queryset, coordinator, field="id").count() == 2
    settings.LABS_DEPARTMENT_SCOPE_ENFORCED = True
    assert list(scope_queryset(queryset, coordinator, field="id")) == [departments[0]]


def test_effective_departments_shape(coordinator, departments, enforced):
    assert effective_departments(coordinator) == {
        "has_all_departments": False,
        "is_enforced": True,
        "departments": [{"id": departments[0].pk, "name": "Alpha"}],
    }
    admin = grant_labs_role(UserFactory(), "admin")
    assert effective_departments(admin) == {"has_all_departments": True, "is_enforced": True, "departments": []}


def test_me_endpoint_reports_effective_departments(coordinator, departments, enforced):
    from rest_framework.test import APIClient

    client = APIClient()
    client.force_authenticate(coordinator)
    response = client.get("/api/users/me")
    assert response.status_code == 200
    assert response.json()["data"]["effective_departments"] == {
        "has_all_departments": False,
        "is_enforced": True,
        "departments": [{"id": departments[0].pk, "name": "Alpha"}],
    }


def _admin_client(user):
    from django.test import Client

    client = Client()
    client.force_login(user)
    return client


def test_lab_administrator_assigns_and_removes_departments_with_audit(departments):
    from core.users.models import RoleAuditEvent

    lab_admin = grant_labs_role(UserFactory(username="lab_admin", is_staff=True), "admin")
    target = grant_labs_role(UserFactory(username="coord_one"), "coord")
    client = _admin_client(lab_admin)

    response = client.post(
        "/admin/users/departmentassignment/add/", {"user": target.pk, "department": departments[1].pk}
    )

    assert response.status_code == 302, response.content
    assignment = DepartmentAssignment.objects.get(user=target)
    assert assignment.department == departments[1]
    assert assignment.assigned_by_id == lab_admin.pk
    (granted,) = RoleAuditEvent.objects.filter(event_type="department_assigned")
    assert (granted.actor_label, granted.target_label, granted.subject) == ("lab_admin", "coord_one", "Beta")

    client.post(f"/admin/users/departmentassignment/{assignment.pk}/delete/", {"post": "yes"})

    assert not DepartmentAssignment.objects.filter(user=target).exists()
    (removed,) = RoleAuditEvent.objects.filter(event_type="department_unassigned")
    assert removed.changes == {"department": {"before": "Beta", "after": None}}


def test_coordinator_cannot_assign_departments(departments):
    staff_coordinator = grant_labs_role(UserFactory(is_staff=True), "coord")
    client = _admin_client(staff_coordinator)

    response = client.post(
        "/admin/users/departmentassignment/add/", {"user": staff_coordinator.pk, "department": departments[1].pk}
    )

    assert response.status_code == 403
    assert not DepartmentAssignment.objects.exists()
