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
- Where an internal transfer comes from, one kind only (check `requisition_source_single_kind`): `source_department`
  (FK labs `Department`, PROTECT) with an optional `source_group` (FK labs `Group`, of that department), or
  `source_user` (FK user, PROTECT), or `source_name` (a team or person outside Lab Mango, typed in). Transfers only
  (check `requisition_source_only_for_transfers`); required before the transfer is approved; `supplier` holds the
  label. Every requisition raised by a storekeeper (`procurement.receive`) needs an approval, since they could
  receive it themselves. Storekeeper is an extra role of Lab Coordinators and Lab Administrators, so storekeepers
  may raise any channel; someone holding `procurement.receive` without `procurement.request` (no role does today)
  would be limited to internal transfers.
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
  `unit`, `purpose` (required before sending), `priority`, `version`, `quantity_closed`, `close_reason`, `replaces`.
  - `quantity_closed` (check `requisition_item_closed_within_quantity`): units the lab no longer expects. Set by
    *close remaining* or *replace*; a line counts as fully received when `accepted + closed ≥ quantity`.
  - `close_reason` (check `requisition_item_closed_has_reason`: required once units are closed): out of stock, no
    vendor, discontinued, short delivery accepted, cancelled by the supplier or company, no longer needed, other.
  - `replaces` (FK to a line of the same requisition, PROTECT, never itself): the line this one replaces.
  - At most 500 lines per requisition (`MAX_REQUISITION_LINES`), enforced on every path that adds lines.
- **`RequisitionItemResource`**: generic link of received units to a `bench`, `equipment`, `license` or `station`
  with an `acquisition_price`. Allocations need accepted units; they can be released (audited, reason required).

### 2.3 Receiving and evidence
- `GoodsReceipt` / `GoodsReceiptLine` (GRN, immutable lines, void with reason) and `RequisitionDocument`
  (sha256-fingerprinted files; never deleted, only voided). Document types include `order_amendment` and
  `return_record`. Database triggers keep evidence and audit events append-only.
- Every step that commits, changes or reverses an order cites a document (`document_ids`): the company's PO
  (`purchase_order`, `order_confirmation`, `contract`) when it ordered; a correction record, supplier notice or change
  order to cancel or return a sent request, void a GRN or a document (never the voided one itself) or remove a
  resource link; see `receiving-and-evidence.md` §5.

### 2.4 `RequisitionApproval`
- One row per approval request: `version` (the requisition version that was approved), `requested_by`,
  `approvers` (1–5 people the requester chose; only they are notified and only they may decide), `note`,
  `decision` (`""` pending, `approved`, `rejected`, `withdrawn`), `decided_by`, `decided_at`, `reason`.
- At most one pending request per requisition (`rqn_approval_one_pending`). Asking again while a request is
  pending (other approvers, or a changed draft) withdraws the pending one. An approval is valid only for the version
  it was given for; any later draft edit makes it stale.
- Required before sending when `PROCUREMENT_APPROVAL_REQUIRED=true` (default off), and always for a request raised
  by a storekeeper. Approvers hold the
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
| `GET requisitions` | Paginated register. Filters: `status`, `q` (number, vendor, PO, notes, line text), `overdue`, `shared_with_me`, `ordering`, day windows `request_date_after`/`request_date_before` and `needed_by_date_after`/`needed_by_date_before` (YYYY-MM-DD, `_after` included, `_before` excluded per QRY-5; no needed-by date is outside a needed-by window). Rows carry `is_overdue`. |
| `POST requisitions` | Create a draft. |
| `GET requisitions/summary` | Totals for the whole filtered register (`shared_with_me`, `q`): per-status counts, overdue, awaiting delivery, vendors, lines, estimated totals per currency (cancelled excluded). |
| `GET requisition-lines/outstanding` | Ordered lines not yet fully received, across requisitions (`q`, `overdue`, `requisition_id`, `receivable`, `needed_by_date_after`/`needed_by_date_before`), with `days_late`, the requisition ETag and `can_receive` (whether the caller may receive the line; `receivable=true` keeps only those). |
| `GET goods-receipts` | Goods receipt register across requisitions (`state`, `q`, `receivable`, `received_at_after`/`received_at_before`: half-open window, a date is midnight in the server time zone, a datetime needs an offset), each row with `can_receive`. |
| `GET requisitions/{id}` | Detail with `access`, `receiving` summary, `approval`, `is_overdue` and the `can_*` flags the UI uses. |

