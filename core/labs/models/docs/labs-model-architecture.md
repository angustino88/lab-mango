# Labs model architecture

## Device connection monitoring

`DeviceObservationCursor` is unique per computing equipment/collector and tracks enrollment
generation, positive sequence, lifecycle validity and the collection/receipt time of
the last applied batch (the freshness evidence). `DeviceObservationBatch` retains
canonical content hash, receipt time and original outcome for the receipt retention
window, with unique computing/generation/batch and computing/generation/collector/sequence
constraints.
`DeviceConnection` is unique per computing/collector/observation key and stores
observed state, nullable inventory/interface matches and timestamps. Check
constraints enforce state/match enums and positive sequences. These concrete models
have no inheritance. Computing-equipment relationships use PROTECT; the derived equipment and
interface matches use SET NULL so inventory deletes are never blocked by history.
`ExpectedDevice` (time- and user-stamped) records equipment a coordinator expects on one
computing unit, unique per pair (`expected_device_unique`) and never the unit itself
(`expected_device_not_self`); it protects the computing unit and cascades with the equipment.
Their feature owner is Monitoring; see its
[connection contract](../../features/monitoring/docs/device-connections.md) for
transactions, freshness, additive migrations and rollback. Existing `MonitoringEvent`
retains the immutable snapshot evidence. The added Equipment serial index supports
batch identity lookup without imposing serial uniqueness.

> Status: Existing inventory coverage check is dated 2026-10-15; routing section additions were checked against source on 2026-11-07 · Authoritative owner: `core.labs` model packages

## Responsibility

Labs models persist physical resources and their operational relationships: locations, benches, equipment, licenses, bookings, procurement, expenses, audit history, analytics, monitoring, and remote-session activity. The model package is the authoritative source for exact fields, constraints, and deletion behavior; this document records the domain shape and material integrity properties.

Keep these concepts separate: a resource's soft-delete/lifecycle state, its status history, booking workflow, equipment/license assignment intervals, and live computing activity are not interchangeable. Requisition/expense/license agreement amounts also differ from actual transaction/payment records.

**Scope limits:** applied production schema, migration/deployment parity, production query plans, and all external readers/writers are not verified. This worktree contains Labs migrations `0001` through `0011`; migrations `0008`–`0011` are local and their deployment status is unverified. This document makes no claim that they match any deployed schema or establish production constraint coverage.

## Relationships

```mermaid
erDiagram
  DEPARTMENT o|--o{ GROUP : contains
  DEPARTMENT o|--o{ RESOURCE : owns
  GROUP o|--o{ RESOURCE : owns
  USER o|--o{ RESOURCE : owns
  COUNTRY o|--o{ ROOM : locates
  CITY o|--o{ ROOM : locates
  BUILDING o|--o{ ROOM : contains
  ROOM ||--o{ ROOM_SLOT : defines
  ROOM o|--o{ STATION : contains
  ROOM_SLOT o|--o{ STATION : placement
  STATION ||--o{ STATION_SLOT : defines
  STATION_SLOT o|--o| BENCH : placement
  BENCH ||--o{ EQUIPMENT_ASSIGNMENT : receives
  EQUIPMENT ||--o{ EQUIPMENT_ASSIGNMENT : assigned
  EQUIPMENT ||--o{ EQUIPMENT_BOOKING : reserved
  BENCH ||--o{ BENCH_BOOKING : reserved
  LAB_PROJECT o|--o{ BOOKING : groups
  LICENSE ||--o{ LICENSE_ASSIGNMENT : assigned
  EQUIPMENT ||--o{ LICENSE_ASSIGNMENT : licensed
  LICENSE ||--o{ LICENSE_AGREEMENT : covered_by
  LICENSE_AGREEMENT ||--o{ LICENSE_PAYMENT : paid_by
  REQUISITION ||--o{ REQUISITION_ITEM : contains
  REQUISITION_ITEM ||--o{ REQUISITION_ITEM_RESOURCE : allocates
  REQUISITION ||--o{ REQUISITION_TRANSACTION : records
  EXPENSE ||--o{ EXPENSE_PAYMENT : paid_by
  EQUIPMENT ||--o| COMPUTING_PROFILE : computing
  EQUIPMENT ||--o| COMPUTING_ACTIVITY : reports
  EQUIPMENT ||--o{ MONITORING_EVENT : emits
  EQUIPMENT o|--o{ LAB_SESSION_LOG : records
```

