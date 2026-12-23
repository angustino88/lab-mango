"""Labs endpoint access policies: the permission each Labs area requires (design: role-based-access-redesign.md).

Who holds each permission is decided only in ``core.users.permissions.ROLE_PERMISSIONS``; this module only
says which permission an endpoint needs. Every Labs view inherits ``LAB_OPERATIONS_ACCESS`` from the Labs
base views or sets one of the policies below. ``core/labs/tests/test_access_policy.py`` walks every
``/api/labs/`` route and fails when a route is not covered.

* ``LAB_OPERATIONS_ACCESS`` (default): lab operators read and write.
* ``DASHBOARD_ACCESS``, ``LEADERBOARD_ACCESS``: every Labs role reads; nobody writes.
* ``BENCH_FAVORITE_ACCESS``: everyone who reads the dashboard stars benches there, for themselves only.
* ``BUILDING_ACCESS``: lab operators read a building; writing one follows the write rule of the location catalogs
  (``can_import_lab_reference_data``).
* ``BENCH_BOOKING_ACCESS``: every Labs role reads and writes; ownership is enforced per object.
* ``BENCH_BOOKING_DECISION_ACCESS``: approving or rejecting a booking.
* ``KEY_BOOKING_ACCESS``: lab operators read lockers and book keys; ownership is enforced per object.
* ``KEY_INVENTORY_ACCESS``: lab operators list and add lockers.
* ``KEY_OPERATIONS_ACCESS``: lab operators manage lockers, keys and custody. Users only: no API keys, since
  every key write is attributed to a person in the audit trail.
* ``FINANCE_ACCESS``: expenses and finance reports.
* ``PROCUREMENT_ACCESS``: requisitions and receiving. Anyone who raises requisitions, receives deliveries or
  audits them reaches the endpoints; each requisition then admits only the people it belongs to or is shared
  with (``core/labs/features/procurement/application/collaboration.py``).
* ``REQUISITION_CREATE_ACCESS``: the requisition register; everyone above reads it, requesters create, and
  someone who only receives would create internal transfers only (the channel rule is the procurement command's;
  storekeepers are coordinators or administrators today, so they also request).
* ``MONITORING_EVENT_ACCESS``: lab operators read monitoring events; no user records one. Agents report through
  the signed ``/agent/...`` endpoints, so an event recorded by a person could only pose as an agent's (audit F-24).
* ``ORGANIZATION_ACCESS``: departments and groups lookups every Labs role reads.
* ``WORKBOOK_IMPORT_ACCESS``: the data workbook import (Lab Administrators).
* ``FIVE_S_AUDIT_ACCESS``: 5S audits. Every Labs role reaches the endpoints because owners self-audit their own
  room, station or bench (5S decision D2); each audit then admits operators (``five_s_audit.conduct``), its
  auditor and the target's owner (``core/labs/features/five_s_audit/application/policies.py``). Users only: every
  5S write is attributed to a person.

API keys (``HasAPIKeyAccess``) read through the policies composed with it while ``API_KEY_ACCESS_ENABLED`` is on
(off in production); they write only with ``API_KEY_WRITE_ACCESS_ENABLED`` (decision D4). Users without a Labs
role get nothing.
"""

from typing import Any

from core.common.api.permissions import HasAPIKeyAccess, PermissionClasses
from core.users.public import LabsAccessPolicy, LabsPermission, has_permission

_P = LabsPermission

