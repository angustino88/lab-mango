# Design: Department scope within a workspace

- Tier: T2 (authorization, cross-feature). Status: **Implemented, enforcement off by default** (`LABS_DEPARTMENT_SCOPE_ENFORCED = False`);
  owner took the proposed defaults for Q1 to Q6. Rollout steps 3 to 5 remain. See section 8 for what was built
  and where it differs from section 4. Date: 2026-12-14.
- Revises: [role-based access redesign](role-based-access-redesign.md) §8, [user roles and URS
  sync](user-roles-and-urs-sync.md) "Alternative role models" (model D), [user authentication
  hardening](user-authentication-hardening.md) H6, M12 and M14 (wording), [routing sync](../agent-platform/routing-sync.md)
  C1 and CNS-6 (wording, already changed).
- Builds on: [equipment management redesign](equipment-management-redesign.md) OD9, OD11 and its
  "Authorization and threat notes"; [equipment booking](equipment-booking.md) OD6; [stock items](stock-items.md) Q4.

Statements marked **Evidence** were read from the repository on the date above; nothing was executed.
Everything else is **Proposed**.

## 1. What changed

Earlier designs assumed **one backend per department**. Owner correction (2026-12-14): a backend serves a
**workspace**, and **one workspace can hold several departments**. The Router, the routing spec and the
frontend now say "workspace" (Router `c6064ba`, frontend `d25757b`, this repository `23ad280`).

Two things follow:

1. Isolation **between workspaces** is unchanged: separate backends, databases, secrets, roles and
   cookies. Only the word changes in the documents that describe it.
2. Isolation **between departments inside one workspace** does not exist today. Several decisions
   skipped it because "each department has its own backend". That premise no longer holds.

## 2. Premises that no longer hold

| Where | Statement | Status after this change |
|---|---|---|
| [Role-based access redesign](role-based-access-redesign.md) §8 "Not in scope" | "per-room or per-department scoping (each department has its own backend)" | Reason is false. Per-department scope is **needed** where a workspace has more than one department (section 4) |
| [User roles and URS sync](user-roles-and-urs-sync.md), model D | "Scoped roles (ABAC) … Not needed: each department has its own backend" | Reason is false. A narrow form of D (department scope for operators only) is proposed in section 4 |
| [User roles and URS sync](user-roles-and-urs-sync.md), "What already holds" | "Each department backend has its own roles and groups" | Still true per **workspace** backend. Wording only |
| [User authentication hardening](user-authentication-hardening.md) H6, M12 | "department backends", `dept_a`/`dept_b` | Still true per **workspace** backend. Wording only |
| [User authentication hardening](user-authentication-hardening.md) M14 | "users can belong to several departments and … the user chooses" | Split: several **workspaces** → the user chooses at sign-in (Router `ROUTING_USER_BACKEND_CHOICE`, done). Several **departments in one workspace** → no choice needed; one session sees all of them, as section 4 scopes |
| [Equipment management redesign](equipment-management-redesign.md) OD9, OD11 | Coordinators scoped per department; administrators assign them | **Unchanged and now required**, not a later nice-to-have. This document gives it a cross-feature shape |

## 3. Current state

- **Evidence:** `labs.Department` and `labs.Group` (a subdivision of a department) exist
  (`core/labs/models/resource/base/resource.py:14`, `:23`). Every `ResourceModel` (benches, equipment,
  licenses, rooms, stations) has an optional `department` and `group`; `clean()` fills the department
  from the group and rejects a mismatch (`labs-model-architecture.md:81-82`).
- **Evidence:** Labs roles are global within the backend: a user's roles are the `labs_role` values of
  their URS groups (`core/users/access.py:51-80`, `core/users/models/urs_group.py:20`). No role or
  permission names a department.
- **Evidence:** `User.department` is free text (`core/users/models/user.py:42`), not a reference to
  `labs.Department`.
- **Consequence:** in a workspace with departments A and B, a Lab Coordinator of A can change B's
  equipment and approve B's bookings (`lab_operations.manage`), and read and record B's costs
  (`finance.manage`); both are held by every coordinator, per the [access matrix](../architecture/access-matrix.md). Members see every department's resources, which is
  intended (reads stay open, section 4).

## 4. Proposal

### 4.1 Rules