Equipment is one table for every category (redesign step 6). `COMPUTING_PROFILE` is one-to-one with `EQUIPMENT` and uses the equipment id as its primary key; it exists for units of a `monitored` category. The diagram omits abstract bases and non-relational identifiers. `RESOURCE` and `BOOKING` are abstract concepts, while requisition allocations use generic content-type links; these are not ordinary FK-backed relationships. Analytics frequently retains identifiers rather than foreign keys. The optional one-to-one `STATION_SLOT`–`BENCH` relationship is modeled as one slot having zero or one bench and one bench having zero or one slot. See each section below for actual relation behavior.

## Models

### Shared resource identity and model bases

**Models:** `Department`, `Group`; abstract `ResourceModel`, `ResourceStatusRecordModel`, `AgentReportedModel`, and `PhysicalLocationNode`.

- `ResourceModel` contributes a unique UUID `uid`, SKU, name, optional group and owner, remark, image, timestamps, and soft-delete behavior to concrete resources. Active SKU uniqueness is a conditional constraint inherited by concrete resource models.
- The default and all-object managers distinguish normal and soft-deleted rows; consult the soft-delete mixin for exact manager behavior.
- `ResourceStatusRecordModel` provides status and metadata fields to status-history models. `AgentReportedModel` provides agent/event identity and report timestamp fields; idempotency depends on concrete model constraints.
- `Group` (formerly `ResourceGroup`) is a formal subdivision of a department (e.g. EDS1 in EDS); `Group.department` is optional. `Group.name` is unique across all departments; deleting a group referenced by a resource is protected. It is not `auth.Group`.
- A resource's `group` must belong to its `department`; `ResourceModel.clean()` fills an empty department from the group and rejects a mismatch (Python only, not a database constraint).
- Benches also have `bench_group` (`BenchGroup`): what the bench is for, independent of the owning group.

### Locations and physical placement

**Models:** `Country`, `City`, `Building`, `Room`, `RoomSlot`, `RoomObservation`, `RoomStatusRecord`, `StationType`, `Station`, `StationSlot`, `StationStatusRecord`. `PhysicalLocationNode` is abstract. `ResourceLifecycleStatus`, `ResourceAccessPolicy`, `ResourceCondition`, `ResourceActivityStatus`, and `ResourceAvailability` are choices, not models.

- `Building` optionally has WGS 84 `latitude` and `longitude` and an IANA `timezone`. `building_coordinates_valid` allows both coordinates in range or neither.
- Geography records are protected references from `Room`. A room owns its room slots; slots cascade when the room is deleted. `RoomObservation` and `RoomStatusRecord` are protected child histories.
- A station can reference a room and optionally a room slot; its type is protected. The station's room-slot FK is set null if the slot is deleted. `StationSlot` belongs to a station; compatible bench types are many-to-many. Station status history protects its station. `Station.storage_layout_version` tracks optimistic concurrency for interactive 3D cabinet/shelf equipment layouts.
- Database constraints cover paired positive room layout dimensions, positive room dimensions, uniqueness of a station's non-null room slot, and the room/station slot coordinate/code constraints defined in the relevant models. The station's room/slot parent match is checked in `clean()`, not represented as a simple database constraint.
- Room/station operational-status strings, resource soft deletion, and status-history choices are distinct fields/concepts. Status records are indexed for latest-by-parent access.

### Benches

**Models:** `Bench`, `BenchGroup`, `BenchType`, `BenchFavorite`, `BenchSetupTemplate`, `BenchSetupTemplateItem`, `BenchSetupTemplateConnection`.

- `Bench` is a resource with optional protected group/type and setup-location station/slot references; it does not inherit the physical-location hierarchy. Its station-slot FK is one-to-one and protected. Placement/capacity compatibility rules are checked in model/feature validation and application commands.
- `surface_width_mm` and `surface_depth_mm` are a nullable pair (100–10000 mm). A missing pair uses the docked slot dimensions when available, otherwise the default work surface. A bench has zero to four shelves and a `layout_version` for changes to saved device positions.
- The initial Labs migration creates the bench and assignment layout fields and installs their validated checks on a fresh database, following ADR 010.
- `BenchGroup` and `BenchType` have unique names. `BenchFavorite` joins a user and bench, uniquely per pair, cascading when either parent is removed.
- `Bench.setup_template` (optional, `SET_NULL`) names the set-up the bench is meant to follow. `BenchSetupTemplateConnection` joins two different lines of one template with a type, uniquely per pair and type; it goes with its lines (`CASCADE`). Design: `core/labs/features/equipment/docs/connections.md`.
- Feature commands use row locking for contested placement operations; this is application behavior, not a general property of the model.

