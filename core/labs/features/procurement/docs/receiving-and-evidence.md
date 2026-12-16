# Equipment Intake: Goods Receipt, Evidence Documents and Corrections

> Status: Implemented on branch `claude/beautiful-dirac-fwal2u` (2026-11-30) · Risk tier T2 (schema, money, API,
> append-only triggers) · Owner: Labs / Procurement · Human approval required before merge and deploy.

## 1. Problem

Requisitions were used to track equipment entering the lab, but the system could not prove that goods were
received: there was no goods receipt, no attached documents, the status could be set to `received` at creation,
lines could be added to ordered requisitions, and only draft edits were audited. Equipment intake also often has no
known price when the goods arrive (donations, framework contracts, invoice later).

## 2. Practice this design follows

| Practice | Where it comes from | How it is applied here |
| --- | --- | --- |
| PO → Goods Receipt Note (GRN) → Invoice ("three-way match") | Standard ERP procurement (SAP MM, Oracle, Odoo) | `Requisition` (PO) → `GoodsReceipt` (GRN, partial deliveries) → invoice as a document + price revision |
| Receipt backed by proof of delivery | Internal-control / audit practice | A GRN needs ≥ 1 delivery note, signed goods receipt, handover record, inspection report or photo, on every channel |
| Change orders backed by the counterparty's document | Purchase-order change control (ERP change orders, ISO 9001 §8.5.6 control of changes) | Closing lines, replacing a line, amending quantities and revising prices each cite ≥ 1 supplier or company notice, change order, confirmation, quotation, invoice, contract or correction record (`ORDER_CHANGE_EVIDENCE_TYPES`); the audit event records each SHA-256 |
| Accepted vs rejected quantity | Incoming inspection (ISO 9001 §8.6, ISO/IEC 17025 §6.4 equipment acceptance) | Each GRN line records accepted and rejected units; only accepted units count and can become lab assets |
| Equipment traceability | ISO/IEC 17025 §6.4.13 equipment records | Supplier serial numbers per GRN line; resources allocated only against accepted units |
| Documented information is protected and retained | ISO 9001 §7.5.3 | Documents are never deleted; SHA-256 fingerprint recorded at upload and re-verified on download |
| Audit trail: attributable, contemporaneous, original, enduring (ALCOA+) | GxP data integrity, 21 CFR Part 11 §11.10(e) | Every change appends a hash-chained audit event with actor, time, reason and before/after values |
| Corrections by reversal, not deletion | Accounting (reversal entries), GMP "void with reason" | GRNs and documents are *voided* with a mandatory reason; status and quantities are recomputed |
| Optimistic concurrency | HTTP RFC 9110 `If-Match` / strong ETags | Lifecycle, receipt, void and repricing writes require the current requisition ETag |
| Tamper evidence | Hash chains (as in Certificate Transparency / ledger databases) | `event_hash = sha256(prev_hash ‖ canonical JSON)`; `GET …/audit-integrity` recomputes it |

## 3. Role of Lab Mango: request and receive, not buy

Lab Mango is an internal system between the lab and the company. Buying from vendors (sourcing, PO, payment)
happens in the **company procurement system**. Lab Mango therefore records:

| Lab Mango does | Company procurement system does |
| --- | --- |
| Drafts the requisition (lines, purpose, priority, estimated price, needed-by date, suggested supplier) | Approves, sources, issues the PO to the vendor, pays the vendor |
| Prints the requisition form (`GET …/request-form`, `LM-PR-xxxxx`) and marks it *sent to company* | Returns the request for revision or rejects it |
| Records the company references: request/ticket number, PO number, vendor | — |
| Receives the goods (GRN), checks deviations, prints the goods-receipt record for signature | Uses the signed record to match PO and invoice (three-way match) before paying |
| Registers the received equipment as lab resources | — |

Payments (`…/transactions`) are kept for compatibility but are company data; the owner decides whether the lab
keeps recording them (open question).

## 3a. Sourcing channels

Goods reach the lab through one of several channels (`Requisition.sourcing_channel`, chosen while the request is a
draft and audited). The rules that differ live in one table, `application/channels.py`; receiving, deviations,
evidence, voids, price revisions, allocation and the audit chain are shared. There is no "force" path.

| Channel | Path | Evidence required before leaving draft |
| --- | --- | --- |
| `company_procurement` (default; all existing data) | draft → submitted → ordered → received | — (company PO recorded later) |
| `direct_purchase` | draft → ordered ("Ordered by lab") → received | quotation, purchase order, order confirmation or contract |
| `donation` | draft → ordered ("Donation accepted") → received | donation agreement or contract |
| `internal_transfer` | draft → ordered ("Transfer approved") → received | internal transfer record, and where the goods come from |
| `loan` | draft → ordered ("Loan agreed") → received | loan agreement or contract, and `loan_return_date` |

