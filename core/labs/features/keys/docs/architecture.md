# Key lockers: architecture

## Scope and decisions

A physical key opens a cabinet, rack, room or other asset; a slot is where that key lives. People reserve a
specific key independently of bench bookings, and reservations are confirmed immediately. The locker still
authenticates people by card or face; Lab Mango stores neither biometric records nor card credentials.

Decisions:

- **Access.** A dedicated permission, `key_booking.manage_own` (Lab Coordinator and above, not Lab Member), gates reading and reserving.
  Everything physical (inventory, custody, audit) needs `lab_operations.manage`. Access policies:
  `KEY_BOOKING_ACCESS`, `KEY_INVENTORY_ACCESS` (coordinators and admins read, operators write), `KEY_OPERATIONS_ACCESS`. None
  admits API keys: every write is attributed to a person.
- **Scope.** Inventory is shared across the lab, like benches: every Labs role sees all lockers and when
  keys are taken. A locker can be tied to a `Room` (optional, `SET_NULL`). Names of holders and reservation
  owners are shown only to operators and to the person concerned.
- **Limits.** Duration, horizon, per-person cap and walk-in length are settings (see [spec](spec.md)), so a
  single person cannot reserve a key indefinitely or hold every key.
- **People.** Bookings, loans and events reference users with `SET_NULL` and keep a name snapshot, so user
  accounts can be deleted without losing history and a renamed user does not rewrite it.

## Layout

```text
core/labs/models/keys/        locker.py, key.py, booking.py, loan.py, audit.py
core/labs/features/keys/
  application/                inventory.py, bookings.py, custody.py, policies.py, audit.py, idempotent_writes.py
  queries/                    lockers.py (board), bookings.py (reservations, loans, events)
  api/                        views.py, serializers.py, urls.py
  contracts.py exceptions.py public.py urls.py
  tests/                      api/, application/, test_public.py
```

Cross-owner read: `create_key_locker` loads a `Room` (owned by the locations feature) by id to link it. It
reads only; there is no write to rooms.

## Invariants and race guards

| Rule | Guard |
|---|---|
| Active reservations of a key never overlap (half-open intervals; back-to-back allowed) | Exclusion constraint `key_booking_no_overlap` (GiST, `btree_gist`) |
| At most one open checkout per key | Partial unique index `key_loan_one_open` |
| A reservation is collected at most once | One-to-one `KeyLoan.booking` |
| Booking vs checkout vs disable vs loss on one key | `SELECT … FOR UPDATE` on the `LabKey` row; lock order is always key row, then booking or loan rows |
| Per-person reservation cap with parallel requests on different keys | Transaction advisory lock per owner |
| Stale or repeated return | Loan row lock; a closed loan is a 409 |
| Locker names, key codes, one key per slot | Unique constraints, translated to `key_inventory_conflict` |
| Retried POST does not double-write | `KeyWriteReceipt` per (actor, Idempotency-Key), advisory lock, 24 h |

Constraint failures are classified by name in `atomic_command`; other integrity errors propagate.

## Reads

The locker board (`get_key_locker_board`) runs a constant number of queries (locker, slots with keys, open
loans, reservations) and returns reservations only up to `days` ahead (max 31). Lists are paginated (max 100).
The UI polls the board every 20 seconds.

## State

For a reservation from 09:00 to 12:00 the key shows as reserved from 09:00. Collecting it at 09:15 opens a loan
due at 12:00; after 12:00 the loan is overdue until its return is recorded. While a loan is overdue, no
reservation may start within `KEY_OVERDUE_HOLD_MINUTES` from now. An early return closes custody but keeps
the reserved interval.

## Rollout

1. Apply `labs.0001_initial` (the key tables are folded into it; additive: new tables only).
2. Deploy the API, then Beauty. Pilot one empty locker and verify each slot with a coordinator.
3. If the UI must be rolled back, hide the page; loan and event records remain.
4. Locker hardware reports through a vendor adapter, a durable inbox and a review queue (simulator implemented, Cykeo pending its API documents): see [locker integration](locker-integration.md).