| # | Rule |
|---|---|
| DS1 | **Workspace** is the outer boundary (one backend). Nothing crosses it; unchanged. |
| DS2 | **Department scope applies to operator writes only.** A Lab Coordinator may write a resource, decide a booking or record a cost only for the departments they are assigned to. |
| DS3 | **Lab Administrators stay workspace-wide.** They assign coordinators (OD11), write catalog data (OD12) and handle resources with no department. |
| DS4 | **Reads are not scoped** for any role: members book across departments, and lists, analytics and the dashboard show the whole workspace, filterable by department. (Finance reads: owner question Q2.) |
| DS5 | Scope comes from an **explicit assignment** (coordinator → department, many-to-many, administrators only), never from `User.department` text or from a URS group name. |
| DS6 | **No assignment means no scoped writes.** A coordinator with no department assigned holds the role but can write nothing department-owned (deny by default). |
| DS7 | A resource with **no department** is writable by administrators only (from OD9). Backfill before enforcing. |
| DS8 | **Moving** a resource between departments needs rights on both, or an administrator. |
| DS9 | A **booking** is decided by a coordinator of the booked resource's department, whoever the requester is (equipment booking OD6; same for benches). |
| DS10 | A workspace with **one department** behaves as today once its coordinators are assigned to it. A setting makes that automatic (Q3). |

### 4.2 Shape in the code

The three layers of the [role-based access redesign](role-based-access-redesign.md) stay as they are:
role (who), permission (what), check (where). Department scope is a fourth input to the check, not a new
role or permission:

- **Model:** `users.DepartmentAssignment(user, department)`, unique pair, written in Django admin and a
  later admin API by Lab Administrators only, audited like role changes (S6).
- **Query:** `core.users.access.department_scope(user) -> DepartmentScope`, where `DepartmentScope` is
  `ALL` (administrator or superuser) or a frozen set of department ids. Cached per request like
  `effective_labs_roles`, invalidated with the same namespace.
- **Check:** the existing `require_permission(user, perm)` (`core/users/access.py:94`) gains a
  `department=` argument. It keeps the permission check and adds `department in scope` when the permission is in `DEPARTMENT_SCOPED` (a set
  in `core/users/permissions.py`, shown as a column in the generated access matrix).
- **Lists for writing:** `scope_queryset(qs, user)` for pickers and bulk actions, so a coordinator is
  never offered something they cannot change.
- **API:** `GET /api/users/me` adds `effective_departments: {has_all_departments, is_enforced, departments: [{id, name}]}`
  (an object, not `"all" | [...]`, to keep one type and the NAM-2 boolean prefixes), so the frontend hides
  actions it would refuse. The server still decides.
- **Refusal:** `403` with a `details` item `{"code": "department_scope", "message": ...}` in the standard
  error envelope ([API contracts](../api/contracts.md)); the message names no other department.

Permissions proposed for `DEPARTMENT_SCOPED` (final list from the access matrix during implementation):
resource writes (benches, equipment, licenses, rooms, stations, stock), downtime, hand-over and return,
booking decisions, resource audit decisions, procurement and expense records that carry a department.
Not scoped: catalog data (OD12, administrators), user groups (administrators), telemetry approval of
agents (an agent is not owned by a department today: Q4).

### 4.3 What does not change

- Routing: the Router routes users to a **workspace**; departments are invisible to it.
  `ROUTING_USER_BACKEND_CHOICE` is only for users in several workspaces.
- Sign-in and tokens: one session per workspace covers all of its departments.
- Workspace isolation items H6, M12 and the cookie scoping in [user authentication
  hardening](user-authentication-hardening.md).

## 5. Rollout

1. Add `DepartmentAssignment`, `department_scope` and `effective_departments`, with enforcement **off**
   (`LABS_DEPARTMENT_SCOPE_ENFORCED = False`). Log what would be refused (`department_scope_would_deny`).
2. Backfill: department on every resource (DS7); assignments for every coordinator. A management command
   lists resources with no department and coordinators with no assignment; a system check warns while
   any exist with enforcement on.
3. Frontend: department filter on lists, hide refused actions, show the coordinator's departments in the
   account menu.
4. Turn enforcement on per workspace after the "would deny" log is clean for a week.
5. Update the access matrix generator, the role-based access redesign §8, user roles model D, and the
   equipment and booking proposals to point here.

## 6. Tests

- Access policy: every `DEPARTMENT_SCOPED` permission × {admin, coordinator in scope, coordinator out of
  scope, coordinator with no assignment, member, API key} × {resource with department, without}.
