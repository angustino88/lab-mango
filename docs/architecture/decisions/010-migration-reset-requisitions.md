# ADR 010 — Third migration reset: requisitions, goods receipts, no legacy paths

- Status: **Accepted by the repository owner** (2026-12-02: "the database is fresh and blank, remove all
  migrations and migrate again with initial, remove all legacy and backward compatibility")
- Date: 2026-12-02
- Risk: T2 (migration history and the API contract are compatibility surfaces, AGENTS rule 6)
- Scope: every app with migrations: `agents`, `labs`, `reference_data`, `routing`, `service_desk` (was
  `support_desk`), `users`, `websocket`

## Context

Procurement is renamed: a purchase request is a **requisition** (`RQN-000042`) and each delivery is a
**goods receipt** (`GRN-000042-01`). Models, tables, API paths and error codes change name
(`Purchase` → `Requisition`, `PurchaseReceipt` → `GoodsReceipt`, `/api/labs/purchases` →
`/api/labs/requisitions`). There is no deployed or shared database to keep, so, as in ADR 005 and ADR 006, the
history is regenerated instead of written as rename and data migrations.

## Decision

All migrations of all seven apps are deleted and regenerated with `makemigrations`, **one app at a time in
dependency order** (`users`, `reference_data`, `routing`, `labs`, `agents`, `service_desk`, `websocket`), so
every app has exactly one `0001_initial`. Cross-app foreign keys only point one way (`labs`, `service_desk` and
`websocket` → `users`; `agents` → `labs`, `users`), so no split is needed. Running `makemigrations` for all apps
at once splits `agents`, `labs` and `service_desk` into `0001` and `0002`, as in ADR 005; do not do that.

Every hand-written operation that was not first goes last, after all tables and fields exist.

Hand-written operations carried over:

| Where | Operation |
|---|---|
| `labs.0001` (first) | `CREATE EXTENSION IF NOT EXISTS pg_trgm` and `btree_gist` (no-op reverse) |
| `labs.0001` (last) | append-only trigger on `labs_requisitionauditevent`; immutability triggers on `labs_requisitiondocument`, `labs_goodsreceipt`, `labs_goodsreceiptline`; seed of the four requisition priorities; seed of the v1 telemetry metrics |
| `service_desk.0001` (first) | `CREATE EXTENSION IF NOT EXISTS pg_trgm` |
| `service_desk.0001` (last) | `ticket_number_seq`; insert-only trigger on `service_desk_ticketactivity` |
| `users.0001` (last) | append-only trigger on `users_roleauditevent` |

Dropped because they only rewrote existing rows: the slot-alert beat-row clean-up (`labs.0005`), the computing
activity value map (`labs.0008`) and the notification display-mode backfill (`websocket.0004`), together with
the test that exercised `labs.0005`.

## Consequences

- Every development database must be dropped and recreated, then `python manage.py migrate`.
- Clients must use the new API paths and names; there are no aliases for the old ones.
- Verified (2026-12-03, one file per app): `makemigrations --check` reports no changes; on a fresh database
  `migrate`, `migrate <app> zero` for every app except `users`, and `migrate` again all succeed; the database
  has all eight triggers, the ticket sequence and the four requisition priorities afterwards.