### Equipment, categories, and assignments

**Models:** `Equipment`, `EquipmentEvent`, `EquipmentAssignment`, `EquipmentConnection`, `ComputingProfile`; references `EquipmentCategory`, `EquipmentKind`, `EquipmentType`, `EquipmentManufacturer`, `EquipmentProductModel`; no category subtypes (step 6: typed columns on `Equipment`, capability flags on `EquipmentCategory`); related reference models `TechnicalUser`, `EquipmentInterface`, `DisplayResolution`, `DisplaySize`, `Material`, `NetworkingProtocol`, `SampleCharacteristic`, `SampleCustomer`.

- `Equipment` extends resource identity and references a required kind plus optional type, manufacturer, and product model. Validation aligns type and kind. Concrete category models add category-specific fields and relationships.
- `ProductModelSpecification` holds one `value` per product model and `SpecificationDefinition` (unique pair). Its
  `value_number` is a stored PostgreSQL generated column: the value cast to `numeric(38, 12)` when it is a plain decimal
  (optional sign, point or comma, at most 24 integer digits), else null. No code writes it, so it cannot drift from
  `value`. Indexed with `definition` for `POST /api/labs/equipment/actions/match` (migration `labs.0007`).
- An active bench assignment can store the device centre (`layout_x_mm`, `layout_y_mm`), surface level and clockwise rotation. An active non-rack station placement can store a `storage_compartment` ID (drawer, shelf, locker, or tray) and optional compartment-local `layout_x_mm`, `layout_y_mm`, and `layout_rotation_deg` (`layout_level` remains null). Database checks enforce `equipment_placement_storage_not_rack` (storage compartments are mutually exclusive with rack-U mounts), complete geometry, ranges, and active target membership. Closing the placement clears coordinates and rotation in one write while preserving historical `storage_compartment`.
- `EquipmentAssignment` connects equipment to a bench over an interval. Both FKs are protected. A conditional unique constraint permits at most one active bench assignment per equipment; a check enforces `unassigned_at >= assigned_at` when ended. There is no reciprocal active-capacity constraint per bench in this model.
- `EquipmentConnection` records a cable, lead or radio link from a `source` to a `target` unit (both protected) over an interval, with a type and optional ports, label and note. Checks: the units differ, the type is known, an end reason is set exactly when it has ended, the end is not before the start. A conditional unique constraint permits one active connection per units, type and ports. It stores no bench; commands end it when either unit leaves its place. Design: `core/labs/features/equipment/docs/connections.md`.
- `calibration_required` turns calibration on; `calibration_interval_months` (null, or 1 to 120; in `labs.0001_initial`) says how often. Null means calibration when needed. Checks `equipment_calibration_interval_range` and `equipment_calibration_interval_requires_calibration` (an interval only while calibration is required). History and due dates stay in `ResourceServiceRecord` (kind `calibration`); the interval only proposes the next due date (design `docs/proposals/equipment-calibration-setup.md`).
- Equipment lifecycle/status history, bench assignment, and equipment booking are distinct. Consult category model source for exact fields and deletion semantics.

### Licenses and assignments

**Models:** `LicenseProduct`, `LicenseVendor`, `LicenseType`, `LicenseCategory`, `LicenseRestriction`, `License`, `LicenseStatusRecord`, `LicenseAssignment`. `LicenseStatus` is a choices enum.

- `License` extends resource identity. Product, vendor, type, category, and optional restriction relations are protected. Status history protects its license.
- `LicenseAssignment` links a license and equipment; both are protected. A conditional unique constraint prevents a duplicate active license/equipment pair, and a check validates the interval. The constraint does not limit a license to one equipment globally.

### Bookings and projects

**Models:** abstract `Booking`; concrete `BenchBooking`, `EquipmentBooking`; `BenchBookingDecisionReceipt`; `BenchBookingWriteReceipt`; `LabProject`. `BookingStatus` and `BookingApprovalStatus` are choices.

