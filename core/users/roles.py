"""Labs roles: who a person is in the lab. Design: ``docs/proposals/role-based-access-redesign.md``.

A role is assigned to people through their URS group (``URSGroup.labs_role``, edited in Django admin). Roles in
``MANUAL_LABS_ROLES`` (today Lab Storekeeper only, held by a handful of people) can also be given to one person by a
superuser (``User.manual_labs_role``); URS sync never changes that, so it adds to whatever the URS groups grant.
Roles say nothing about endpoints or features: what a role may do is the set of permissions it grants
(``core.users.permissions.ROLE_PERMISSIONS``). Code outside ``core.users`` never checks a role.

Stored values are persisted and must not change; labels are the names people see.

* Lab Administrator (``admin``): owns the lab system: user directory, equipment reference data, agent
  configuration, imports, device profile approval.
* Lab Coordinator (``coord``): runs daily lab operations: resources, downtime, everyone's bookings and
  their approval, monitoring, procurement, expenses and finance reports, service desk requests.
* Lab Storekeeper (``storekeeper``): receives deliveries: sees every requisition sent to the company and records goods
  receipts, delivery evidence and loan returns for them. Usually combined with another role.
* Lab Member (``member``): uses the lab: dashboard, leaderboard and own bench bookings.

*Lab operator* is the umbrella term for a person whose role grants lab operations authority
(``LabsPermission.LAB_OPERATIONS_MANAGE``): today Lab Coordinators and Lab Administrators.
"""

from django.db import models

from core.common.api.permissions import RoleHierarchy


class LabsRole(models.TextChoices):
    """Labs roles. Values are persisted in ``URSGroup.labs_role``."""

    ADMIN = "admin", "Lab Administrator"
    COORDINATOR = "coord", "Lab Coordinator"
    STOREKEEPER = "storekeeper", "Lab Storekeeper"
    MEMBER = "member", "Lab Member"


# Higher roles imply lower ones: a Lab Administrator also holds everything a Lab Coordinator holds.
# Lab Storekeeper is a side role: it implies Lab Member only, and no other role implies it.
LABS_ROLE_HIERARCHY = RoleHierarchy(
    grants={
        LabsRole.ADMIN: (LabsRole.COORDINATOR, LabsRole.MEMBER),
        LabsRole.COORDINATOR: (LabsRole.MEMBER,),
        LabsRole.STOREKEEPER: (LabsRole.MEMBER,),
        LabsRole.MEMBER: (),
    }
)


# Roles a superuser may give one person directly, besides URS groups. Lab Administrator and Lab Coordinator stay
# URS-only so elevated access always follows the directory.
MANUAL_LABS_ROLES: tuple[str, ...] = (LabsRole.STOREKEEPER.value,)


__all__ = ["LABS_ROLE_HIERARCHY", "MANUAL_LABS_ROLES", "LabsRole"]