Every channel requires a purpose on each line before leaving draft. The API returns the channel (`channel`),
channel-specific status and action labels, the lifecycle stages, the counterparty wording (vendor, donor, source
unit, lender) and the commitment evidence, so the UI follows the policy. The printed request form and goods-receipt
record use the channel's title and signature blocks. The company request number applies to company procurement only.

**Internal transfers.** A transfer says where the goods come from, as one of three kinds (only one at a time):

* a department from the organisation's list, optionally one of its groups (`source_department_id`,
  `source_group_id`; a group alone names its department; choices from `GET requisitions/source-units`);
* a Lab Mango user (`source_user_id`; `GET requisitions/source-people?q=` searches active users);
* a team or person outside Lab Mango, typed in (`source_name`, up to 255 characters).

Departments, groups and users must be active when chosen. Sending any source field replaces the whole source;
leaving the transfer channel drops it (database checks `requisition_source_only_for_transfers`,
`requisition_source_group_has_department`, `requisition_source_single_kind`). The source's label ("EDS · EDS1",
the user's name or the typed name) is kept in `supplier`, so every screen and the printed forms show it as "Comes
from", and the references cannot retype it. A transfer cannot be approved without a source. The register and its
summary filter by `source_department`, `source_group` and `source_user`; typed names are found by the search.

**Storekeepers raise transfers.** Someone with `procurement.receive` but not `procurement.request` may create (or
duplicate) an internal transfer and nothing else (`requisition_channel_forbidden`, 403), and cannot switch the
draft to another channel. Because the same person will receive the goods, such a transfer always needs an approval
by a `requisition.approve` holder who did not edit the draft before it is committed (segregation of duties),
whether or not `PROCUREMENT_APPROVAL_REQUIRED` is on.

## 4. Lifecycle

```mermaid
stateDiagram-v2
  [*] --> draft
  draft --> submitted: send to company (≥ 1 line, every line has a purpose)
  submitted --> draft: returned by company + reason + notice
  submitted --> ordered: company placed the PO (PO number, vendor, the PO document)
  submitted --> ordered: first accepted delivery (automatic)
  draft --> cancelled: + reason
  submitted --> cancelled: rejected by company + reason + notice
  ordered --> cancelled: + reason + notice, no active GRN, no allocations
  ordered --> received: GRNs accept every requested unit (automatic)
  ordered --> received: close remaining units + reason
  received --> ordered: void a GRN or amend the order upwards + reason (automatic)
  received --> returned: loan only, return record attached
  cancelled --> [*]
  returned --> [*]
```

* A request is created as a draft only; `received` cannot be requested at all.
* Only drafts are editable (header, lines). Once sent, the request content is fixed; the company returns it to
  draft if it must change. Company references are recorded with `actions/update-references` (correcting an
  already recorded reference requires a reason).
* Goods may arrive before the company reports its PO number, so a submitted request can be received directly.
* Prices may be unknown: `total` is optional on create (0.00), `unit_price = 0` means "not yet known" (M5).
  `receiving.pricing_status` reports `unpriced` / `partially_priced` / `priced`. Prices that arrive later are
  recorded with `actions/revise-prices` (ordered or received requisitions, reason and the invoice, quotation or
  confirmation required, audited, cannot drop a line below its allocated acquisition cost).
* A requisition holds at most 500 lines (`MAX_REQUISITION_LINES`); every path that adds lines (create, the sheet,
  amendments, replacements) enforces it, so the unpaginated line list always holds every line.

### 4a. Lines that will not come, and replacements

When the supplier or the company says an item is out of stock, has no vendor or is discontinued, the lab records it
with the counterparty's document (upload it first, type `supplier_notice` or another order-change type):

* **Close lines** (`actions/close-remaining`, `item_ids` for some lines or empty for all): a reason code
  (`out_of_stock`, `no_vendor`, `discontinued`, `short_delivery`, `supplier_cancelled`, `not_needed`, `other`),
  a reason and the notice. The outstanding units go to `quantity_closed` and the code to `close_reason`. Allowed
  before anything arrived as long as one line stays open or something was received; closing every line of a
  requisition that received nothing is refused (cancel it instead).
* **Replace a line** (`items/{item_id}/actions/replace`): the original's outstanding units are closed with the
  reason code, and the replacement line is added with `replaces` pointing at it. What already arrived on the
  original stays. The order's `amendment_number` increments, and one `replace` audit event records both lines and
  the documents. Lines report `replaces_id` and `replaced_by`, and the screens show "Replaces …" / "Replaced by …".
