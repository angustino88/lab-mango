# Cabinet and rack key management

## Scope and decisions

A physical key opens a cabinet, rack, room or other asset. A slot identifies the position where that key belongs. Users reserve a specific key independently of any bench reservation. Confirmation is immediate. The locker continues to authenticate people by card or face. Lab Mango stores neither biometric records nor card credentials.

The initial deployment assumes a shared lab inventory and a configurable locker capacity starting at 20. Confirm physical numbering during commissioning. Coordinators and administrators provision lockers and record manual movements through the existing lab operations permission. Confirm the operator assignment and shared visibility before rollout.

## Architecture

```mermaid
flowchart LR
  UI[Beauty /keys] -->|GET snapshot| Q[Django queries]
  UI -->|POST command and request UUID| C[Authenticated command handler]
  C -->|transaction and slot lock| P[(PostgreSQL)]
  Q -->|permission filtered| P
  Device[Future vendor events] -.-> Inbox[Durable device inbox]
  Inbox -.-> Match[Identity and slot reconciliation]
  Match -.-> C
  Match -.-> Review[Discrepancy review]
```

The Labs feature owns inventory, bookings and physical loans in one database transaction boundary. React uses the existing authenticated API client. Only the server decides who can perform each action. All readers must have Labs access. Booking ownership comes from the authenticated user. Operators see custody details and the latest 100 events. Other borrowers see busy intervals and their own booking details.

## Storage and invariants

| Record | Identity and constraints | Changes |
|---|---|---|
| KeyLocker | Unique name and location metadata | Create with 1–500 numbered slots atomically |
| KeySlot | Unique locker and number | Remains in place throughout collection |
| LabKey | Unique code, one-to-one home slot | Assign a present key once, enable or disable when idle |
| KeyBooking | Key, owner, start, end, cancellation flag | Reserve, cancel before collection, expire by time |
| KeyLoan | Key, optional unique booking, holder, collection, due and return times | Open on collection and close on verified return |
| KeyEvent | Unique client request UUID, actor, action, slot, timestamp, details | Append on successful commands only |

Use timezone-aware timestamps. PostgreSQL excludes overlapping uncancelled time ranges for each key with GiST and btree_gist. The interval includes its start and excludes its end. A partial unique index allows a single open loan per key. Lock the slot before checking any booking or movement. A repeated request UUID with the same actor and payload replays success. Reject changed payloads and roll back failed events.

## State and failure handling

For a reservation from 09:00 to 12:00 the slot becomes reserved at 09:00. Recording collection at 09:15 opens a loan due at 12:00. At noon that loan becomes overdue until someone records the return. An early return closes custody while retaining the reserved interval. A later reservation cannot authorize collection while the prior loan remains open.

A walk-in requires an operator, a verified holder and a future due time clear of reservations. Reject an outdated return if its loan ID differs from the current loan. Disable only an idle key. A failed save leaves the previous state intact. Refresh after conflict. A stale screen never overrides database checks.

## Delivery and verification

1. Apply the additive migration to a fresh test database and exercise inventory creation, duplicate codes and occupied slots.
2. Exercise simultaneous requests, adjacent bookings, cancellations, overdue collection and stale return attempts. Verify member privacy and operator actions.
3. Deploy the API before the UI. Pilot one empty locker, verify each slot with a coordinator, then enable use. If UI rollout fails, hide the page and preserve all loan and event records.
4. Validate device capabilities before choosing webhook or polling transport. Deduplicate by device and event ID, store observation and receipt times, map external identities and compare snapshots. Retain unknown removals, wrong-slot returns and out-of-order events for reconciliation. Never infer the holder from a booking alone.
5. Review access, audit retention and query size before broader deployment. For larger fleets scope reads to a locker and date window. Notifications, device simulation and automatic synchronization remain follow-up work.