- Concrete bookings point to a bench or equipment and inherit booking code, start/end, workflow and approval status, project, approver, and reason fields. Project and approver deletion sets the reference null. A database check enforces end after start.
- `Booking.is_reserving` combines booking and approval states. Booking status is separate from resource lifecycle and live activity.
- `BenchBookingDecisionReceipt` retains a successful coordinator/admin decision response for 24 hours to replay a matching
  idempotent request. It protects actor and booking references, uniquely scopes actor + booking + operation + UUID key,
  stores a request fingerprint and JSON response, and indexes expiry. The decision command removes expired receipts within
  its transaction before key lookup; this also permits expired keys to be reused. Receipt rows are operational replay
  records, not approval history; booking approval fields remain the decision state.
- `BenchBookingWriteReceipt` retains the first successful response of a bench booking create, update or cancel sent with
  an `Idempotency-Key`, for 24 hours. It protects actor and booking references, uniquely scopes actor + UUID key (one key
  per user across operations), checks the operation and a success status, and stores the operation, a request
  fingerprint (operation, target booking, validated input) and the JSON envelope. A transaction-scoped advisory lock on
  actor + key serializes same-key requests; the write and its receipt commit together, so a failed write leaves no
  receipt. Expired receipts of the same actor and key are removed before lookup. No job purges other expired rows yet.
- Verified (grep 2026-10-15): no `ExclusionConstraint` or `btree_gist` usage exists under `core/labs/`. Bench and equipment reservations have no database overlap guard. Valid period checks alone do not prevent concurrent overlapping reservations; do not claim race-safe availability without an agreed invariant and database/transaction enforcement.

### Procurement and expenses

**Procurement models:** `Requisition`, `RequisitionItem`, `RequisitionItemResource`, `RequisitionTransaction`; choices `RequisitionStatus` and the shared `PaymentTransactionType`.

- Requisition items and transactions reference `Requisition` with `PROTECT`. Quantity and amount checks are defined on requisition/item/transaction models. `RequisitionItemResource` uses `ContentType` plus object ID for a generic resource association, so the target has no normal FK protection.
- A unique resource content-type/object-id pair prevents duplicate allocation of the same resource. `clean()` checks resource allowlist/existence and aggregate quantity/value rules; aggregate invariants are application-enforced and may race unless writes are serialized.
- `RequisitionTransaction` represents payment/refund activity rather than the requisition commitment.
- Receiving (`models/procurement/receiving.py`): `GoodsReceipt` (goods receipt note, unique `(requisition, sequence)`), `GoodsReceiptLine` (accepted/rejected units, serial numbers, and the deviation from the ordered line: `discrepancy`, `received_description`; checks require a described deviation and forbid accepting wrong or surplus items), `RequisitionDocument` (evidence file with SHA-256, size and type; partial unique active SHA-256 per requisition). All three use `PROTECT` and are never deleted: PostgreSQL triggers allow only the void fields (`voided_at`, `voided_by`, `void_reason`) to change, forbid un-voiding and re-linking documents, and make receipt lines immutable. Void consistency (reason required once voided) is a check constraint.
- `RequisitionAuditEvent` is append-only (trigger; only `actor` may be cleared by user removal) and hash-chained per requisition (`prev_hash`, `event_hash`, immutable `actor_ref`, `reason`, `occurred_at` set before hashing).

**Finance models:** `Expense`, `ExpensePayment`; choices `ExpenseType`, the shared `BillingPeriod`, and `PaymentTransactionType`.

- `Expense` points to a generic resource through content type/object ID. The declared allowlist is the Labs room model; validation checks target existence. Database checks cover positive amount and valid dates, but generic target existence cannot be enforced by an ordinary FK.
- `ExpensePayment` is a protected child and records actual positive payment/refund activity; it does not redefine the expense obligation. Its amount constraint is database-enforced.

### Auditing

**Models:** `AuditSession`, `AuditSessionItem`, `ResourceAudit`, `ResourceChangeLog`; choices `AuditSessionStatus`, `AuditScopeKind`, `AuditContainerKind`, `AuditResourceType`, `AuditSessionItemMembership`, `AuditSessionItemStatus`.

