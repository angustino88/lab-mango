# Booking scheduling and fair use (roadmap P2.1 – P2.4): design note

Status: implemented on branch `claude/determined-ride-nnun4s`, **not approved for merge**. Tier T2 (migrations,
public API, booking concurrency, a public token-authenticated endpoint). Needs security and QA review and owner
approval. Roadmap: [professional-lab-management-roadmap.md](professional-lab-management-roadmap.md), section P2.

Owner decisions taken as defaults (each can be changed before merge):

| Item | Default taken | Why |
|---|---|---|
| D4 calendar scope | Read-only `.ics` feed and invites attached to booking e-mails. No two-way Outlook sync. | No new dependency or Graph permission (rules 7, 9). |
| D7 no-show consequence | Report only. No rule changes bookings or approval. | A consequence is a policy decision. |
| P2.3 check-in by QR | Not built. | Every bookable bench needs a computer today (`booking_policy.py`, `is_computing_required=True`), and the agent check-in covers it. A web check-in would be a second path into `in_progress` beside the agent and the lab-session link. Revisit with benches without computers. |
| P2.4 default limits | None configured. | No limit until an administrator adds a `BenchBookingLimit` row, so deployed behaviour is unchanged (rule 1). |
| P2.4 who is limited | Everyone except holders of `bench_booking.manage_any` (coordinators, administrators). | They plan for others. |

## P2.1 Recurring bookings

**Model.** `BenchBookingSeries` (`core/labs/models/booking/bench_booking_series.py`) holds the rule: bench,
project, reason, ISO weekdays, `interval_weeks` (1–4), `starts_on`/`ends_on`, local `start_time`/`end_time` and
the time zone. `BenchBooking.series` (nullable FK, PROTECT) links each occurrence. An occurrence is an ordinary
booking: the exclusion constraint, approval threshold, reminders, agent check-in and reconciliation apply
unchanged. The series has no status of its own (rule 2).

**Limits, in the database.** `ends_on - starts_on ≤ 183 days` (`bench_series_max_span`), `end_time > start_time`,
`interval_weeks` 1–4, at least one weekday. The application also caps a series at 100 occurrences.

**API** (`/api/labs/`).

| Method and path | Purpose |
|---|---|
| `POST bench-booking-series/actions/check` | Each date of the rule with `is_bookable` and `problems` (same codes as a single booking). Writes nothing. |
| `POST bench-booking-series` | Create. Default all-or-nothing: any date that cannot be booked returns `409 series_not_bookable` with `details` `occurrences.<date>` and nothing is stored. With `skip_unavailable: true` the free dates are booked and the others are listed in `skipped`. Optional `Idempotency-Key`. |
| `GET bench-booking-series/{id}` | Rule and occurrences. Creator and `manage_any` only; others 404. Two queries whatever the size. |
| `POST bench-booking-series/{id}/actions/cancel` | Cancel all reserved occurrences, or `from_booking_id` and later ones ("this and following"). One occurrence: the existing booking cancel. |

`BenchBooking` responses gain `series` (id or null). Additive.

**Race guards.**
- Create locks the bench row for the whole series, then creates each occurrence through `create_bench_booking`
  (same checks and locks). The exclusion constraint `bench_booking_no_overlap` stays the last guard.
- `Idempotency-Key`: stored on the series with a request hash; `bench_series_creator_key_uniq` (creator, key)
  makes a concurrent retry fail on the unique index and replay the committed series. A different body with the
  same key is `422 idempotency_key_reuse`.
- Cancel calls `update_bench_booking` per occurrence (bench and booking row locks). Cancelled or started
  occurrences are skipped, so a repeat cancels nothing more.

**Known limits.** Each occurrence sends its own "created" notification when booking notifications are on. Times
are local wall-clock times in `TIME_ZONE` (Asia/Ho_Chi_Minh has no daylight saving). An occurrence cannot cross
midnight.

## P2.4 Booking limits

`BenchBookingLimit` (`core/labs/models/booking/bench_booking_limit.py`), edited in Django admin. A row has a
bench type, or none for the default. The bench type's row replaces the default for benches of that type. Each
field is optional (null = no limit):

- `max_horizon_days`: a booking may start at most N days ahead;
- `max_active_bookings`: upcoming or running bookings (reserved or in progress, pending or approved, not yet
  ended) one person holds on benches the rule covers;
