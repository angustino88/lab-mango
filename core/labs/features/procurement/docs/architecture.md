# Procurement Feature Architecture

> Status: Verified against code on 2026-10-19 · Owner: Labs / Procurement

**Verified** statements describe inspected code with `path:line` references. **Proposed** statements are not implemented guarantees.

## 1. Purpose and scope

**Verified.** Procurement records requisition orders, their line items, goods receipts (GRN) with evidence documents, allocation of received items to supported resources (acquisition cost), and requisition payment/refund transactions. Drafts are editable; after ordering, changes happen only through lifecycle actions, goods receipts, price revisions and voids, each with a hash-chained audit event. See [receiving-and-evidence.md](receiving-and-evidence.md) for the intake procedure and the practices it follows.

**Does not own:** resource identity or lifecycle (equipment, rooms, benches), license agreement terms or recurring entitlement costs (licenses), or general expense obligations and payments (expense feature).

## 2. Responsibilities and ownership

| Concept / rule | Owned here? | Notes |
| --- | --- | --- |
| `Requisition`, `RequisitionItem` | Yes (commands and reads) | Models centralized under `core/labs/models/procurement/requisition.py` |
| `RequisitionItemResource` (acquisition allocation) | Yes | Generic link to a resource; allowlist `REQUISITION_RESOURCE_MODELS` |
| `RequisitionTransaction` (payment/refund activity) | Yes | Distinct from the requisition commitment amount |
| Resource identity and lifecycle | No | Owned by the resource feature; procurement only references the object |
| License agreements and recurring costs | No | Licenses feature |
| General expenses and expense payments | No | Expense feature |