- `AuditSession` owns a scoped inventory audit run (`in_progress` → `completed` | `cancelled`, enforced by `ensure_audit_session_transition`). Scope is stored in explicit relational columns: at most one container root (`root_building`, `root_room`, `root_station`, `root_bench`, checked by `audit_session_at_most_one_root` and `audit_session_container_requires_root`), `include_descendants`, `include_licenses`, `include_inactive`, composable facet FKs (`department`, `group`, `owner`, `equipment_category`, `equipment_kind`, `bench_group`, `license_category`), and optional `source_session` for follow-up runs. Creation idempotency is backed by `audit_session_idempotency_uniq`.
- `AuditSessionItem` snapshots expected resources (`membership = expected`, `status = pending` → `pass` | `fail` | `missing` | `not_assessed`) and unexpected out-of-scope scans (`membership = unexpected`, cannot be `pending`/`missing`) with immutable `expected_*` metadata and `expected_parent_uid` for hierarchy trees. Uniqueness per resource in a session is enforced by `audit_session_item_resource_uniq`.
- `ResourceAudit` records immutable per-resource inspection history (`PASS`, `FAIL`, `MISSING`, `NOT_ASSESSED`, checked by `resource_audit_result_valid`), keyed by `(resource_content_type, resource_object_id)` and indexed `resource_uid` (`resource_audit_uid_latest_idx`), with an optional `session` (`SET_NULL`) and per-auditor `Idempotency-Key` uniqueness (`resource_audit_idempotency_uniq`). Audit findings remain strictly separate from resource lifecycle, downtime condition, booking, and placement state machines.
- `ResourceChangeLog` records generic content-type/object-id field mutations. Generic target references can become orphaned; retention and audit immutability depend on policy beyond the FK layer.

### 5S workplace audits

**Models** (`core/labs/models/auditing/five_s.py`, owner `core/labs/features/five_s_audit`, design
`docs/proposals/five-s-audit.md`): `FiveSTemplate`, `FiveSTemplateVersion`, `FiveSCheck`, `FiveSSchedule`,
`FiveSAudit`, `FiveSAnswer`, `FiveSPhoto`, `FiveSFix`, `FiveSFixEvent`. All nine tables exist from phase 1 so later phases
add behavior without schema churn.

- `FiveSTemplate` (unique `code`, non-empty `target_kinds` subset of room/station/bench) has `FiveSTemplateVersion`s;
  at most one version per template is `published` (`five_s_one_published_version`), bands are checked
  (`five_s_template_version_bands_valid`: `poor_below < good_from <= 100`). `FiveSCheck` rows belong to a version
  (`CASCADE`, which matters only for drafts; answers `PROTECT` published checks), one per `(version, pillar, position)`,
  weight 1 to 3. `labs.0001_initial` seeds "Embedded lab 5S" v1 (20 checks) once, as a starting point.
- `FiveSAudit` targets exactly one room, station or bench (`FiveSTargetMixin`, `five_s_audit_exactly_one_target`).
  Lifecycle `scheduled -> in_progress -> submitted -> reviewed`, `submitted -> in_progress` once (`five_s_audit_returned_once`),
  `scheduled | in_progress -> cancelled` (`FIVE_S_AUDIT_STATUS_TRANSITIONS`). At most one `scheduled` or `in_progress`
  audit per target (`five_s_audit_one_open_per_room/station/bench`). Scores (`total_pct`, `pillar_pct`, `band`,
  `capped_by_critical`) exist only on submitted or reviewed audits, which also need `conducted_date` (the walk date) and
  `submitted_at` (`five_s_audit_scored_fields`, `five_s_audit_scores_only_when_scored`). `entry_mode` is `live` or `paper`.
  `(schedule, due_date)` is unique for scheduled audits. `previous_audit` (`SET_NULL`) points at the latest scored audit of
  the target at start.
- `FiveSAnswer` snapshots its check (`pillar`, `position`, `prompt`, `guidance`, `weight`, `photo_rule`, `is_critical`) at
  start; one per `(audit, template_check)`; `score` 0 to 5 or `not_applicable`, never both (`five_s_answer_score_or_na`).
  The FK is `template_check`, not `check`, to avoid shadowing `Model.check()`.
- `FiveSPhoto` stores only the server's re-encoded JPEG (`storage_key`, never the client filename) with `taken_at` and
  its source (EXIF, file time or upload time), `sequence` (the P-number, unique per audit among live photos,
  `five_s_photo_sequence_uniq`) and soft delete (`deleted_at`). The same uploaded file is attached once per audit
  (`five_s_photo_original_uniq` on `original_sha256`), an after photo once per fix
  (`five_s_photo_after_original_uniq`). An `after` photo needs a fix (`five_s_photo_after_has_fix`).
- `FiveSFix` (kind `fix` or `red_tag`; `open -> done -> verified`, reopen, cancel; `FIVE_S_FIX_STATUS_TRANSITIONS`) is raised
  from an answer; `red_tag_decision` only on red tags. `FiveSFixEvent` is the append-only log of fix transitions.