- `max_hours_per_week`: booked hours per Monday–Sunday local week, counting each booking fully in the week it
  starts.

Enforced in `create_bench_booking` and `update_bench_booking` (when the schedule or bench changes), and so per
occurrence of a series. A refusal is `409 booking_limit_exceeded` with `details` field `limits.<rule>`. The check
action reports the same problem. The holder is the booking's creator: a coordinator editing a member's booking
does not lift the member's limits. `GET bench-bookings/policy` now fills `max_horizon_days` and adds
`max_active_bookings`, `max_hours_per_week` and `has_bench_type_limits` from the default rule. Additive.

**Race guard.** After the bench row lock, the command takes `pg_advisory_xact_lock` keyed by the holder. Two
writes by one person on different benches therefore serialize, and the second counts the first. Lock order is
always bench then holder, so writers cannot deadlock. Tested with two threads.

**Cost.** One or two small queries per booking write to read the rule, also when no rule exists.

## P2.3 No-show report

`GET /api/labs/analytics/no-shows?from_date_time=&to_date_time=&group_by=user|bench&limit=` (lab operators, the
default Labs access; the report names people). Counts approved, not cancelled bench bookings that started in the
window (at most 366 days); a no-show is one whose status is `expired`. Bookings that expired while still pending
never had an approval and are not counted. Derived data only: no new status and no new table. Three queries.

## P2.2 Calendar feed and invites

**Feed.** `BookingCalendarFeed` stores a SHA-256 hash of a random 256-bit token per user.

| Method and path | Purpose |
|---|---|
| `GET /api/labs/bench-bookings/calendar-feed` | `is_enabled`, `created_at`. Never the URL. |
| `POST .../calendar-feed/actions/reset` | New secret URL, shown once. The previous URL stops working. |
| `POST .../calendar-feed/actions/disable` | Turn it off. Repeatable. |
| `GET /api/calendar/bench-bookings/{token}.ics` | The feed. No session; the token is the credential. Unknown token or inactive owner: 404. |

The feed lists the owner's bookings that start from 30 days ago to 183 days ahead (at most 500), reserved, in
progress or completed, pending or approved. Events carry the bench name, status and approval only: **no booking
code** (an agent login credential), no reason, no project. The UID is a hash of the booking code. The route is
outside `/api/labs/` because calendar apps cannot send a session; it is covered by the default anonymous
throttle (60/min).

**Invites.** E-mails for created and changed bookings attach `booking.ics` (`METHOD:REQUEST`, or `METHOD:CANCEL`
once cancelled, expired or rejected) with the same UID as the feed, so a calendar keeps one entry. `SEQUENCE` is
the send time. Shared code: `core/infrastructure/calendar/ics.py` (no dependency) and an `attachments` argument
on `core.infrastructure.email.service.send_email` (default empty, existing callers unchanged).

**Security notes for review.** The feed URL is a bearer secret: it can end up in calendar-provider logs and is
valid until reset. The response sets `Cache-Control: private`, `Referrer-Policy: no-referrer` and `nosniff`.
Tokens are compared by hash lookup, never stored in clear.

## Migrations

`labs/0003_bench_booking_series` (new table and a nullable FK with an index on `labs_benchbooking`),
`labs/0004_bench_booking_limit`, `labs/0005_booking_calendar_feed`. All additive; since 2026-12-18 they are
folded into `labs/0001_initial` (the database is blank). The FK index on the bookings
table is built without `CONCURRENTLY`, which briefly blocks writes to bench bookings on a large table; build it
concurrently first if the table is large in production (not verified).

## Tests

- `core/labs/features/bench_bookings/tests/api/test_booking_series_api.py`: rule expansion and validation,
  check, all-or-nothing and partial create, approval per occurrence, idempotent replay and key reuse, cancel all
  and "this and following", object scope, query count, the 183-day constraint.
- `.../test_booking_limits_api.py`: no rule means no limit, each rule, bench-type override, coordinator exemption,
  check and policy, series, concurrent writes by one person.
- `.../test_booking_calendar_api.py`: feed content and secrecy, reset, disable, inactive owner, invites, line
  folding and escaping, e-mail attachment.
- `core/labs/features/analytics/tests/test_no_shows.py`: counting rules, grouping, access, window bound.