Models owned by this feature (link to authoritative docs; do not copy definitions):
[Labs model architecture, procurement section](../../../models/docs/labs-model-architecture.md#procurement-and-expenses).

Models used but owned elsewhere: resource models referenced by `RequisitionItemResource` (for example `Room`, equipment models), through their content type and object ID.

## 3. Public interface and contracts

**Verified.**

- `public.py` exports the read selectors (`list_requisitions`, `list_requisition_items`, `list_requisition_item_resources`, `list_requisition_transactions`), the command inputs (`CreateRequisitionInput`, `CreateRequisitionItemInput`, `CreateRequisitionItemResourceInput`, `CreateRequisitionTransactionInput`, `RequisitionLineInput`), the commands, and `RequisitionAllocationConflict`.
- `exceptions.py` defines `RequisitionAllocationConflict`, which maps to HTTP 409. It has no HTTP concepts.
- Commands are frozen dataclasses with keyword-only `actor` (`application/commands.py`).
- Routes are in `api/urls.py`:

| Method | Path | Notes |
| --- | --- | --- |
| GET, POST | `/api/labs/requisitions` | Create accepts optional nested `items` |
| GET, POST | `/api/labs/requisitions/<requisition_id>/items` | Parent missing returns 404 |
| GET, POST | `/api/labs/requisition-items/<requisition_item_id>/resources` | Duplicate allocation returns 409 |
| GET, POST | `/api/labs/requisitions/<requisition_id>/transactions` | `requisition_id` comes from the URL, not the body |
| POST | `/api/labs/requisitions/<requisition_id>/actions/change-status` | `If-Match`; `submitted`, `ordered` (+ PO/vendor), `draft` (returned, reason), `cancelled` (reason) |
| POST | `/api/labs/requisitions/<requisition_id>/actions/update-references` | `If-Match`; company request no., PO no., vendor |
| GET | `/api/labs/requisitions/<requisition_id>/request-form` | Printable bilingual requisition (PDF) for the company |
| GET, POST | `/api/labs/requisitions/<requisition_id>/documents` | Multipart upload; list includes voided documents |
| GET | `/api/labs/requisitions/<requisition_id>/documents/<id>/download` | Re-verifies SHA-256; 409 if the binary changed |
| POST | `/api/labs/requisitions/<requisition_id>/documents/<id>/actions/void` | Reason required; documents are never deleted |
| GET | `/api/labs/goods-receipts` | Receiving Management: every GRN, newest delivery first; `state` (`active`, `voided`, `awaiting_signature`), `q` (RQN/GRN number, supplier, delivery note, carrier); paginated |
| GET, POST | `/api/labs/requisitions/<requisition_id>/receipts` | GRN; `If-Match`; needs proof-of-delivery document ids |
| GET | `/api/labs/requisitions/<requisition_id>/receipts/<id>` | GRN detail with lines, deviations, record fingerprint |
| GET | `/api/labs/requisitions/<requisition_id>/receipts/<id>/record` | Printable bilingual PDF record for signature |
| POST | `/api/labs/requisitions/<requisition_id>/receipts/<id>/actions/void` | `If-Match`; reason; reverts `received` to `ordered` |
| POST | `/api/labs/requisitions/<requisition_id>/actions/revise-prices` | `If-Match`; reason; ordered/received requisitions |
| GET | `/api/labs/requisitions/<requisition_id>/audit-events` | Hash-chained audit trail, oldest first (max 2,000) |
| GET | `/api/labs/requisitions/<requisition_id>/audit-integrity` | Recomputes the chain; `is_valid`, `first_broken_event_id` |

Evidence and lifecycle writes reject API-key callers (403) because every event must be attributable to a person.

**Verified (routing).** `core/labs/api_urls.py` includes this URL module under `labs/`, so the routes are active.

**Approved additive contract.** Allocation create accepts `resource_kind` (`bench`, `equipment`, `license`, or `station`) as the stable public resource identifier. The server maps each value to the corresponding canonical Labs `ContentType`; clients do not discover these values through a GET endpoint. The legacy `resource_type_id` input remains accepted. At least one identifier is required, and when both are present they must resolve to the same content type. Allocation reads expose the read-only `resource_kind`; storage remains the existing generic relation (`resource_type` plus `resource_id`).

**Verified (permissions).** `ProcurementAPIView` sets `permission_classes = FINANCE_ACCESS` (`finance.manage`, or an API key). Writes: holders of `finance.manage` (Lab Coordinators and Lab Administrators) and API keys. Plain-user writes and unauthenticated requests without an API key get 403. Reads: holders of `finance.manage` only (owner decision 2026-11-11); plain users and users without a Labs role get 403. API-key writes record no creator because the actor is `None`. Permissions resolve from the user's roles (`core/users/permissions.py`). Access-control change: requires human approval before merge (T2).

**Verified (OpenAPI).** Responses are declared with `drf_api_contracts`. The allocation-create schema publishes the supported `resource_kind` enum, documents legacy `resource_type_id`, and applies `anyOf` to require at least one identifier. Runtime validation additionally requires both identifiers to agree when both are supplied; this data-dependent comparison is documented on the schema but is not expressible as a static schema constraint.

## 4. Dependencies

| Depends on | Through | Direction rule |
| --- | --- | --- |
| `core.common.api` (`AppListAPIView`) | Import | Shared code, no feature imports |
| `core.labs.features.base.access` (`FINANCE_ACCESS`) | Import | Labs endpoint policies; who holds `finance.manage` is decided in `core.users` |
| `core.labs.features.base` (`CommandAPIView`) | Import | Shared Labs base |
| `core.labs.models` (procurement models) | Import | Models are centralized |
| Resource models (generic link) | Content type and object ID | No ordinary FK protection |

```mermaid
flowchart LR
  api["API views and serializers"] --> public["procurement public.py"]
  public --> app["application/commands.py"]
  public --> queries["queries/selectors.py"]
  app --> models["core.labs.models procurement"]
  queries --> models
  app --> ct["ContentType allowlist"]
```

## 5. Workflows

### Create requisition with optional items

**Verified.** `create_requisition` is `@transaction.atomic`. It validates total (non-negative), currency (3 characters), status (in `RequisitionStatus.values`), and supplier (non-blank), then saves the requisition and each item. Item validation is an explicit check before each save.

### Add an item

**Verified.** `create_requisition_item` locks the parent `Requisition` with `select_for_update`, validates, runs `full_clean()`, and saves.

### Allocate an item to a resource

**Verified.** `create_requisition_item_resource` locks the item and parent requisition, checks the resource content type against `REQUISITION_RESOURCE_MODELS`, runs `full_clean()` (422 on failure), then saves inside a nested atomic block. An `IntegrityError` is converted to `RequisitionAllocationConflict` (409). The unique constraint on resource content type and object ID is the race guard.

### Record a transaction

**Verified.** `create_requisition_transaction` locks the parent requisition, runs `full_clean()`, and saves.

```mermaid
sequenceDiagram
  participant C as Client (lab-admin)
  participant A as API view
  participant U as Command
  participant D as PostgreSQL
  C->>A: POST allocation
  A->>U: create_requisition_item_resource
  U->>D: SELECT ... FOR UPDATE (item, requisition)
  U->>D: INSERT allocation (unique constraint)
  alt unique violation
    D-->>U: IntegrityError
    U-->>A: RequisitionAllocationConflict
    A-->>C: 409
  else saved
    D-->>U: row
    U-->>A: allocation
    A-->>C: 201
  end
```

## 6. Lifecycle and state transitions

**Verified.** Lab Mango is the requesting/receiving side; the company system buys. Creation accepts only `draft`. `ALLOWED_TRANSITIONS` (`application/receiving.py`) permits `draft → submitted` (lines with purpose), `submitted → ordered | draft (reason) | cancelled (reason)`, `draft → cancelled` and `ordered → cancelled` (reason; no active goods receipt; no allocations). `record_goods_receipt` accepts `submitted` or `ordered`, moves a submitted request to `ordered` on the first accepted delivery and to `received` when every unit is accepted; `void_goods_receipt` reverts `received` to `ordered`. `received` and `cancelled` have no user transitions. Lines can be added only to drafts.

## 7. Invariants, concurrency, failure handling

**Database-enforced (verified in models).**
- `RequisitionItem` and `RequisitionTransaction` reference `Requisition` with `PROTECT`.
- Quantity and amount checks on requisition, item, and transaction models.
- Unique resource content type and object ID on `RequisitionItemResource`.

**Database-enforced (new).** Append-only triggers on audit events, documents, goods receipts and receipt lines (migration `0009`); void-reason consistency checks; one active copy of a file (by SHA-256) per requisition; unique GRN sequence per requisition.

**Application-enforced (verified; may race).** Accepted quantity never exceeds the ordered quantity and allocations never exceed accepted units (`record_goods_receipt`, `create_requisition_item_resource`). Aggregate rules (allocated value or quantity not exceeding item totals) are checked in `clean()`. The parent row lock serializes writes that go through these commands. A write path that bypasses these commands would not be guarded.

**Proposed.** Confirm the aggregate invariant with the owner. If it must hold under concurrency, enforce it in the database (for example a trigger or a constraint over a computed total) rather than relying only on the parent lock.

**Failure behavior.** Validation errors map to 422 (`ValidationError`), missing parents to 404 (`ObjectDoesNotExist`), and allocation duplicates to 409.

## 8. Security and authorization

**Verified.** Writes: lab admins, coordinators, and API keys, enforced by `FINANCE_ACCESS` at the view level. Reads: lab coordinators and admins (see above). Deny by default: plain-user reads and writes get 403, and unauthenticated requests without an API key are rejected for writes. Object scoping is not applicable because access is role-wide.

**Open.** The permission comment and behavior disagree on whether non-admin reads are allowed (see section 3). Decide, then align the code and comment.

## 9. Observability and operations

**Not verified.** No logging or metrics specific to procurement were inspected. Migration state for the procurement models was not part of this document's scope; the Labs migration check currently reports an unrelated `computingequipment.rdp_file` change.

## 10. Tests and enforcement

**Verified.**
- `core/labs/features/procurement/tests/test_public_boundary.py`: AST checks for public exports, exception stability, and API-to-public-only imports.
- `core/labs/features/procurement/tests/test_resource_kind_serializer.py`: stable-kind, legacy and paired-input validation; allocation response kind; HTTP create wiring; and schema behavior.

**Gaps.**
- HTTP-level tests cover allocation create payload compatibility; broader allocation authorization matrix, 409 duplicate behavior, and other procurement endpoints remain untested.
- Status transition rules are not tested because none exist.
- No schema diff review.

## 11. Decisions, assumptions, open questions

- **Open:** read permission for non-admin users (align code and comment).
- **Open:** aggregate invariant (allocated amount versus item total) and whether it must be enforced in the database.
- **Open:** status transition model and endpoint, if needed.
- **Open:** N+1 on item counts in `list_requisitions` (the `prefetch_related("items")` is present, but the serializer's count behavior was not re-verified).
- **Assumption:** `RequisitionItemResource` allowlist is the set in `REQUISITION_RESOURCE_MODELS`; the exact contents were not re-read for this document.
