# Manual locker operation

The Keys page at /keys manages physical keys independently from bench bookings.
An authenticated user with Labs permissions can see the shared inventory and reserve for themselves.
The existing lab_operations.manage grant allows operators to manage inventory, cancel bookings,
see borrower names and record physical movements. No role grants change.

## Setup and use

Apply the labs migration 0002_key_management before serving the feature.
Add a locker with its location and actual capacity (20 by default). Select each empty
slot and assign a unique key code only after checking the key is physically present.
Assignments are permanent in this version. Disable an unused key to stop reservations.

Users select a key and a time range. A successful save confirms the booking immediately.
The locker performs card or face authentication independently. A coordinator verifies the
actual holder before recording collection against the active reservation. For walk-ins,
record the verified holder and expected return before the next reservation.
Record return only after confirming the key is in its assigned slot. An overdue loan
remains open. An early return leaves the original booking window protected until its end.

## API and guarantees

GET /api/labs/keys returns the current inventory and unexpired reservations.
Only operators receive the most recent 100 events. POST to the same path with
a fresh request_id UUID for each distinct action. Repeat the identical payload to retry.

| Action | Additional fields |
|---|---|
| locker | name, location, count |
| assign | slot, code, name, category |
| toggle | slot, enabled |
| book | slot, start, end |
| cancel | slot, booking |
| checkout | slot, booking or the pair holder and due |
| return | slot, loan |

Use database IDs and ISO timestamps with offsets. Commands lock the affected slot.
A PostgreSQL exclusion constraint protects half-open reservation intervals.
A partial unique index permits one unreturned loan per key. Presence is derived
from the open loan. A stale return cannot close a subsequent loan.

## Hardware boundary

Manual records cannot verify sensor state. Do not send RFID or biometric data to this API.
Future device ingestion needs authenticated device events, stable vendor IDs, external identity
mapping and reconciliation of unknown or out-of-order movements. The manual workflow rejects
conflicting movements, so device observations must be stored separately before matching bookings.

See [Connecting a physical key locker](locker-integration.md) for current API examples, vendor requirements and the proposed pilot.
