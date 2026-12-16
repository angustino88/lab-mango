"""Labs roles: who a person is in the lab. Design: ``docs/proposals/role-based-access-redesign.md``.

There are two kinds of role:

* **Main roles** (``MAIN_LABS_ROLES``): Lab Member < Lab Coordinator < Lab Administrator. A person's level in the
  lab, assigned through their URS group (``URSGroup.labs_role``, edited in Django admin).
* **Extra roles** (``EXTRA_LABS_ROLES``): Lab Storekeeper and Lab Finance. One duty each, on top of a main role.
  They come from a URS group or are given to one person by a superuser (``User.extra_labs_roles``; URS sync never
  changes that). An extra role counts only while the person also holds Lab Coordinator or Lab Administrator
  (``EXTRA_ROLE_ELIGIBLE_ROLES``); a Lab Member, or someone with no main role, gets nothing from it
  (``apply_extra_role_eligibility``).

Roles say nothing about endpoints or features: what a role may do is the set of permissions it grants
(``core.users.permissions.ROLE_PERMISSIONS``). Code outside ``core.users`` never checks a role.

Stored values are persisted and must not change; labels are the names people see.

* Lab Administrator (``admin``): owns the lab system: user directory, equipment reference data, agent
  configuration, imports, device profile approval.
* Lab Coordinator (``coord``): runs daily lab operations: resources, downtime, everyone's bookings and
  their approval, monitoring, procurement, service desk requests.
* Lab Member (``member``): uses the lab: dashboard, leaderboard and own bench bookings.
* Lab Storekeeper (``storekeeper``, extra): receives deliveries: sees every requisition sent to the company and
  records goods receipts, delivery evidence and loan returns for them.
* Lab Finance (``finance``, extra): expenses and finance reports.

*Lab operator* is the umbrella term for a person whose role grants lab operations authority
(``LabsPermission.LAB_OPERATIONS_MANAGE``): today Lab Coordinators and Lab Administrators.
"""

from collections.abc import Iterable

from django.db import models

from core.common.api.permissions import RoleHierarchy


class LabsRole(models.TextChoices):
    """Labs roles. Values are persisted in ``URSGroup.labs_role`` and ``User.extra_labs_roles``."""

    ADMIN = "admin", "Lab Administrator"
    COORDINATOR = "coord", "Lab Coordinator"
    STOREKEEPER = "storekeeper", "Lab Storekeeper"
    FINANCE = "finance", "Lab Finance"
    MEMBER = "member", "Lab Member"


MAIN_LABS_ROLES: tuple[str, ...] = (LabsRole.ADMIN.value, LabsRole.COORDINATOR.value, LabsRole.MEMBER.value)
EXTRA_LABS_ROLES: tuple[str, ...] = (LabsRole.STOREKEEPER.value, LabsRole.FINANCE.value)
# The main roles that may hold an extra role. Lab Members are not eligible.
EXTRA_ROLE_ELIGIBLE_ROLES: tuple[str, ...] = (LabsRole.ADMIN.value, LabsRole.COORDINATOR.value)

# Higher roles imply lower ones: a Lab Administrator also holds everything a Lab Coordinator holds.
# Extra roles imply nothing and no role implies them; eligibility is checked by ``apply_extra_role_eligibility``.
LABS_ROLE_HIERARCHY = RoleHierarchy(
    grants={
        LabsRole.ADMIN: (LabsRole.COORDINATOR, LabsRole.MEMBER),
        LabsRole.COORDINATOR: (LabsRole.MEMBER,),
        LabsRole.MEMBER: (),
        LabsRole.STOREKEEPER: (),
        LabsRole.FINANCE: (),
    }
)


def apply_extra_role_eligibility(roles: Iterable[str]) -> frozenset[str]:
    """``roles`` without its extra roles unless it also holds Lab Coordinator or Lab Administrator."""
    held = frozenset(roles)
    if held & set(EXTRA_ROLE_ELIGIBLE_ROLES):
        return held
    return held - set(EXTRA_LABS_ROLES)


__all__ = [
    "EXTRA_LABS_ROLES",
    "EXTRA_ROLE_ELIGIBLE_ROLES",
    "LABS_ROLE_HIERARCHY",
    "MAIN_LABS_ROLES",
    "LabsRole",
    "apply_extra_role_eligibility",
]
