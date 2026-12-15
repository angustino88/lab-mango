# Feature Specification: Procurement Management (`core/labs/features/procurement`)

## 1. Domain Overview & Purpose
The lab requests equipment and consumables, the company (or another sourcing channel) provides them, and the lab
receives them with evidence. Lab Mango does not buy: it records the request, the company's references, every
delivery (goods receipt, GRN), the documents that prove it, allocations of received units to lab resources, and
payments. Every change is written to a hash-chained audit trail. The receiving rules and their rationale are in
[`receiving-and-evidence.md`](receiving-and-evidence.md).

Lifecycle: `draft → submitted → ordered → received`, plus `cancelled` and, for loans only, `returned`. `received`
and the automatic `ordered` step are derived from goods receipts; nobody sets them by hand.

---

## 2. Data Models & Database Invariants

### 2.1 `core.labs.models.Requisition`
- `supplier`, `purchase_order_number`, `company_request_number` (company references; may arrive after sending).
- `sourcing_channel`: `company_procurement` (default), `direct_purchase`, `donation`, `internal_transfer`, `loan`.
  Each channel has its own commitment step and required evidence (`application/channels.py`).
- `request_date`, `needed_by_date` (drives the overdue flag), `submitted_at`, `loan_return_date` (loans).
- `currency`, `total_amount` (≥ 0; 0 means "to be quoted").
- `status`: `draft`, `submitted` (sent to company), `ordered`, `received`, `cancelled`, `returned` (loan returned
  to the lender, terminal).
- `version` (optimistic lock; strong ETag `"requisition-{id}-v{version}"`, required as `If-Match` on every write).
- `amendment_number` (0 = original order; +1 per order amendment), `returned_at` (loans).
- **Overdue** (computed, not stored): `submitted`/`ordered` with `needed_by_date` before today, or a received loan
  kept past `loan_return_date`.

### 2.2 `RequisitionItem` & `RequisitionItemResource`
- **`RequisitionItem`**: `requisition` (FK, PROTECT), `description`, `quantity` (≥ 1), `unit_price` (0 = unknown),
  `unit`, `purpose` (required before sending), `priority`, `version`, `quantity_closed`.
  - `quantity_closed` (check `requisition_item_closed_within_quantity`): units the lab no longer expects. Set by
    *close remaining*; a line counts as fully received when `accepted + closed ≥ quantity`.
- **`RequisitionItemResource`**: generic link of received units to a `bench`, `equipment`, `license` or `station`
  with an `acquisition_price`. Allocations need accepted units; they can be released (audited, reason required).

### 2.3 Receiving and evidence
- `GoodsReceipt` / `GoodsReceiptLine` (GRN, immutable lines, void with reason) and `RequisitionDocument`
  (sha256-fingerprinted files; never deleted, only voided). Document types include `order_amendment` and
  `return_record`. Database triggers keep evidence and audit events append-only.

### 2.4 `RequisitionApproval`
- One row per approval request: `version` (the requisition version that was approved), `requested_by`,
  `approvers` (1–5 people the requester chose; only they are notified and only they may decide), `note`,
  `decision` (`""` pending, `approved`, `rejected`, `withdrawn`), `decided_by`, `decided_at`, `reason`.
- At most one pending request per requisition (`rqn_approval_one_pending`). Asking again while a request is
  pending (other approvers, or a changed draft) withdraws the pending one. An approval is valid only for the version
  it was given for; any later draft edit makes it stale.
- Required before sending only when `PROCUREMENT_APPROVAL_REQUIRED=true` (default off). Approvers hold the
  `requisition.approve` permission (admin role) and may not be the requester, the owner or a draft editor.

### 2.5 `RequisitionTransaction`
- Payments and refunds: `transaction_type` (`payment`, `refund`), `amount`, `settled_at`, `reference`.

---

## 3. API Endpoints & Transport Contracts

All paths are under `/api/labs/`. Writes to a requisition require `If-Match` with its current ETag (412 when stale,
428 when missing). Actions that need a reason take `{"reason": "..."}` (≥ 5 characters). The OpenAPI files under
`openapi/` are the authoritative contract.