* **Duplicate** (`actions/duplicate`): a new draft owned by the caller, with the header and lines as they stand
  (replaced lines left out); dates, references, receipts and documents are not copied.

## 5. Intake procedure (user view)

1. Create the request (lines with purpose, needed-by date; supplier and price optional), print the request form
   and **send it to the company** (`draft → submitted`, optionally with the company request number).
2. When the company confirms it ordered, record the **PO number and vendor** (`submitted → ordered`).
3. When goods arrive, **upload evidence** (`POST …/documents`, multipart): delivery note, signed receipt, photos.
4. **Record the goods receipt** (`POST …/receipts`, `If-Match`): received time, delivery note number, per line
   accepted/rejected units and serial numbers, and the ids of the uploaded evidence. Partial deliveries create
   further GRNs; the requisition becomes `received` when every ordered unit is accepted.
5. **Register the equipment** (`POST /requisition-items/{id}/resources`) — allowed only for accepted units.
6. Print the goods-receipt record, have it signed, upload the scan and send it to company procurement.
7. Upload the invoice and, if needed, **revise prices** with the invoice reference as reason.

Mistakes are corrected by voiding (`…/documents/{id}/actions/void`, `…/receipts/{id}/actions/void`) with a reason
and the record behind the correction (`document_ids`: a correction / cancellation record, or the supplier's or
company's notice; never the document being voided). A GRN cannot be voided while its units are registered as
resources; the sole proof of delivery of an active GRN cannot be voided.

**Proof for every step.** Every step that commits, changes or reverses the order cites a document on the requisition:

| Step | Documents accepted (`document_ids`) |
| --- | --- |
| The company ordered (`submitted → ordered`) | purchase order, order confirmation or contract |
| Other channels' commitment (`draft → ordered`) | the channel's evidence (table in §3a), already attached |
| Receive goods | delivery note, signed receipt, photo … (linked to the GRN) |
| Close lines, replace a line, amend, revise prices | supplier / company notice, change order, confirmation, quotation, invoice, contract, correction |
| Return a sent request to draft; cancel a sent request | correction / cancellation record, supplier notice or change order |
| Void a GRN or a document; remove a resource link | correction / cancellation record, supplier notice or change order |
| Record a loan return | the return record |

Only cancelling a draft (never sent) needs no document, just the reason. The documents are listed in the audit event.

## 6. Goods that differ from the order

The ordered line is **never edited after ordering**: it is the commitment agreed with the supplier and part of the
evidence (ISO 9001 §8.6/§8.7 — nonconforming outputs are identified and dispositioned, not overwritten). What
actually arrived is recorded on the goods-receipt line:

| `discrepancy` | Meaning | Accepted units allowed? |
| --- | --- | --- |
| `none` | As ordered | Yes |
| `substitute` | Different brand/model accepted as equivalent (concession) | Yes, `received_description` or notes required |
| `spec_mismatch` | Same item, different specification | Yes (accept with deviation) or reject |
| `damaged` | Damaged on arrival | Usually rejected; minor damage may be accepted with notes |
| `wrong_item` | Not what was ordered | **No** — rejected and returned (DB check) |
| `over_delivery` | More than ordered | **No** — surplus is rejected (DB check) |
| `other` | Any other deviation | Yes, described |

Every deviation must state what arrived (`received_description`) or how it differs (`condition_notes`); a database
check enforces it. Rejected units do not count, so the line stays outstanding until a correct delivery arrives
(or the order is cancelled). Registered equipment is the physical unit that arrived, so the asset record carries
the real model while the requisition line keeps what was ordered. A formal change of the order itself (PO amendment
with supplier agreement) is a separate, not yet implemented command.

## 7. Printable goods-receipt record (biên bản giao nhận)

`GET …/receipts/{id}/record` renders an A4 PDF (Vietnamese / English) with order and delivery details, each line
(ordered vs accepted/rejected, serial numbers, deviation), the supporting documents with SHA-256, and signature
blocks for the delivering party, the receiving party and the inspector. Every page shows the **record fingerprint**
(`record_fingerprint` in the API): SHA-256 of the printed content, which excludes later events (void, signed scan)
so it stays stable after printing. A voided receipt prints with a "VOIDED" watermark.

Procedure: print → parties sign → upload the scan as a *Signed goods receipt* document with `receipt_id`
(`POST …/documents`). `signed_record_count` on the receipt shows how many signed copies are on file. The PDF is
generated on demand and not stored; the signed scan is the retained original. Fonts: DejaVu Sans (bundled, Bitstream
Vera licence in `api/fonts/`). Dependency: `reportlab` (pure Python; WeasyPrint was rejected because it needs
Cairo/Pango system libraries in the image).

## 8. Enforcement map

| Rule | Database | Application |
| --- | --- | --- |
| Audit events append-only | Trigger `labs_requisition_audit_append_only` (only `actor_id → NULL` allowed) | Hash chain under requisition row lock |
| Documents, GRNs never deleted; only void fields change; no un-void; no re-link | Trigger `labs_requisition_evidence_immutable` | Commands only write void fields |
| GRN lines immutable | Trigger `labs_goods_receipt_line_immutable` | — |
| Void needs reason | Check `*_void_consistent` | `_require_reason` (≥ 5 chars) |
| One active copy of a file per requisition | Partial unique `requisition_document_active_sha_uniq` | Pre-check → 409 |
| GRN numbering | Unique `(requisition, sequence)` | `max(sequence)+1` under requisition lock |
| Accepted ≤ ordered; allocations ≤ accepted | — (aggregate) | Requisition row lock serializes all writers |
| File type | — | Extension allowlist + magic-byte check, executables rejected, ≤ 25 MB |
| One delivery for several requisitions: all or nothing, evidence included | Transaction | The proof is sent once and filed on each requisition inside the delivery's transaction, after that requisition's access and version checks; stored files of a rolled-back delivery are deleted |
| Order changes cite the counterparty's document (close, replace, amend, reprice) | — | `require_change_evidence`: ≥ 1 active, non-receipt document of an order-change type on this requisition |
| The company's order cites its PO; steps back (cancel or return a sent request, void, remove a link) cite a correction record | — | `require_change_evidence` with `COMPANY_ORDER_EVIDENCE_TYPES`; `require_correction_evidence` (`CORRECTION_EVIDENCE_TYPES`, never the voided document) |
| A transfer names one source: a department (and its group), a user, or a typed-in name | Checks `requisition_source_only_for_transfers`, `requisition_source_group_has_department`, `requisition_source_single_kind`; PROTECT foreign keys | `resolve_transfer_source`: active units and users, group of the department; required before approval |
| A storekeeper's own requisition is always approved by someone else; receiving without requesting allows internal transfers only | — | `approval_required(requisition)` (creator holds `procurement.receive`); `require_channel_allowed` on create, duplicate and channel change |
| A closed line has a reason; a line never replaces itself | Checks `requisition_item_closed_has_reason`, `requisition_item_not_self_replacing` | Reason code validated; the replaced line is locked and must belong to the requisition |
| At most 500 lines per requisition | — | `require_line_capacity` on every path that adds lines |
| Who may receive: owner, editors and storekeepers (`procurement.receive`, sent requisitions only) | — | `require_requisition_capability(..., RECEIVE)` before the view and again under the requisition lock in `record_goods_receipt` |

## 9. Known gaps and follow-ups (not done)

* ~~No endpoint to remove a resource allocation~~: done, `actions/release` (reason, audited).
* Antivirus scanning is not wired (the service-desk scanner lives in another app); integrity is re-verified on
  download. Recommended: ClamAV / object-store malware scanning and S3 Object Lock (WORM) for the documents bucket.
* A PostgreSQL superuser can bypass triggers; the hash chain then still detects the change. For stronger
  guarantees, periodically anchor `head_hash` outside the database (e.g. signed export, RFC 3161 timestamp).
* Approval with segregation of duties (requester ≠ approver, editors cannot approve) is implemented and optional
  (`PROCUREMENT_APPROVAL_REQUIRED`); it is always required for a requisition a storekeeper raised. Budget checks remain out of scope.
* No integration with the company procurement system: requests and signed records are exchanged as PDFs and the
  references are typed in. An API integration (push request, receive PO/status webhooks) needs the company system's
  interface.
* No electronic signature: confirmation is a signed paper/scan matched by fingerprint. A qualified e-signature
  (e.g. PAdES via a Vietnamese CA, under Law on E-Transactions 2023) would remove the scan step.
* ~~PO amendment~~: done, `actions/amend-order` (quantities and new lines, reason, the change order or supplier
  notice is required, `amendment_number` increments). Price-only changes still use `actions/revise-prices`.
* Existing allocations on drafts (created before this change) are kept; new allocations require received units.
* Also done: close remaining quantity, one delivery covering several requisitions (`record-delivery`), the
  awaiting-delivery list with overdue flags, loan returns, and notifications to collaborators.