### Drafting and collaboration
| Method & Path | Purpose |
|---|---|
| `PATCH requisitions/{id}/draft` | Edit the draft header. |
| `GET/POST requisitions/{id}/items`, `…/items/draft`, `PATCH/DELETE …/items/{item_id}` | Lines. |
| `POST requisitions/{id}/actions/apply-line-changes` | Batch of live-sheet cell changes. |
| `POST requisitions/{id}/actions/duplicate` | New draft from this requisition (repeat order), owned by the caller; needs `procurement.request` and read access; replaced lines are left out. |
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
| `POST goods-receipts/actions/record-delivery` | One physical delivery for up to 20 requisitions: one GRN each, all or nothing, evidence included. `multipart/form-data`: `delivery` (JSON text: `received_at`, `parts` with their own `if_match`, lines and optional extra `document_ids`), `file` (the proof of delivery, sent once) and `document_type` (a proof-of-delivery type). Under each requisition's lock, after its access and version checks, the proof is filed on that requisition (an unused copy left by an earlier attempt is reused) and its GRN recorded, in one transaction; a refused delivery leaves no receipt, no document and no stored file. |
| `POST requisitions/{id}/actions/close-remaining` | Stop expecting the outstanding units of some lines (`item_ids`) or all: `reason_code`, reason and the supplier's or company's document (`document_ids`, required). The requisition becomes received if nothing else is open; closing every line when nothing arrived is refused (cancel instead). |
| `POST requisitions/{id}/items/{item_id}/actions/replace` | Replace a line that cannot be supplied: closes its outstanding units (`reason_code`) and adds `replacement` linked to it; reason and documents required; increments `amendment_number`. |
| `POST requisitions/{id}/actions/amend-order` | Change order (submitted, ordered, received): new quantities, new lines, reason and the change order or supplier notice (required). Cannot go below received + closed units or the allocated quantity and value. |
| `POST requisitions/{id}/actions/revise-prices` | Prices that arrive later: reason and the invoice, quotation or confirmation (required). |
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
their own change. With the shared Teams flow configured, the same recipients also get a Teams card per event
(`procurement.*`: requisition number, status, supplier, total, needed-by date; never the typed reason or note)
(`core/websocket/features/teams_delivery/docs/power-automate.md`).

---

## 4. Private requisitions: ownership, sharing and roles

Requisitions are private. A requisition belongs to its creator and is seen only by the people it concerns; it is
no longer readable by every lab coordinator. Three permissions open the procurement pages
(`core/users/permissions.py`, matrix in `docs/architecture/access-matrix.md`):

| Permission | Held by | Grants |
|---|---|---|
| `procurement.request` | Lab Coordinator (and so Administrator) | Raise requisitions; be invited as a collaborator. |
| `procurement.receive` | Storekeeper (new `storekeeper` role, assigned through a URS group) | Read every requisition once it has been sent, attach evidence, record and void goods receipts and loan returns. No other action. |
| `procurement.view_all` | Lab Administrator | Read every requisition, drafts included, read only (audit, and requisitions whose creator left). |

`finance.manage` no longer touches requisitions: it covers expenses and finance reports only. The aggregated
procurement cash flow in finance analytics stays an aggregate and is unchanged.

On each requisition the caller then holds one access role (`access.role` on the detail):

| Who | Read | Act (status, references, prices, payments, allocations, amendments, close remaining, replace a line, draft edits) | Receive (documents, receipts, loan return) | Manage collaborators |
|---|---|---|---|---|
| Creator (`owner`) | Yes | Yes | Yes | Yes |
| Invited `editor` | Yes | Yes | Yes | Leave only |
| Invited `viewer` | Yes | No | No | Leave only |
| Chosen `approver` (pending or decided request) | Yes | Decide the approval only | No | No |
| Storekeeper (`receiver`), once sent | Yes | No | Yes | No |
| Administrator (`auditor`) | Yes | No | No | Only when the creator is missing or inactive (hand over) |
| Anyone else | 404: the requisition's existence is not disclosed | | | |
| Superuser | Yes | Yes (break-glass) | Yes | Yes |