- Move between departments (DS8); booking decided by the right department's coordinator (DS9).
- Caching: an assignment change applies on the next request; superusers are `ALL`.
- Architecture test: no feature reads `DepartmentAssignment` directly (only `core.users.access`).
- Enforcement off: nothing is refused, "would deny" is logged.

## 7. Questions for the owner

| # | Question | Proposed default |
|---|---|---|
| Q1 | Confirm DS2 to DS4: scope operator **writes** only, reads stay workspace-wide? | Yes |
| Q2 | Finance reads (expenses, procurement, finance analytics): workspace-wide for coordinators, or only their departments? | Their departments; administrators see all |
| Q3 | In a workspace with one department, assign coordinators automatically (DS10)? | Yes, by setting, off when a second department is added |
| Q4 | Do agents and telemetry belong to a department (through their bench or station)? | Yes, through the bench's or station's department; decide before telemetry approval is scoped |
| Q5 | Should URS groups carry the department (one URS group per department and role) instead of an admin-edited assignment? | No: URS has no department data today; keep DS5, revisit if URS adds it |
| Q6 | Replace free-text `User.department` with a reference, or drop it? | Keep as display text from the directory; never used for access |

## 8. Implementation (2026-12-14)

Owner decision: the proposed defaults for Q1 to Q6. **Evidence** below was read from the change and its tests.

| Piece | Where |
|---|---|
| Assignment model, audit events `department_assigned` / `department_unassigned` | `core/users/models/department_assignment.py`, `core/users/models/role_audit.py`, migration `users/0002` |
| Admin screen (Lab Administrators, `department.assign`; add and remove, no edit) | `core/users/admin.py` `DepartmentAssignmentAdmin`, "People and access" section |
| Scope query and checks | `core/users/access.py`: `department_scope`, `has_permission(..., department=)`, `require_permission(..., department=)`, `require_department_access`, `scope_queryset`, `scoped_department_ids`, `effective_departments` |
| Scoped permissions | `DEPARTMENT_SCOPED` in `core/users/permissions.py`: `lab_operations.manage`, `bench_booking.manage_any`, `bench_booking.approve`, `finance.manage`, `agent.manage`; "Department scoped" column in the [access matrix](../architecture/access-matrix.md) |
| Labs helpers | `core/labs/features/base/department_scope.py` (`require_resource_write`, `require_department_write`, `limit_to_departments_of_resources`) |
| Settings | `LABS_DEPARTMENT_SCOPE_ENFORCED` (default off: only logs `department_scope_would_deny`), `LABS_DEPARTMENT_SCOPE_SINGLE_DEPARTMENT` (default on, Q3) |
| Readiness | `manage.py department_scope_report [--check]`; system checks `labs.W101` (resources with no department) and `labs.W102` (coordinators with no assignment) while enforcement is on |
| Tests | `core/users/tests/test_department_scope.py`, `core/labs/tests/test_department_scope.py` |

Enforced writes: benches, rooms, stations and their slots, equipment (create, update, state, loans,
reservations, assign, place, hardware ids, delete), licenses (inventory, status, assignment to equipment),
resource images, downtime windows, resource audits, bench booking changes by others and approval decisions,
expense records and payments, purchase-to-resource links, and agent enrollment grants and state changes
(through the computer's equipment department, Q4).

Bookings carry `department` (the booked bench's, its own else its group's) so the frontend can hide approval
and edit actions that the server would refuse.

Who is scoped: only signed-in users who hold the permission. API keys and system actors keep their
endpoint-level check. Refusal is `403` code `department_scope`.

### Differences from section 4, and what is left

- **`book_during_downtime` is not scoped.** It is checked once for a set of resources, not per department.
- **Finance (Q2), partly.** Expense lists, room expenses, payments and the financial report are limited to the
  coordinator's departments. Purchases and the combined finance analytics stay workspace-wide, because a
  purchase has no department; only its link to a resource is checked.
- **Stock items** are not scoped: they carry no department yet ([stock items](stock-items.md) Q4).
- **Equipment on another department's bench:** only the equipment's own department is checked.
- **Write pickers** do not use `scope_queryset` yet; a coordinator can still be offered a resource they then
  cannot change (the server refuses).
- **Not built:** the architecture test that only `core.users.access` reads `DepartmentAssignment` (true today
  outside admin and tests), the admin API for assignments, and rollout steps 3 (frontend) to 5 (other docs).
