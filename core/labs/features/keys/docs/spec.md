# Key lockers: manual operation

The Keys page (`/keys` in Beauty) manages physical keys separately from bench bookings. Reservations are
confirmed immediately. The locker still authenticates people by card or face; Lab Mango stores neither.

## Who can do what

| Capability | Permission | Roles |
|---|---|---|
| See lockers, keys and when keys are taken; reserve a key; cancel one's own reservations | `key_booking.manage_own` | Coordinator and above |
| Add lockers, assign and edit keys, record collection, return or loss, cancel anyone's reservation, read the audit trail | `lab_operations.manage` | Coordinator and above |

Users without a Labs role get 403. A member sees who holds or reserved a key only when it is themselves;
another member's reservation is a 404 on read and on cancel.

## Rules (defaults, set in Django settings)

| Setting | Default | Rule |
|---|---|---|
| `KEY_BOOKING_MIN_DURATION_MINUTES` | 15 | Shortest reservation |
| `KEY_BOOKING_MAX_DURATION_MINUTES` | 4320 (3 days) | Longest reservation |
| `KEY_BOOKING_MAX_HORIZON_DAYS` | 30 | Latest end of a reservation |
| `KEY_BOOKING_MAX_ACTIVE` | 5 | Unfinished reservations per person, across all keys |
| `KEY_WALK_IN_MAX_MINUTES` | 1440 (1 day) | Longest walk-in checkout |
| `KEY_EARLY_PICKUP_MINUTES` | 15 | How early a reservation can be collected |
| `KEY_OVERDUE_HOLD_MINUTES` | 60 | After an overdue key, no reservation may start within this time from now |

`GET /api/labs/key-bookings/policy` returns the values in force and whether the caller can manage keys.

## Operating the locker

1. Add a locker with its name, optional room and location, and its real slot count (1–500).
2. Assign a key to each slot after checking that the key is physically there. Codes are stored upper case and are unique.
3. Members reserve keys. A coordinator checks the person's identity, then records collection against the
   active reservation (up to 15 minutes early). The loan is due when the reservation ends.
4. For a walk-in, record the person (a user account or a name) and a return time before the next reservation.
5. Record the return after the key is back in its slot. A second return of the same checkout is a 409, so a
   stale screen never closes a later loan.
6. A lost key: record it with *mark lost*. The key is disabled and its upcoming reservations are cancelled.
7. Disabling a key with upcoming reservations needs `cancel_bookings: true`, which cancels them in the same
   transaction. A key that is out can be disabled.

## API

| Method and path | Who | Purpose |
|---|---|---|
| `GET /api/labs/key-lockers` | members | Lockers with slot and key counts (paginated) |
| `POST /api/labs/key-lockers` | operators | Add a locker `{name, slot_count, location?, room_id?}` |
| `GET /api/labs/key-lockers/{id}?days=14` | members | Slots, keys, open checkouts and reservations up to `days` ahead (max 31) |
| `POST /api/labs/lab-keys` | operators | Assign a key `{slot_id, code, name, category?}` |
| `GET`, `PATCH /api/labs/lab-keys/{id}` | operators | Read; rename, recategorize, enable or disable `{…, cancel_bookings?}` |
| `GET /api/labs/key-bookings?scope=mine\|all&include_past=` | members (`all`: operators) | Reservations (paginated) |
| `POST /api/labs/key-bookings` | members | Reserve `{key_id, starts_at, ends_at}` |
| `GET /api/labs/key-bookings/{id}` | owner or operators | One reservation |
| `POST /api/labs/key-bookings/{id}/actions/cancel` | owner or operators | Cancel; repeating it returns the cancelled reservation |
| `GET /api/labs/key-bookings/policy` | members | Limits in force |
| `GET`, `POST /api/labs/key-loans` | operators | Open checkouts; collect `{key_id, booking_id}` or walk-in `{key_id, due_at, holder_id or holder_name}` |
| `POST /api/labs/key-loans/{id}/actions/return` | operators | Record the return |
| `POST /api/labs/key-loans/{id}/actions/mark-lost` | operators | Record the key lost |
| `GET /api/labs/key-events?locker_id=` | operators | Audit trail, newest first (paginated) |

Every `POST` accepts an optional `Idempotency-Key` UUID header. A repeat with the same key and body returns
the first response with `Idempotency-Replayed: true`; the same key with a different body returns 422
`idempotency_key_reuse`. A failed write stores nothing, so the key can be retried.

Error codes: `key_booking_rejected` (422, detail `reason` with `code`: `key_disabled`, `starts_in_past`, `too_short`,
`too_long`, `beyond_horizon`, `too_many_active`, `key_checked_out`), `key_booking_overlap` (409),
`key_booking_not_cancellable` (409), `key_checkout_rejected` (422, detail `reason` with `code`: `key_disabled`,
`due_in_past`, `too_long`, `overlaps_booking`, `holder_missing`), `key_custody_conflict` (409),
`key_inventory_conflict` (409), `key_has_upcoming_bookings` (409), `permission_denied` (403).

## Hardware boundary

Manual records cannot verify sensor state. Locker controllers report through their own signed endpoint
(`POST /api/labs/key-devices/{id}/actions/report`), never through the manual endpoints above; operators see
devices and the review queue at `GET /api/labs/key-devices` and `GET /api/labs/key-device-observations`. No
RFID card numbers or biometric data are stored. See [Connecting a physical key locker](locker-integration.md).