- `FiveSSchedule` audits one target with one template on a cadence; one active schedule per target and template.
- Audits, answers, photos and fixes reference each other with `PROTECT` (operational records, section 5 of the model
  conventions); 5S findings never change resource lifecycle, placement or booking state.

### Analytics and measured events

**Abstract models/choices:** `AnalyticsObservation`, `AnalyticsEvent`, `AnalyticsSource`, `AnalyticsGranularity`.

**Observation models:** `ActiveUserObservation`, `ActiveLaboratoryObservation`, `BookingVolumeObservation`, `VisitorVolumeObservation`, `ResourceUtilizationObservation`, `BookingOutcomeObservation`, `LaboratoryAvailabilityObservation`, `ProjectUsageObservation`.

**Other models:** `LaboratoryVisitEvent`, `StorageQuotaMeasurement`.

- Observation periods are checked for valid ordering in model validation; metric models declare natural-period unique keys. Utilization has a database check that booked duration does not exceed available duration.
- `ProjectUsageObservation` may reference a project with `SET_NULL` and retains a stable identifier. `LaboratoryVisitEvent` may reference a visitor with `SET_NULL`. Analytics events support source/external-reference uniqueness where the reference is nonempty.
- `StorageQuotaMeasurement` uses external identifiers, nonnegative capacity values, and measurement uniqueness. Used-capacity-versus-quota validation is in `clean()`, not a database check in the inspected source.
- Analytics identifiers and retention/correction policy are intentionally decoupled from live operational row lifecycle in several models.

### Monitoring, live activity, and sessions

