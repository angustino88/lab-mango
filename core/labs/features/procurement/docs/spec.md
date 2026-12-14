# Feature Specification: Procurement Management (`core/labs/features/procurement`)

## 1. Domain Overview & Purpose
The Procurement feature tracks commercial purchasing workflows, supplier relationships, requisitions, line-item allocations to lab resources, and acquisition cash-flow events.

---

## 2. Data Models & Database Invariants

### 2.1 `core.labs.models.Requisition`
- **Fields:**
  - `supplier` (CharField(255)).
  - `purchase_order_number` (CharField(100), default="").
  - `request_date` (DateField).
  - `currency` (CharField(3), default="EUR").
  - `total_amount` (DecimalField, min 0.00).
  - `status`: Enum (`draft`, `ordered`, `received`, `cancelled`). Default `draft`.
  - `notes` (TextField).

### 2.2 `core.labs.models.RequisitionItem` & `RequisitionItemResource`
- **`RequisitionItem`**: `requisition` (FK `Requisition`, CASCADE), `description`, `quantity` (PositiveIntegerField), `unit_price` (DecimalField), `total_price` (DecimalField).
- **`RequisitionItemResource`**: Polymorphic generic relation linking line items to lab resources:
  - Restricted to: `("labs", "bench")`, `("labs", "equipment")`, `("labs", "license")`, `("labs", "station")`.
  - Allocation `POST` accepts stable `resource_kind` values `bench`, `equipment`, `license`, or `station`; legacy `resource_type_id` remains supported. At least one is required, and both supplied values must agree. Reads return `resource_kind`. There is no kind-discovery endpoint; the enum is published in OpenAPI.

### 2.3 `core.labs.models.RequisitionTransaction`
- Financial ledger entries: `requisition` (FK `Requisition`), `transaction_type` (`payment`, `refund`), `amount`, `transaction_date`.

---

## 3. API Endpoints & Transport Contracts

| Method & Path | View Class | Purpose & Contract |
|---|---|---|
| `GET /api/labs/procurement/requisitions` | `RequisitionListCreateAPIView` | Filtered list of requisitions. |
| `POST /api/labs/procurement/requisitions` | `RequisitionListCreateAPIView` | Create a requisition. |
| `GET /api/labs/procurement/requisitions/{id}` | `RequisitionDetailAPIView` | PO detail with line items and transactions. |
| `PATCH /api/labs/procurement/requisitions/{id}` | `RequisitionDetailAPIView` | Update a requisition. |
| `POST /api/labs/procurement/requisitions/{id}/items` | `RequisitionItemListCreateAPIView` | Add line items and resource allocations. |
| `POST /api/labs/procurement/requisitions/{id}/transactions` | `RequisitionTransactionListCreateAPIView` | Record payment/refund. |

---

## 4. Draft ownership and collaborators

A requisition draft belongs to its creator. The creator invites other **lab coordinators or administrators** (people
who hold `finance.manage`) as collaborators. Members and inactive accounts cannot be invited. An invitation never
widens access to finance data, because every collaborator can already read every requisition. It decides who may
change this one draft.

| Who | Read the requisition | Change the draft header and lines, send or cancel the draft | Invite, change or remove collaborators |
|---|---|---|---|
| Creator (owner) | Yes | Yes | Yes |
| Invited editor | Yes | Yes | Leave only |
| Invited viewer | Yes | No | Leave only |
| Other coordinators and administrators | Yes | No | No |
| Superuser | Yes | Yes (break-glass) | Yes |

- A draft whose creator is missing or inactive has no owner. Every coordinator may edit it, as before ownership
  existed, so it is never stranded.
- After the draft stage (references, receiving, documents, price revisions, payments, allocations), the
  `finance.manage` rules apply unchanged.
- Race guard: every draft writer and every collaborator change locks the requisition row and checks access under
  that lock. A revocation therefore takes effect before any write that waits behind it.