### Register and queries
| Method & Path | Purpose |
|---|---|
| `GET requisitions` | Paginated register. Filters: `status`, `q` (number, vendor, PO, notes, line text), `overdue`, `shared_with_me`, `ordering`. Rows carry `is_overdue`. |
| `POST requisitions` | Create a draft. |
| `GET requisitions/summary` | Totals for the whole filtered register (`shared_with_me`, `q`): per-status counts, overdue, awaiting delivery, vendors, lines, estimated totals per currency (cancelled excluded). |
| `GET requisition-lines/outstanding` | Ordered lines not yet fully received, across requisitions (`q`, `overdue`, `requisition_id`), with `days_late` and the requisition ETag. |
| `GET goods-receipts` | Goods receipt register across requisitions (`state`, `q`). |
| `GET requisitions/{id}` | Detail with `access`, `receiving` summary, `approval`, `is_overdue` and the `can_*` flags the UI uses. |

### Drafting and collaboration
| Method & Path | Purpose |
|---|---|
| `PATCH requisitions/{id}/draft` | Edit the draft header. |
| `GET/POST requisitions/{id}/items`, `…/items/draft`, `PATCH/DELETE …/items/{item_id}` | Lines. |
| `POST requisitions/{id}/actions/apply-line-changes` | Batch of live-sheet cell changes. |
| `GET requisitions/{id}/line-cell-changes` | Per-cell change history. |
| `GET/PUT/DELETE requisitions/{id}/collaborators[/{user_id}]`, `GET …/collaborator-candidates` | Sharing (section 4). |
| `POST requisitions/{id}/actions/report-presence` | Live presence. |

### Approval (optional)
| Method & Path | Purpose |
|---|---|
| `GET requisitions/{id}/approver-candidates` | Who the caller (a draft editor) may ask: approval holders who neither own nor edit the draft (`q`, at most 20). |
| `POST requisitions/{id}/actions/request-approval` | Draft editor asks the chosen `approver_ids` (1–5) to approve the current version (`note`). Notifies only them; asking again replaces a pending request. |
| `POST requisitions/{id}/actions/approve` | A chosen approver approves (segregation of duties enforced; 403 otherwise). |
| `POST requisitions/{id}/actions/reject` | Approver rejects with a reason. |

### Lifecycle, receiving and corrections
| Method & Path | Purpose |
|---|---|
| `POST requisitions/{id}/actions/change-status` | Send, return to draft, record the order, cancel. Sending requires a valid approval when approval is required. |
| `POST requisitions/{id}/actions/update-references` | Company references (PO, request number, vendor). |
| `GET/POST requisitions/{id}/documents`, `…/download`, `…/actions/void` | Evidence documents. |
| `GET/POST requisitions/{id}/receipts`, `GET …/receipts/{rid}`, `…/record`, `…/actions/void` | Goods receipts (GRN). |
| `POST goods-receipts/actions/record-delivery` | One physical delivery for up to 20 requisitions: one GRN each, all or nothing. Each part carries its own `if_match` and document ids. |
| `POST requisitions/{id}/actions/close-remaining` | Stop expecting the outstanding units (reason); the requisition becomes received if nothing else is open. |
| `POST requisitions/{id}/actions/amend-order` | Change order (submitted, ordered, received): new quantities, new lines, reason, optional `order_amendment` documents. Cannot go below received + closed units or the allocated quantity and value. |
| `POST requisitions/{id}/actions/revise-prices` | Prices that arrive later (reason). |
| `POST requisitions/{id}/actions/record-return` | Loans only: borrowed goods returned to the lender, with a `return_record` document; requires no allocations. |
| `GET/POST requisition-items/{id}/resources` | Allocate received units to lab resources. |
| `POST requisition-items/{id}/resources/{allocation_id}/actions/release` | Remove an allocation (reason, audited). |
| `GET/POST requisitions/{id}/transactions` | Payments and refunds. |
| `GET requisitions/{id}/audit-events`, `…/audit-integrity` | Audit trail and hash-chain check. |
| `GET requisitions/{id}/request-form` | Printable request form. |

### Notifications
Users get an in-app notification (linking to `/requisitions?open={id}`) when they are invited or their role
changes, when they are asked to approve, when an approval is decided (the requester, the owner, every
collaborator and the other chosen approvers), when goods are received, when remaining units are closed, when
the order is amended, and when a sent requisition is returned to draft or cancelled. The actor is never notified of
their own change.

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