LAB_OPERATIONS_ACCESS: PermissionClasses = [
    HasAPIKeyAccess
    | LabsAccessPolicy.of("LabOperationsAccess", read=_P.LAB_OPERATIONS_MANAGE, write=_P.LAB_OPERATIONS_MANAGE)
]
BENCH_LAYOUT_ACCESS: PermissionClasses = [
    HasAPIKeyAccess | LabsAccessPolicy.of("BenchLayoutAccess", read=_P.DASHBOARD_READ, write=_P.LAB_OPERATIONS_MANAGE)
]
STATION_STORAGE_LAYOUT_ACCESS: PermissionClasses = [
    HasAPIKeyAccess
    | LabsAccessPolicy.of("StationStorageLayoutAccess", read=_P.DASHBOARD_READ, write=_P.LAB_OPERATIONS_MANAGE)
]
DCIM_TOPOLOGY_ACCESS: PermissionClasses = [
    HasAPIKeyAccess | LabsAccessPolicy.of("DcimTopologyAccess", read=_P.DASHBOARD_READ, write=_P.LAB_OPERATIONS_MANAGE)
]
BUILDING_ACCESS: PermissionClasses = [
    HasAPIKeyAccess
    | LabsAccessPolicy.of("BuildingAccess", read=_P.LAB_OPERATIONS_MANAGE, write=_P.REFERENCE_DATA_IMPORT)
]
DASHBOARD_ACCESS: PermissionClasses = [
    HasAPIKeyAccess | LabsAccessPolicy.of("DashboardAccess", read=_P.DASHBOARD_READ, write=None)
]
BENCH_FAVORITE_ACCESS: PermissionClasses = [
    HasAPIKeyAccess | LabsAccessPolicy.of("BenchFavoriteAccess", read=_P.DASHBOARD_READ, write=_P.DASHBOARD_READ)
]
LEADERBOARD_ACCESS: PermissionClasses = [
    HasAPIKeyAccess | LabsAccessPolicy.of("LeaderboardAccess", read=_P.LEADERBOARD_READ, write=None)
]
BENCH_BOOKING_ACCESS: PermissionClasses = [
    HasAPIKeyAccess
    | LabsAccessPolicy.of("BenchBookingAccess", read=_P.BENCH_BOOKING_MANAGE_OWN, write=_P.BENCH_BOOKING_MANAGE_OWN)
]
BENCH_BOOKING_DECISION_ACCESS: PermissionClasses = [
    LabsAccessPolicy.of("BenchBookingDecisionAccess", read=_P.BENCH_BOOKING_MANAGE_OWN, write=_P.BENCH_BOOKING_APPROVE)
]
KEY_BOOKING_ACCESS: PermissionClasses = [
    LabsAccessPolicy.of("KeyBookingAccess", read=_P.KEY_BOOKING_MANAGE_OWN, write=_P.KEY_BOOKING_MANAGE_OWN)
]
KEY_INVENTORY_ACCESS: PermissionClasses = [
    LabsAccessPolicy.of("KeyInventoryAccess", read=_P.KEY_BOOKING_MANAGE_OWN, write=_P.LAB_OPERATIONS_MANAGE)
]
KEY_OPERATIONS_ACCESS: PermissionClasses = [
    LabsAccessPolicy.of("KeyOperationsAccess", read=_P.LAB_OPERATIONS_MANAGE, write=_P.LAB_OPERATIONS_MANAGE)
]
FINANCE_ACCESS: PermissionClasses = [
    HasAPIKeyAccess | LabsAccessPolicy.of("FinanceAccess", read=_P.FINANCE_MANAGE, write=_P.FINANCE_MANAGE)
]
PROCUREMENT_ACCESS: PermissionClasses = [
    HasAPIKeyAccess
    | LabsAccessPolicy.of("ProcurementRequestAccess", read=_P.PROCUREMENT_REQUEST, write=_P.PROCUREMENT_REQUEST)
    | LabsAccessPolicy.of("ProcurementReceiveAccess", read=_P.PROCUREMENT_RECEIVE, write=_P.PROCUREMENT_RECEIVE)
    | LabsAccessPolicy.of("ProcurementAuditAccess", read=_P.PROCUREMENT_VIEW_ALL, write=None)
]
REQUISITION_CREATE_ACCESS: PermissionClasses = [
    HasAPIKeyAccess
    | LabsAccessPolicy.of("ProcurementRequestAccess", read=_P.PROCUREMENT_REQUEST, write=_P.PROCUREMENT_REQUEST)
    # Receivers may raise internal transfers (checked per channel by ``create_requisition``).
    | LabsAccessPolicy.of(
        "RequisitionRegisterReceiveAccess", read=_P.PROCUREMENT_RECEIVE, write=_P.PROCUREMENT_RECEIVE
    )
    | LabsAccessPolicy.of("ProcurementAuditAccess", read=_P.PROCUREMENT_VIEW_ALL, write=None)
]
MONITORING_EVENT_ACCESS: PermissionClasses = [
    HasAPIKeyAccess | LabsAccessPolicy.of("MonitoringEventAccess", read=_P.LAB_OPERATIONS_MANAGE, write=None)
]
ORGANIZATION_ACCESS: PermissionClasses = [
    HasAPIKeyAccess
    | LabsAccessPolicy.of("OrganizationAccess", read=_P.ORGANIZATION_READ, write=_P.LAB_OPERATIONS_MANAGE)
]
FIVE_S_AUDIT_ACCESS: PermissionClasses = [
    LabsAccessPolicy.of("FiveSAuditAccess", read=_P.DASHBOARD_READ, write=_P.DASHBOARD_READ)
]
WORKBOOK_IMPORT_ACCESS: PermissionClasses = [
    LabsAccessPolicy.of("WorkbookImportAccess", read=_P.WORKBOOK_IMPORT, write=_P.WORKBOOK_IMPORT)
]


def can_import_lab_reference_data(actor: Any) -> bool:
    """Write rule for Labs reference data (lab projects; bench, location and license catalogs)."""
    return has_permission(actor, LabsPermission.REFERENCE_DATA_IMPORT)


__all__ = [
    "BENCH_BOOKING_ACCESS",
    "BENCH_BOOKING_DECISION_ACCESS",
    "BENCH_FAVORITE_ACCESS",
    "BENCH_LAYOUT_ACCESS",
    "BUILDING_ACCESS",
    "DASHBOARD_ACCESS",
    "DCIM_TOPOLOGY_ACCESS",
    "FINANCE_ACCESS",
    "FIVE_S_AUDIT_ACCESS",
    "KEY_BOOKING_ACCESS",
    "KEY_INVENTORY_ACCESS",
    "KEY_OPERATIONS_ACCESS",
    "LAB_OPERATIONS_ACCESS",
    "LEADERBOARD_ACCESS",
    "MONITORING_EVENT_ACCESS",
    "ORGANIZATION_ACCESS",
    "PROCUREMENT_ACCESS",
    "REQUISITION_CREATE_ACCESS",
    "STATION_STORAGE_LAYOUT_ACCESS",
    "WORKBOOK_IMPORT_ACCESS",
    "can_import_lab_reference_data",
]
