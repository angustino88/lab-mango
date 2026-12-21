# Feature Specification: Resource Auditing & Scoped Audit Sessions (`core/labs/features/resource_audit`)

## 1. Domain Overview & Purpose

The Resource Audit feature manages physical and logical inventory inspections across all five lab resource types (`equipment`, `bench`, `station`, `room`, `license`), supporting both:
- **Scoped & Hierarchical Audit Sessions** (`AuditSession` + point-in-time `AuditSessionItem` snapshots) covering container subtrees (`Building` → `Room` → `Station` → `Bench` → active `Equipment` → active `License`), composable taxonomy/organization filters (`Category`, `Kind`, `BenchGroup`, `LicenseCategory`, `Department`, `Group`, `Owner`), custom selected resource lists (exact or multi-container expanded), and follow-up sessions targeting prior `MISSING` / `FAIL` items.
- **Ad-hoc Single-Resource Audits** (`ResourceAudit`) by immutable resource `uid`, with `Idempotency-Key` replay safety.

## 2. Data Models & Database Invariants

### 2.1 `core.labs.models.AuditSession`
- **Status state machine (`AuditSessionStatus`):** `in_progress` → `completed` | `cancelled` (`ensure_audit_session_transition`). Completely separate from resource lifecycle, downtime condition, booking, and placement state machines.
- **Scope (`AuditScopeKind`):** `container`, `filter`, `custom`, `all`.
- **Container roots:** at most one of `root_building`, `root_room`, `root_station`, `root_bench` (`audit_session_at_most_one_root`, `audit_session_container_requires_root`), plus `include_descendants` (default `True`) and `include_licenses` (default `True`).
- **Composable filters:** `resource_types`, `department`, `group`, `owner`, `equipment_category`, `equipment_kind`, `bench_group`, `license_category`, `include_inactive` (default `False`), optional `source_session`.
- **Idempotency:** `audit_session_idempotency_uniq` on `(started_by, idempotency_key)` where `idempotency_key IS NOT NULL`.

### 2.2 `core.labs.models.AuditSessionItem`
- Immutable snapshot of each expected item (`membership = expected`, `status = pending` → `pass` | `fail` | `missing` | `not_assessed`) or out-of-scope misplaced item (`membership = unexpected`, cannot be `pending` or `missing`).
- Stores `expected_parent_uid` for hierarchy tree rendering, `expected_sku`, `expected_name`, `expected_serial_number`, `expected_location_path`, `expected_category`, `expected_department`, `expected_group`.
- Constraint `audit_session_item_resource_uniq` enforces one row per `(session, resource_uid)`.

### 2.3 `core.labs.models.ResourceAudit`
- **Result vocabulary (`ResourceAudit.Result`):** `PASS`, `FAIL`, `MISSING`, `NOT_ASSESSED` (`resource_audit_result_valid`).
- Keyed by `(resource_content_type, resource_object_id)` plus indexed `resource_uid` (`resource_audit_uid_latest_idx`), optional `session` (`SET_NULL`), and per-auditor `Idempotency-Key` uniqueness (`resource_audit_idempotency_uniq`).
- Recording any audit result (including `MISSING` or `FAIL`) never mutates resource lifecycle state, condition, placement, or bookings.

## 3. API Endpoints & Transport Contracts

All endpoints live under `/api/labs/` (slashless), require `LAB_OPERATIONS_ACCESS` (`lab_operations.manage`), and accept Microsoft Entra delegated access tokens (`ENTRA_API_AUDIT_SCOPE`) alongside Lab Mango JWTs on scanner & session routes.

| Method & Path | View Class | Contract |
|---|---|---|
| `GET /api/labs/audit-catalog` | `AuditCatalogAPIView` | Cursor-paged offline catalog v2 (`changed_at_gte` = change time at or after, included; `page_size` max 1000; or `cursor` alone). Projects `category`, `kind`, `department`, `group`, `owner`, active placement `hierarchy`, `last_audit`, and equipment `log_label` (empty for other types) so scanners can resolve LOG-label stickers offline. Never returns `License.identifier`. |
| `GET /api/labs/audit-sessions/preview` | `AuditSessionPreviewAPIView` | Dry-run scope count by resource type, sample items, cap flag (max 5,000), and overlapping `in_progress` sessions. |
| `GET / POST /api/labs/audit-sessions` | `AuditSessionListCreateAPIView` | List sessions with live SQL counts, or create & snapshot a new session (optional `Idempotency-Key`). |
| `GET / PATCH /api/labs/audit-sessions/{session_id}` | `AuditSessionDetailAPIView` | Retrieve session summary or edit `title` / `notes` while `in_progress`. |
| `GET /api/labs/audit-sessions/{session_id}/summary` | `AuditSessionSummaryAPIView` | Live counts and per-resource-type breakdown. |
| `GET /api/labs/audit-sessions/{session_id}/items` | `AuditSessionItemListAPIView` | Paginated items in hierarchy order, filterable by `membership`, `status`, `resource_type`, `parent_uid`, `q`. |
| `POST /api/labs/audit-sessions/{session_id}/scans` | `AuditSessionScanCreateAPIView` | Idempotent scan write (`Idempotency-Key`). Locks session, writes `ResourceAudit`, updates expected item or records `unexpected` finding, returns `{audit, item, summary}`. Rejects closed sessions with `409 audit_session_closed`. |
| `POST /api/labs/audit-sessions/{session_id}/actions/complete` | `AuditSessionCompleteActionAPIView` | Locks session, transitions all remaining `pending` expected items to `missing`, writes `ResourceAudit(MISSING)` plus a `ResourceChangeLog` entry for each, sets `status = completed`. Idempotent if already completed. |
| `POST /api/labs/audit-sessions/{session_id}/actions/cancel` | `AuditSessionCancelActionAPIView` | Locks session and sets `status = cancelled`; preserves all recorded `ResourceAudit` rows. |
| `GET / POST /api/labs/resources/uid/{uid}/audits` | `ResourceAuditByUidView` | Ad-hoc single-resource audit history & idempotent create (`session=None`). |
| `GET /api/labs/audits` | `AllResourceAuditListAPIView` | Global audit log filterable by `resource_type`, `result`, `auditor_id`, `session_id`, `audited_at_gte` (included), `audited_at_lt` (excluded), `q`. |
| `GET / PATCH / DELETE /api/labs/audits/{audit_id}` | `ResourceAuditDetailAPIView` | Retrieve, edit, or delete an audit record (`409` if belonging to a closed session; updates `AuditSessionItem` when `in_progress`). |

## 4. Concurrency & Query Performance

- **Lock ordering:** Always acquire `AuditSession` (`select_for_update()`) before `AuditSessionItem` (ordered by `pk`). Advisory xact locks serialize concurrent `Idempotency-Key` retries.
- **Query budgets:** Catalog v2 uses 1 query per resource type (`FilteredRelation` on active `EquipmentAssignment`, `Subquery` on `resource_audit_uid_latest_idx`). Session list/detail/items each execute in constant `O(1)` queries regardless of row count.