- Draft header and line writes require the record's ETag (`If-Match: "requisition-{id}-v{n}"` /
  `"item-{id}-v{n}"`). `If-Match: *` is refused with 428, so a stale save returns 412 instead of overwriting another
  person's change. List and detail line reads return `version`. The tag names a record version, not response bytes,
  so the weak form that gzip compression puts on responses (`W/"item-{id}-v{n}"`) is accepted and compared by its
  value: a client may echo the header it received.
- Invitations, role changes and removals append an `access` event to the hash-chained audit trail.

| Method & Path | Purpose |
|---|---|
| `GET /api/labs/requisitions?shared_with_me=true` | Requisitions the caller was invited to. |
| `GET /api/labs/requisitions/{id}` | Adds `owner`, `access` (`role`, `can_edit_draft`, `can_manage_collaborators`) and `collaborator_count`. |
| `GET /api/labs/requisitions/{id}/collaborators` | Owner, the caller's access and the collaborators. |
| `PUT /api/labs/requisitions/{id}/collaborators/{user_id}` | Invite or change the role (`editor`, `viewer`); idempotent. Creator only. |
| `DELETE /api/labs/requisitions/{id}/collaborators/{user_id}` | Revoke (creator) or leave (the collaborator); idempotent. |
| `GET /api/labs/requisitions/{id}/collaborator-candidates?q=` | Up to 20 active coordinators and administrators who can be invited. |
| `POST /api/labs/requisitions/{id}/actions/report-presence` | Heartbeat while the requisition is open: returns the current `version` and who was seen in the last 30 seconds, and which line cell each of them has selected (`editing_item_id`, `editing_field`, `is_typing`; `leaving: true` drops the caller at once). Never locks the requisition. |
| `POST /api/labs/requisitions/{id}/actions/apply-line-changes` | Saves several draft line changes in one transaction (sheet paste, clear, undo): `updates` (`item_id`, `version`, fields), `creates`, `deletes` (`item_id`, `version`); at most 200 in all, each line once. Owner and Editors only. A change on a stale version, a removed line or a line that can no longer change is returned in `conflicts` (`changed`, `removed`, `locked`, with the current line) and the rest is saved; an invalid value rejects the whole request with 422. Announced once. |
| `GET /api/labs/requisitions/{id}/line-cell-changes` | Who last changed each cell of the current lines and when (`item_id`, `field`, `actor`, `changed_at`, `is_creation`), derived from the audit trail's line snapshots. Same read access as the requisition. |
| `WS /ws/requisitions/{id}/?token=` | Live channel (read only). Admits active `finance.manage` users while the requisition exists. |

### Live editing

The draft's lines can be edited as a sheet by several people at once. A single cell is saved as its own `PATCH`
carrying the line's ETag; pastes, clears and undo of several cells go through `apply-line-changes`, where every
change still carries its line version. Concurrency therefore stays with the row lock and the version check above. The
socket only announces:

- `requisition.changed` after each audited write commits: `version`, `action`, `item_id`, `item_ids` and `actor`
  `{id, name}`. A batch announces once with action `batch` and every line it touched (`item_id` is set only when it
  touched one). It never carries field values: clients refetch through the HTTP API. A write that rolls back
  announces nothing.
- `requisition.presence` when the people online, the cells they have selected, or whether they are typing changes.

Presence is a Redis hash per requisition, one field per person with a 30-second lease. Each report is one atomic
transaction, so concurrent heartbeats from several workers never drop each other; expired fields are removed on
write. If Redis is unavailable, a report answers with the caller alone and announces nothing.

A client queues its changes and sends them in order. A change on a stale version is rebased on the newest line when
nobody changed the same cells; otherwise the client shows both values and lets the person choose. Nothing is
overwritten silently. Network and server errors are retried with backoff and stay visible until saved or discarded.
Publishing is best effort (Redis pub/sub). A lost message only delays a refresh: clients reload on reconnect, and the
presence heartbeat returns the version.

The socket re-checks access every 30 seconds and closes with `4003` once the person may no longer see the
requisition (role removed, user deactivated, requisition deleted). It closes with `4001` when the access token
expires, so the client refreshes the token and reconnects.
