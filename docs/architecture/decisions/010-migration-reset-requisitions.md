# ADR 010 — Third migration reset: requisitions, goods receipts, no legacy paths

- Status: **Accepted by the repository owner** (2026-12-02: "the database is fresh and blank, remove all
  migrations and migrate again with initial, remove all legacy and backward compatibility")
- Date: 2026-12-02
- Risk: T2 (migration history and the API contract are compatibility surfaces, AGENTS rule 6)
- Scope: every app with migrations: `agents`, `labs`, `reference_data`, `routing`, `support_desk`, `users`,
  `websocket`

## Context

Procurement is renamed: a purchase request is a **requisition** (`RQN-000042`) and each delivery is a
**goods receipt** (`GRN-000042-01`). Models, tables, API paths and error codes change name
(`Purchase` → `Requisition`, `PurchaseReceipt` → `GoodsReceipt`, `/api/labs/purchases` →
`/api/labs/requisitions`). There is no deployed or shared database to keep, so, as in ADR 005 and ADR 006, the
history is regenerated instead of written as rename and data migrations.

## Decision

All migrations of all seven apps are deleted and regenerated with `makemigrations`. Cross-app foreign keys
split `agents`, `labs` and `support_desk` into `0001_initial` and `0002_initial`; the others have one file.

Hand-written operations carried over:

| Where | Operation |
|---|---|
| `labs.0001` (first) | `CREATE EXTENSION IF NOT EXISTS pg_trgm` and `btree_gist` (no-op reverse) |
| `labs.0002` (last) | append-only trigger on `labs_requisitionauditevent`; immutability triggers on `labs_requisitiondocument`, `labs_goodsreceipt`, `labs_goodsreceiptline`; seed of the four requisition priorities; seed of the v1 telemetry metrics |
| `support_desk.0001` (first) | `CREATE EXTENSION IF NOT EXISTS pg_trgm` |
| `support_desk.0002` (last) | `support_ticket_number_seq`; insert-only trigger on `support_desk_ticketactivity` |
| `users.0001` (last) | append-only trigger on `users_roleauditevent` |

Dropped because they only rewrote existing rows: the slot-alert beat-row clean-up (`labs.0005`), the computing
activity value map (`labs.0008`) and the notification display-mode backfill (`websocket.0004`), together with
the test that exercised `labs.0005`.

## Consequences

- Every development database must be dropped and recreated, then `python manage.py migrate`.
- Clients must use the new API paths and names; there are no aliases for the old ones.
- Verified: `makemigrations --check` reports no changes; `migrate <app> zero` for `agents`, `support_desk`,
  `labs`, `users` and `migrate` round-trip; the database has both extensions, all eight triggers, the ticket
  sequence and the seed rows after `migrate`.