- One visibility rule (`queries/visibility.py`) scopes the register, its summary, the awaiting-delivery lines,
  the goods-receipt register and the live channel; one capability check
  (`application/collaboration.py: require_requisition_capability`) guards every endpoint under
  `requisitions/{id}` and `requisition-items/{id}` before the view runs, and `record_goods_receipt` repeats it
  under the requisition lock, so a multi-requisition delivery with one part the caller cannot see is refused
  with 404 and records nothing.
- Cannot read → 404. Can read but not do → 403. `access` adds `can_read`, `can_act` and `can_receive`, which the
  UI uses to hide actions; the server stays authoritative.
- Collaborators must hold `procurement.request`. An invitation grants access to this one requisition.
- A requisition whose creator is missing or inactive has no owner. An administrator invites a successor as an
  editor, who carries it on.
- API keys (when enabled) read every requisition, as before.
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
| `GET /api/labs/requisitions/{id}` | Adds `owner`, `access` (`role`, `can_edit_draft`, `can_manage_collaborators`, `can_read`, `can_act`, `can_receive`) and `collaborator_count`. |
| `GET /api/labs/requisitions/{id}/collaborators` | Owner, the caller's access and the collaborators. |
| `PUT /api/labs/requisitions/{id}/collaborators/{user_id}` | Invite or change the role (`editor`, `viewer`); idempotent. Creator only. |
| `DELETE /api/labs/requisitions/{id}/collaborators/{user_id}` | Revoke (creator) or leave (the collaborator); idempotent. |
| `GET /api/labs/requisitions/{id}/collaborator-candidates?q=` | Up to 20 active users holding `procurement.request` who can be invited. |
| `POST /api/labs/requisitions/{id}/actions/report-presence` | Heartbeat while the requisition is open: returns the current `version` and who was seen in the last 30 seconds, and which line cell each of them has selected (`editing_item_id`, `editing_field`, `is_typing`; `leaving: true` drops the caller at once). Never locks the requisition. |
| `POST /api/labs/requisitions/{id}/actions/apply-line-changes` | Saves several draft line changes in one transaction (sheet paste, clear, undo): `updates` (`item_id`, `version`, fields), `creates`, `deletes` (`item_id`, `version`); at most 200 in all, each line once. Owner and Editors only. A change on a stale version, a removed line or a line that can no longer change is returned in `conflicts` (`changed`, `removed`, `locked`, with the current line) and the rest is saved; an invalid value rejects the whole request with 422. Announced once. |
| `GET /api/labs/requisitions/{id}/line-cell-changes` | Who last changed each cell of the current lines and when (`item_id`, `field`, `actor`, `changed_at`, `is_creation`), derived from the audit trail's line snapshots. Same read access as the requisition. |
| `WS /ws/requisitions/{id}/?token=` | Live channel (read only). Admits active users who may read the requisition (section 4) while it exists. |

### Live editing

The draft's lines can be edited as a sheet by several people at once. A single cell is saved as its own `PATCH`
carrying the line's ETag; pastes, clears and undo of several cells go through `apply-line-changes`, where every
change still carries its line version. Concurrency therefore stays with the row lock and the version check above. The
socket only announces:

- `requisition.changed` after each audited write commits: `version`, `action`, `item_id`, `item_ids` and `actor`
  `{id, username, display_name}`. A batch announces once with action `batch` and every line it touched (`item_id` is set only when it
  touched one). It never carries field values: clients refetch through the HTTP API. A write that rolls back
  announces nothing.
- `requisition.presence` when the people online, the cells they have selected, or whether they are typing changes.
  Every person (`online`, `editing[].user`) is the standard user relation `{id, username, display_name}`.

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
