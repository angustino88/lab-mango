# Design: Bench downtime on the booking calendar

- Tier: T2 (public API contract, who may read downtime)
- Status: Implemented on branch `claude/tender-pasteur-g20bks`; needs human approval before merge.
- Builds on: [resource status and downtime](resource-status-and-downtime.md),
  [downtime open to lab operators](downtime-lab-operator-booking-access.md).
- Scope: `core/labs/features/bench_bookings/{queries/bench_downtimes.py,api}`. No model, migration or permission change.

## Problem

Every Labs role books benches, but only lab operators may read `GET /api/labs/downtimes`. On the booking calendar a
member therefore sees a bench in maintenance as free time, picks a slot, and is refused when they submit it.

## Decision

A new read, `GET /api/labs/benches/downtimes`, returns the downtime windows that cover the asked benches (the window
of the bench, of its station or of its room) in a period. It uses `BENCH_BOOKING_ACCESS`
(`bench_booking.manage_own`): whoever may book a bench may see when it is down.

It never returns `notes`, who recorded or ended the window, equipment windows, or names of rooms and stations.

### What members can see that they could not see before (for the owner to approve)

Members already get the scope, condition, reason, end and operator-only flag of a window, one booking attempt at a
time, from a refused booking or `POST /api/labs/bench-bookings/actions/check`, also for past periods. New here:

1. All of that at once, for 20 benches and 62 days in one request, instead of by trying periods.
2. Every window. The refusal names only the first one it meets (bench, then station, then room).
3. The exact start and end, also for windows that have ended (for example an old safety hold), however far back.
4. The window's `id`. Lab operators' clients use it to open the full record; the register itself stays `403` for
   members. Ids are sequential, so gaps hint at how many windows exist.

| Alternative | Why not |
|---|---|
| Open `GET /api/labs/downtimes` to members | Exposes free-text notes, people and equipment faults |
| Use `GET /api/labs/benches/availability` | Leaves out a bench that is busy for the whole window, merges a booking that touches a downtime into one block, and stops at 14 days (a month view needs 42) |
| Drop fields from the existing endpoint by role | One route with two response shapes; a later field would leak by default |

## Contract

| Query | Notes |
|---|---|
| `bench_id` | Required. Comma list, at most 20 |
| `starts_at`, `ends_at` | Required. RFC 3339 with offset, `[starts_at, ends_at)`, at most 62 days |

`200`: `{"data": {"window_starts_at", "window_ends_at", "is_truncated", "downtimes": [{"id", "bench_ids", "scope",
"condition", "reason", "booking_access", "starts_at", "ends_at"}]}}`. One object, not a page: the answer is bounded
(200 windows) and is drawn as a whole, like `benches/availability`. Errors: `400`, `401`, `403`.

Additive (VER-2 non-breaking): no route, field or code was changed or removed.

| Rule | Mechanism | Result |
|---|---|---|
| SEC-1, SAF-1 | `BENCH_BOOKING_ACCESS` | pass |
| QRY-1, COL-4 (unknown parameter is `400`) | `validate_query` | pass |
| QRY-4 (offset required) | `QueryDateTimeField` | pass |
| QRY-5 (range names) | `starts_at` and `ends_at` name one window, as on `benches/availability`, not a range filter on one field | pass |
| ENU-1, NAM-2, NAM-3 | `ChoiceReferenceSerializer`; `is_truncated`; `_at` | pass |
| REL-3, REL-15 (nested object with an `id`) | `BenchDowntime` is an `@embedded_resource`, not a relation | pass |
| REL-16 (ids to join by) | `bench_ids`: the client already holds the benches | pass |
| PRF-1, PRF-2 | Hard cap; two queries, only the needed columns, pinned by a test | pass |
| DOC-2 | `ProjectAutoSchema` | pass |

## Rollout

1. Deploy the backend first. The frontend calendar then reads this route for every role.
2. A frontend that is ahead of its backend shows "Unable to load the full schedule" on the calendar; bookings still
   appear.
3. Rollback: revert the frontend first, then this change. There is no data to undo.

## Residual risks

- **More is visible to members** than before; see the list above. The reason is a fixed list, never free text.
- **Past windows use the current place.** A bench moved from room A to room B yesterday shows B's downtime for last
  week and not A's. Bookings are for the future, so this affects only how the past looks.
- **Shared cap.** The 200 windows are for all asked benches together. The calendar says that the schedule is
  incomplete when `is_truncated` is true.
- **Index use** is reasoned, not measured: the query filters on `downtime_resource_start_idx`.