- `MonitoringEvent` extends `AgentReportedModel`, protects its `Equipment` relation (a unit with a computing profile), and has an idempotency key on computer/agent/event ID plus time-oriented indexes. Custom-action naming and JSON-object validation are model-level behavior.
- `ComputingActivity` is one-to-one with `Equipment` (computing units only) and stores current remote-access/activity state. Its `offline`, `free`, `active`, `inactive`, and `maintaining` choices are live activity, not equipment lifecycle or booking status. Equipment deletion cascades to this row.
- `LabSessionLog` retains remote session identifiers/times and optionally references computing equipment with `SET_NULL`. It enforces agent/event uniqueness per equipment, a valid login/logout interval, and nonnegative duration; history can remain if equipment is deleted.
  - Derived fields (owner: `lab_sessions`, set at ingestion and by `backfill_session_links`): `access_type` (`SessionAccessType`: `booked`, `ad_hoc`, `unverified_booking`; null only on rows not yet backfilled), and nullable `SET_NULL` links `booking` (`BenchBooking`), `bench` (the computer's bench at login time) and `user` (the active user whose username matches the remote login name). The pushed values stay unchanged; the derived fields can be recomputed.
  - `labsess_access_type_matches_code`: `ad_hoc` has no booking code; `booked` and `unverified_booking` have one. `labsess_booking_only_when_booked`: only `booked` rows link a booking (null access type explicitly excluded). A `booked` row may lose its booking link when the booking is deleted.
  - Indexes `(bench, login_time)`, `(user, login_time)`, `(access_type, login_time)` serve the planned utilisation reports. Design: `core/labs/features/lab_sessions/docs/architecture.md` section 11.

### Telemetry configuration (proposal `docs/proposals/environment-telemetry.md`, slice 1)

**Models:** `TelemetryTarget`, `MetricDefinition`, `DeviceProfile`, `TelemetryDevice`, `ModbusSourceSettings`, `TelemetryChannel`, `ModbusChannelSettings`, `GatewayScopeBinding`, `ChannelTargetBinding`, in `core/labs/models/telemetry/` (owner: `core/labs/features/telemetry`). Folded into `labs.0001_initial` (schema and `temperature_c`, `humidity_percent`, `power_w` seed).

- `TelemetryTarget` is the thing a reading is about: exactly one of `room`, `station`, `bench`, `equipment` (all `PROTECT`) matching `target_type` (`telemetry_target_type_matches_resource`), unique per resource. Placement (room, station) is resolved at read/ingest time through the owning features' public selectors; benches without a station slot, unassigned equipment and roomless stations are "not located".
- `MetricDefinition` (PK `key`) holds unit and physical range; `telemetry_metric_range_ordered`, and counters must roll up as `delta` (`telemetry_metric_counter_uses_delta`). New metrics are rows, not schema.
- `DeviceProfile` is versioned (`telemetry_profile_key_version_uniq`); approved versions need `approved_at`. The Modbus `read_map` shape is validated in `clean()` (pure function `validate_modbus_read_map`).
- `TelemetryDevice` is a gateway or a source. `state` (`discovered` → `claimed` → `retired`) is registration only, separate from equipment lifecycle and connectivity. Checks: kind matches role; non-empty unique `device_uid`; claimed devices link an `Equipment` (one-to-one, `PROTECT`); claimed sources have `installed_at` (a target; decides which gateway reads it, never used for attribution); gateways have none; `config_version_applied <= config_version`.
- `ModbusSourceSettings` (one-to-one, `CASCADE` with its device) is unique on `(network_host, port)`; serial fields are all set (bus converter) or all empty (native device). `ModbusChannelSettings` (one-to-one, `CASCADE` with its channel) copies `source`/`metric` so `(source, unit_id, metric)` is unique; `unit_id` 1-247. Copy equality and `channel.source.role = source` are application-only rules (cross-table).
- `GatewayScopeBinding` and `ChannelTargetBinding` are half-open `[valid_from, valid_to)` histories with exclusion constraints (`btree_gist`): one scope per gateway, one `room_host` gateway per room, one target per channel at any instant. Kept as history (`PROTECT`).

### Agent identity and enrollment

**Models:** `AgentIdentity`, `EnrollmentGrant`.

- `AgentIdentity` belongs to one `Equipment` with a computing profile and has a server-generated `agent_uid`. The device-generated
  Ed25519 public key is stored for proof verification; no private key is accepted or persisted by the backend.
- An identity is pending, active, revoked, or decommissioned. A conditional unique constraint permits at most one
  pending or active identity per equipment, and a check requires an active identity to have a public key and digest.
  Revoked/decommissioned identities remain as audit history and do not block a replacement enrollment.
- `EnrollmentGrant` is equipment/identity-bound, expires, and is one-use. Only its SHA-256 digest is persisted;
  the raw grant is returned once at issuance. The grant row is protected from cascading deletion with its identity.
- Enrollment proof of possession binds the configured backend identifier, agent UID, grant digest, and submitted public key.
  Key storage tier and client-reported fingerprint/version are metadata, not remotely verified hardware attestation.
- Access-token issuance, refresh/revocation records, assertion replay nonces, rotation/recovery workflows, and agent
  identity lifecycle operations are not implemented by the R0 routing schema.

### Routing and sync projection (R0 schema plus bounded R1 producers in worktree)

**Models:** `SyncState`, `RoutingChange`, `RoutingEntity`, in `core/labs/models/routing/` and exported
through the Labs root model package. The R0 worktree schema adds stream version/epoch state, versioned
change records with immutable event payloads, and a latest-entity projection with tombstones. PostgreSQL
constraints enforce stream/version and stream/key uniqueness plus upsert/delete and live/tombstone payload
shape. Source-specific publishers and bounded agent/user producers now write these models transactionally;
existence in source does not establish that the migration was applied in any database or deployed.

- Revised target streams are `users` and `agents`; there is no active or populated equipment ownership stream.
  User routing keys are derived from the persisted Entra `tenant_id` and `object_id` UUID pair. User routes are
  eligible only for active local users with an Entra binding; unlink, deactivation, replacement, or deletion tombstones
  the prior key. User lifecycle writes belong to `core.users` commands; routing receives only derived scalar identity data
  through its public publisher and imports no users ORM at runtime. Admin activity/binding edits are restricted; login,
  operator binding, and URS activity changes use the owner command.
- Agent routing uses `AgentIdentity.agent_uid`, not the linked equipment UID. Only active agent identities are
  eligible; leaving active state tombstones the route, and reactivation republishes the same key. These route projections
  contain identity and active-state data only, not public keys or other credentials.
- This bounded producer coverage does not establish a complete writer inventory or backfill/reconciliation; R1 user
  stream readiness remains blocked until external/direct ORM/SQL paths are covered and population is reconciled. No API
  endpoint is mounted.
- Schema: the routing tables are created by the initial migrations (ADR 010); the stream constraint allows only
  `users` and `agents`.
- `RoutingChange` must retain immutable upsert payload/hash so compacted deltas do not accidentally serialize a newer
  projection value for an older event. Per-stream `SyncState` locking serializes version assignment before projection
  row lookup/insertion. Detailed hash, pagination, retention, and security gates are in
  [the routing-sync spec](../../../../docs/agent-platform/routing-sync.md).
- The initial migration creates these tables but does not seed `SyncState` rows. Stream initialization/seeding, immutable
  snapshot generation, retention, and consistent snapshot paging remain
  separate design/implementation gates; mutable live projection rows alone do not provide snapshot consistency.
  Schema or runtime behavior must not be treated as deployed or production-approved; the R2 endpoint remains blocked
  from exposure until the trusted proxy mTLS attestation boundary is concretely reviewed and tested.

## Lifecycle

Labs does not expose one common lifecycle state machine for all models. These conceptual tracks are separate; `ResourceModel.deleted_at` is soft deletion, not a replacement for them.

```mermaid
stateDiagram-v2
  state "Resource soft-delete" as SoftDelete {
    [*] --> Active: created
    Active --> SoftDeleted: delete / timestamp
    SoftDeleted --> Active: restore, if supported
  }
  state "Booking workflow" as Booking {
    [*] --> Reserved
    Reserved --> InProgress: work starts
    Reserved --> Cancelled: cancel with reason
    Reserved --> Expired: reservation expires
    InProgress --> Completed: work ends
  }
  state "Assignment interval" as Assignment {
    [*] --> Assigned: assigned_at
    Assigned --> Unassigned: set unassigned_at
  }
  state "Computing live activity" as Activity {
    [*] --> Offline
    Offline --> Free: agent reports state
    Free --> Active: session starts
    Active --> Inactive: inactivity detected
    Inactive --> Active: activity resumes
    Active --> Offline: agent disconnects
  }
```

Verified: the booking states shown match `BookingStatus` (`reserved`, `in_progress`, `completed`, `cancelled`, `expired`) in [booking base](../booking/base.py). The Assignment and Activity tracks are conceptual; transition guards are not centralized in the model package.

## Relationships to other groups and domains

| Related model/domain | Owning document | Direction | Notes |
| --- | --- | --- | --- |
| User | Not identified in the documentation map | Labs models reference user for ownership, stamps, favorites, approvals, and audits | User deletion behavior varies by relation. |
| Content types | Django contenttypes framework | Procurement, expense, and audit records use generic references | No FK to each concrete resource target. |
| Labs feature modules | Feature source under `core/labs/features/` | Feature modules operate on Labs persistence models | Public facades exist for locations, benches, equipment, licenses, and procurement. |

## Dependents

Verified feature packages with `public.py` facades: locations, benches, equipment, licenses, procurement. Other Labs model groups (booking, finance, audit, analytics, monitoring, activity, session) exist, but their complete public integration boundaries are not established by this model document. Several feature implementation modules import model classes directly; whether each import is an approved internal boundary requires a separate dependency review.

## Open questions

1. Confirm accountable owners and public write interfaces for booking, finance/expense, auditing, analytics, monitoring, live activity, and session records.
2. Decide reservation overlap semantics and a PostgreSQL/transaction strategy that prevents concurrent conflicting bookings.
3. Confirm whether cross-parent slot consistency, requisition allocation aggregates, and used-storage-versus-quota must be concurrency-safe invariants.
4. Confirm generic-reference allowlists, orphan handling, retention, and audit immutability policy.
5. Migrations were squashed into one initial migration per app on 2026-11-12, before any production deploy; every existing database must be recreated from them.
6. Proposed enforcement: add an architecture test that fails when a class under `core/labs/models/` is absent from this document's inventory, so the coverage claim cannot drift silently.

## Coverage and verification

Coverage check (2026-10-15): source search found 107 class declarations across 46 Python files, including choices, querysets, and abstract bases. The concrete model classes and abstract model bases have been inventoried by group above; choices and querysets are not models. The inventory is an architecture-level model coverage pass, not an exhaustive field-by-field schema audit; equipment category fields, every index, and all migration/deployment behavior were not individually listed.

Source of truth for detailed fields and constraints: model modules under `core/labs/models/`; model registration exports: `core/labs/models/__init__.py`. The 2026-11-07 verification covers the routing additions, not a re-audit of the older inventory. No migrations were applied and no production schema, query plans, or Mermaid renderer were checked/run during this documentation update.

### Bench inspection history

Inspection history uses `ResourceServiceRecord` with kind `inspection`. A result of `unknown`
means the source supplied a performed date without a result. The service-record date constraint
requires any next due date to follow the performed date.
