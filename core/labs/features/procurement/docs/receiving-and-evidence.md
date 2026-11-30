# Equipment Intake: Goods Receipt, Evidence Documents and Corrections

> Status: Implemented on branch `claude/beautiful-dirac-fwal2u` (2026-11-30) · Risk tier T2 (schema, money, API,
> append-only triggers) · Owner: Labs / Procurement · Human approval required before merge and deploy.

## 1. Problem

Purchases were used to track equipment entering the lab, but the system could not prove that goods were
received: there was no goods receipt, no attached documents, the status could be set to `received` at creation,
lines could be added to ordered purchases, and only draft edits were audited. Equipment intake also often has no
known price when the goods arrive (donations, framework contracts, invoice later).

## 2. Practice this design follows

| Practice | Where it comes from | How it is applied here |
| --- | --- | --- |
| PO → Goods Receipt Note (GRN) → Invoice ("three-way match") | Standard ERP procurement (SAP MM, Oracle, Odoo) | `Purchase` (PO) → `PurchaseReceipt` (GRN, partial deliveries) → invoice as a document + price revision |
| Receipt backed by proof of delivery | Internal-control / audit practice | A GRN needs ≥ 1 delivery note, signed goods receipt, handover record, inspection report or photo |
| Accepted vs rejected quantity | Incoming inspection (ISO 9001 §8.6, ISO/IEC 17025 §6.4 equipment acceptance) | Each GRN line records accepted and rejected units; only accepted units count and can become lab assets |
| Equipment traceability | ISO/IEC 17025 §6.4.13 equipment records | Supplier serial numbers per GRN line; resources allocated only against accepted units |
| Documented information is protected and retained | ISO 9001 §7.5.3 | Documents are never deleted; SHA-256 fingerprint recorded at upload and re-verified on download |
| Audit trail: attributable, contemporaneous, original, enduring (ALCOA+) | GxP data integrity, 21 CFR Part 11 §11.10(e) | Every change appends a hash-chained audit event with actor, time, reason and before/after values |
| Corrections by reversal, not deletion | Accounting (reversal entries), GMP "void with reason" | GRNs and documents are *voided* with a mandatory reason; status and quantities are recomputed |
| Optimistic concurrency | HTTP RFC 9110 `If-Match` / strong ETags | Lifecycle, receipt, void and repricing writes require the current purchase ETag |
| Tamper evidence | Hash chains (as in Certificate Transparency / ledger databases) | `event_hash = sha256(prev_hash ‖ canonical JSON)`; `GET …/audit-integrity` recomputes it |

## 3. Lifecycle

```mermaid
stateDiagram-v2
  [*] --> draft
  draft --> ordered: actions/change-status (≥ 1 line)
  draft --> cancelled: actions/change-status + reason
  ordered --> cancelled: + reason, no active GRN, no allocations
  ordered --> received: GRNs accept every ordered unit (automatic)
  received --> ordered: void a GRN + reason (automatic)
  cancelled --> [*]
```

* `received` and `cancelled` cannot be set at creation; `received` cannot be requested at all.
* Only drafts are editable (header, lines). An ordered purchase is a commitment: no new lines.
* Prices may be unknown: `total` is optional on create (0.00), `unit_price = 0` means "not yet known" (M5).
  `receiving.pricing_status` reports `unpriced` / `partially_priced` / `priced`. Prices that arrive later are
  recorded with `actions/revise-prices` (ordered or received purchases, reason required, audited, cannot drop a
  line below its allocated acquisition cost).

## 4. Intake procedure (user view)

1. Create the purchase (supplier, date, lines; price optional) and **place the order** (`draft → ordered`).
2. When goods arrive, **upload evidence** (`POST …/documents`, multipart): delivery note, signed receipt, photos.
3. **Record the goods receipt** (`POST …/receipts`, `If-Match`): received time, delivery note number, per line
   accepted/rejected units and serial numbers, and the ids of the uploaded evidence. Partial deliveries create
   further GRNs; the purchase becomes `received` when every ordered unit is accepted.
4. **Register the equipment** (`POST /purchase-items/{id}/resources`) — allowed only for accepted units.
5. Upload the invoice and, if needed, **revise prices** with the invoice reference as reason.

Mistakes are corrected by voiding (`…/documents/{id}/actions/void`, `…/receipts/{id}/actions/void`) with a reason.
A GRN cannot be voided while its units are registered as resources; the sole proof of delivery of an active GRN
cannot be voided.

## 5. Enforcement map

| Rule | Database | Application |
| --- | --- | --- |
| Audit events append-only | Trigger `labs_purchase_audit_append_only` (only `actor_id → NULL` allowed) | Hash chain under purchase row lock |
| Documents, GRNs never deleted; only void fields change; no un-void; no re-link | Trigger `labs_purchase_evidence_immutable` | Commands only write void fields |
| GRN lines immutable | Trigger `labs_purchase_receipt_line_immutable` | — |
| Void needs reason | Check `*_void_consistent` | `_require_reason` (≥ 5 chars) |
| One active copy of a file per purchase | Partial unique `purchase_document_active_sha_uniq` | Pre-check → 409 |
| GRN numbering | Unique `(purchase, sequence)` | `max(sequence)+1` under purchase lock |
| Accepted ≤ ordered; allocations ≤ accepted | — (aggregate) | Purchase row lock serializes all writers |
| File type | — | Extension allowlist + magic-byte check, executables rejected, ≤ 25 MB |

## 6. Known gaps and follow-ups (not done)

* No endpoint to remove a resource allocation, so a GRN with registered resources cannot be voided until such a
  correction command exists (it must itself be audited).
* Antivirus scanning is not wired (the support-desk scanner lives in another app); integrity is re-verified on
  download. Recommended: ClamAV / object-store malware scanning and S3 Object Lock (WORM) for the documents bucket.
* A PostgreSQL superuser can bypass triggers; the hash chain then still detects the change. For stronger
  guarantees, periodically anchor `head_hash` outside the database (e.g. signed export, RFC 3161 timestamp).
* Approval workflow (requester ≠ approver ≠ receiver, segregation of duties) and budget checks are out of scope.
* Existing allocations on drafts (created before this change) are kept; new allocations require received units.
