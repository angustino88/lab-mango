# Proposal: Roadmap to a professional lab management system (gap analysis)

- Tier: T0 (documentation only). Each item below that gets approved becomes its own task, most of them T2.
- Status: **Proposed, needs owner prioritisation.** Nothing here is approved or implemented.
- Date: 2026-12-17. Inspected: backend `lab-mango` `main` at `625037f`; frontend `beauty` `main` at `d8b8187`.

## 1. Summary

Lab Mango already covers more ground than most internal lab tools. Rooms, stations, benches, equipment,
licenses, keys and lockers, telemetry, procurement, expenses, bookings with approvals, a service desk,
analytics and a leaderboard are all in place. Its foundations are solid: PostgreSQL exclusion constraints
against double booking, notification outboxes, an API contract gate and architecture tests.

A professional lab management system usually has a few things this one does not have yet. The main gaps:

1. **Maintenance and calibration are recorded but not managed.** No schedules, work orders, due-date
   alerts or API.
2. **People are not qualified before they use equipment.** There is no training or authorisation gate.
3. **Booking lacks some of the usual conveniences:** recurring bookings, calendar feeds or invites,
   booking limits and no-show history. Equipment booking is still a draft.
4. **Compliance tooling is thin:** no data-retention or anonymisation policy and no general document store.
5. **Operations:** no error tracking or metrics, readiness does not check dependencies, and CI lints only
   part of the code.

Section 4 describes each item in three parts: **what it is**, **how to do it** and **how it helps**.
Section 5 lists the decisions the owner needs to make.

## 2. Method

I inspected models, feature packages, URL routing, Celery beat schedules, settings, CI workflows, the
existing proposals in `docs/proposals/`, and the frontend repository `beauty`. I checked each gap with a
repository search (for example, `grep -rliE "training|rrule|text/calendar" core`) and then read the code
around each hit. Anything I could not confirm in code is marked **not verified**. I took the industry
comparison from common expectations of LIMS, CMMS (maintenance management) and lab-scheduling products. It
is a checklist, not a vendor benchmark.

## 3. What already exists (verified)

| Capability | Evidence |
| --- | --- |
| Resource hierarchy: rooms, stations, slots, benches, equipment | `core/labs/models/resource/` |
| Separate lifecycle, downtime, availability and activity states | `core/labs/models/resource/base/`, `docs/proposals/resource-status-and-downtime.md` |
| Bench bookings with approval, exclusion constraint, slot watch (waitlist-like) | `core/labs/models/booking/base.py:38`, `core/labs/models/booking/slot_watch.py` |
| Booking check-in by code at the agent computer | `core/labs/features/bench_bookings/application/check_in_agent_booking.py:27` |
| Expiry of reservations nobody checked in to after a 10-minute grace period; completion at the end time | `core/labs/features/bench_bookings/application/state_transitions.py:78`, `policies.py:11` |
| Equipment loans, reservations, overdue reminders | `core/labs/features/equipment/application/loans.py`, `reservations.py`, `reminders.py` |
| Licenses, license checks by agent, renewal alerts | `core/labs/features/licenses`, `license_checks`, task `labs.licenses.send_alerts` |
| Key lockers and key loans | `core/labs/models/keys/` |
| Telemetry with thresholds, roll-ups and storage maintenance | `core/labs/models/telemetry/`, `labs.telemetry.*` tasks |
| Procurement (requisitions, approval, receiving), expenses, billing, currencies | `core/labs/models/procurement/`, `core/labs/models/finance/` |
| Physical audit sessions, with QR scanning in the frontend | `core/labs/models/auditing/`, `beauty: src/features/resource-audit/components/CameraQrModal.tsx` |
| Printable 58 × 24 mm labels with a QR code of the SKU (equipment and spaces) | `beauty: src/features/lab-equipment/shared/utils/printLabel.ts:282` |
| Service desk with SLA, attachments, outbox notifications | `core/service_desk/` |
| Analytics snapshots, leaderboard, dashboard, DCIM topology | `core/labs/features/analytics`, `leaderboard`, `dashboard`, `dcim_topology` |
| Workbook import and export | `core/labs/features/workbook_import` |
| Entra SSO, OTP, roles, URS group sync | `core/users/features/` |

Drafts already in `docs/proposals/` that cover part of this roadmap (do not duplicate them):
`equipment-booking.md` (draft), `stock-items.md` (draft), `equipment-management-redesign.md` (draft),
`user-authentication-hardening.md` (proposed), `faceted-filtering.md` (proposed),
`api-error-details-audit.md` (not started), `legacy-booking-session-migration.md` (on hold).

## 4. Proposed improvements, in detail

The proposed tiers follow `AGENTS.md`. Effort is a rough size: **S** is days, **M** is one to two
weeks, **L** is several weeks (backend plus frontend). Value and effort are my judgement, to be confirmed
by the owner.

---

### P1: highest value

#### P1.1 Maintenance and calibration management

**What it is.** Many instruments must be calibrated, inspected or safety-tested at fixed intervals (for
example, every 12 months). A professional system plans this work, reminds the right people before it is
due, records the result and the certificate, and keeps out-of-date instruments out of use. This is often
called preventive maintenance or CMMS.

**What exists today.**
- `ResourceServiceRecord` stores a kind (calibration, inspection, maintenance or safety test), the date it
  was done, `next_due_at`, the vendor, the result, the certificate number and a certificate file
  (`core/labs/models/resource/base/service_record.py:32`).
- The equipment list already shows `calibration_overdue` (`core/labs/features/equipment/queries/equipment.py:55`).
- Missing: no API to create or list service records (I found writers only in admin and imports; not
  verified exhaustively), and the `due_before()` helper (`service_record.py:27`) is never called.
- Also missing: alerts, plans and work orders.

- **Phase A done (branch `claude/determined-ride-nnun4s`, pending review):** service record API with certificates,
  due list, and equipment `calibration_status` (overdue only when a due date has passed; owner decision D1: warn
  only). Design: [maintenance service records](maintenance-service-records.md).

**How to do it.**
1. Create a feature package `core/labs/features/maintenance/` that follows `docs/architecture/feature-template.md`.
2. Add new models:
   - `MaintenancePlan`: the resource or equipment category, kind, interval (for example 365 days), lead
     time for the reminder, the group responsible, and whether it is active.
   - `WorkOrder`: the plan, the resource, the due date, the assignee and a status of its own
     (`planned → scheduled → in_progress → done | cancelled`). The status is separate from resource
     lifecycle and booking status (rule 2). A unique constraint on (plan, due date) means the scheduler
     cannot create the same work order twice.
3. Add commands:
   - **Complete a work order:** in one transaction, write the `ResourceServiceRecord`, compute the next
     due date and create the next work order. A row lock on the work order is the race guard.
   - **Optional downtime:** open a downtime window through the owner feature's `public.py`.
4. Add a beat task, `labs.maintenance.collect_due_alerts`, that is safe to run more than once. It writes
   notification intents for work orders that are due soon or overdue, using the dedupe and outbox pattern
   already in `core/common/notifications/`. Warranty-expiry alerts (P3.4) can use the same task.
5. Add an API to list work orders, filtered by due date, status, room and assignee; to complete one with a
   certificate upload; and to show the service history per resource.
6. Frontend: a "Maintenance" page with an overdue / this-week / this-month view, plus a history tab on the
   equipment detail page.
7. Owner decision D1: should overdue calibration block booking and lending, or only show a warning?

**How it helps.**
- Measurements stay trustworthy: no one uses an instrument whose calibration has lapsed without knowing it.
- Audits (ISO/IEC 17025, ISO 9001, customer audits) need calibration history and certificates on demand.
  This makes it one click instead of spreadsheets.
- Fewer surprise breakdowns, because inspections happen on schedule.
- It turns data the system already stores into a working process, so the cost is low for the value.

Tier T2 (migrations, background job, new API). Effort M to L.

#### P1.2 Training and qualification gate (competency management)

**What it is.** Some benches and instruments are dangerous, expensive or easy to damage (high voltage,
lasers, RF, chemicals). Professional labs only let people use them after training. A qualification is a
record that "user X is qualified for Y until date Z, granted by trainer T". The system then refuses
bookings and loans from people who are not qualified.

**What exists today.** Nothing. A search for `training|qualif` finds no model in `core` or in the
frontend. Any user with the booking permission can book any bench.

**How to do it.**
1. Add models, in a new `qualifications` feature or under `users` (an architecture decision):
   - `Qualification`: a name, a description, a validity period (or no expiry) and a link to the SOP
     document (P3.3).
   - `UserQualification`: the user, the qualification, who granted it, the grant date and the expiry
     date. A unique constraint on (user, qualification) for active rows.
2. Requirements: bench types and equipment categories declare which qualifications they require (a
   many-to-many relation).
3. Enforcement:
   - The commands that create a booking, approve a booking and lend equipment call
     `qualifications.public.missing_qualifications(user, resource)` and refuse with a stable error code,
     for example `QUALIFICATION_REQUIRED`.
   - Check it server-side, inside the same transaction as the booking (rule 5).
4. Grant permission: a new permission, `qualification.grant`, for trainers or lab operators (D2). Every
   grant and revoke goes to the audit log.
5. Expiry: a beat task reminds users and trainers 30 days before expiry. Expired rows simply stop
   counting, so no job has to change booking data.
6. Frontend:
   - a "My qualifications" panel;
   - a trainer page to grant qualifications in bulk;
   - a clear booking error such as "You need *Laser safety*. Contact …".

**How it helps.**
- Safety: fewer accidents and less damage to expensive equipment.
- Compliance: auditors ask "who was authorised to use this, and were they trained?". You have the answer
  with dates.
- Less manual policing by lab operators, who no longer check people at the door.

Tier T2 (authorization, booking path, migrations). Effort M.

#### P1.3 Finish equipment booking

**What it is.** Bench booking is complete, but individual instruments (an oscilloscope, a test set) cannot
be booked in advance yet. They can only be lent and reserved for pickup.

**What exists today.** The model `core/labs/models/booking/equipment_booking.py` exists. The design
`docs/proposals/equipment-booking.md` is draft revision 2 and awaits owner approval. No equipment-booking
API is routed in `core/labs/api_urls.py`.

**How to do it.**
1. The owner reviews and approves the existing design. No new design is needed.
2. Implement it with the same building blocks as bench booking: an exclusion constraint against overlap,
   approval rules, a reconcile job and notifications.
3. Apply the P1.2 qualification check and the P1.1 calibration check from the first release.

**How it helps.**
- Shared instruments are used fairly and planned in advance, instead of first-come first-served.
- It gives clear utilisation data per instrument, so you buy more only where demand is real.

Tier T2. Effort M to L.

---

### P2: scheduling and user experience

#### P2.1 Recurring bookings

**Status:** implemented on branch `claude/determined-ride-nnun4s`, pending review. Design: [booking scheduling](booking-scheduling.md).

**What it is.** The option to book "every Tuesday from 09:00 to 12:00 for 8 weeks" in one action, instead
of creating eight bookings by hand.

**What exists today.** None. `recurr|rrule` appears only in finance and visual models.

**How to do it.**
1. Add a `BookingSeries` model with the rule (weekly or daily, weekdays, end date or count) and the
   requester.
2. Expand the series into ordinary `BenchBooking` rows, linked by `series_id`. Each row still passes the
   existing exclusion constraint, so double booking stays impossible.
3. Check first: the API returns which dates are free and which conflict. The user then chooses to accept
   a partial series or none of it. Creation uses an idempotency key (rule 4).
4. Add "cancel this occurrence" and "cancel this and all following occurrences".
5. Set a maximum series length (for example 6 months) so one user cannot block a bench for a year.

**How it helps.** It saves time for courses, regular test campaigns and team slots, and keeps the bench
calendar predictable.

Tier T2. Effort M.

#### P2.2 Calendar integration (.ics feed and invites)

**Status:** implemented on branch `claude/determined-ride-nnun4s`, pending review. Design: [booking scheduling](booking-scheduling.md); feed and invites only (D4 default).

**What it is.** Users see their lab bookings in Outlook next to their meetings, without opening Lab Mango.

**What exists today.** No iCalendar output for bookings.

**How to do it.**
1. **Personal feed:**
   - a read-only URL such as `/api/labs/calendar/<secret-token>.ics` listing the user's bookings, loans
     due back and work orders;
   - the user can reset the token;
   - the feed shows only that user's data and no internal details.
2. **Invites:** attach an `.ics` file to booking confirmation and cancellation e-mails. It uses a stable
   `UID`, so Outlook updates the entry instead of duplicating it.
3. **Later and optional:** two-way Outlook sync through Microsoft Graph. Entra is already used, but this
   needs a dependency and permission review under rule 7 (D4).
4. The `.ics` format is plain text and can be generated without a new library.

**How it helps.**
- Fewer forgotten bookings, so fewer no-shows.
- People plan their lab time together with their meetings.
- Adoption goes up because the system comes to the user.

Tier T2 (new public endpoint, token authentication). Effort S to M for the feed and invites.

#### P2.3 No-show history and check-in without an agent

**Status:** implemented on branch `claude/determined-ride-nnun4s`, pending review. Design: [booking scheduling](booking-scheduling.md); report only (D7 default), QR check-in not built.

**What it is.** A no-show is a booking that the user never turns up for. Professional systems track
no-shows, release the slot and use the history for fair-use rules.

**What exists today. Mostly done:**
- users check in with a booking code on the agent computer (`check_in_agent_booking.py:27`);
- reservations nobody checked in to expire 10 minutes after the start (`state_transitions.py:78`,
  `policies.py:11`);
- slot watch notifies people waiting for a slot.

What is missing:
- no-show counts per user;
- a check-in path for benches with no agent computer (booking currently requires computing:
  `booking_policy.py:47`, `is_computing_required=True`).

**How to do it.**
1. Report expired reservations per user and bench in analytics. This is a read-only query over the
   existing status. Mark it as derived data, not a new status.
2. Optional check-in by scanning the bench's QR label on a phone. The label QR code already exists in the
   frontend. The scan calls a check-in endpoint that verifies that the user owns the booking.
3. Optional fair-use rule: after N no-shows in 30 days, the user's next bookings need approval (D7).

**How it helps.** Benches are not left empty while others wait, and lab managers see who books without
using. This improves real utilisation without buying more benches.

Tier T1 for the report only; T2 if it adds check-in by QR or a rule. Effort S to M.

#### P2.4 Booking limits (fair use)

**Status:** implemented on branch `claude/determined-ride-nnun4s`, pending review. Design: [booking scheduling](booking-scheduling.md).

**What it is.** Rules that stop one person or team from taking all the capacity: maximum booking length,
how far ahead people can book, how many active bookings each person can have, and blackout periods.

**What exists today.** A minimum duration, a start grace period and approval for long bookings exist.
There is **no booking horizon limit**: `max_horizon_days=None` at
`core/labs/features/bench_bookings/application/booking_policy.py:46`. I found no per-user cap on active
bookings (not verified in full).

**How to do it.**
1. Add a configurable `BookingRule` per bench type or bench group: horizon in days, maximum active
   bookings per user, and maximum hours per week. If there is no rule, use a global default.
2. Enforce it in `create_booking` and `update_booking`. To count active bookings safely under concurrency,
   lock the requester's row (per the write-safety rules).
3. The existing endpoint `get_bench_booking_policy` already reports rules to the frontend, so the UI can
   show the limits before the user submits.

**How it helps.** Fair access to scarce benches, fewer disputes, and less manual approval work.

Tier T2 (booking and concurrency). Effort S to M.

---

### P3: asset and compliance completeness

#### P3.1 Consumables and stock

**What it is.** Counting items that are used up or kept in quantity (cables, adapters, probes, spare
parts), with minimum stock levels and reorder alerts.

**What exists today.** Designed in `docs/proposals/stock-items.md` (draft, owner answers recorded). Not
implemented.

**How to do it.** Finish the open owner decisions in that draft. Then link it to procurement receiving, so
items received on a requisition increase stock automatically. Add a low-stock alert that can start a
requisition.

**How it helps.** No more "we ran out of the cable we need for the test today". Purchasing becomes
planned instead of urgent, and spending on small items becomes visible.

Tier T2. Effort M.

#### P3.2 More use of QR labels

**What it is.** Each physical item carries a label that a phone camera can scan to open the item or act on
it.

**What exists today. Mostly done in the frontend:**
- printable labels carry a QR code of the SKU (`beauty: printLabel.ts:282`);
- the audit screen scans QR codes (`CameraQrModal.tsx`).

What is missing is using the scan for everyday actions.

**How to do it.**
1. Agree on what the QR code contains. Today it is the SKU. A URL to the resource page would also open the
   item in a normal phone camera app. This changes the labels, so you would need to decide what happens to
   labels already printed (D8).
2. Add "scan to …" actions:
   - open the item;
   - report a problem, which creates a service desk ticket with the item pre-filled;
   - check in to a booking (P2.3);
   - borrow or return an item.

**How it helps.** Faster everyday work, accurate data (no typing serial numbers), and much easier problem
reports, so more issues get reported before they become failures.

Tier T1 (frontend, existing APIs) to T2 (if it adds a new check-in endpoint). Effort S to M.

#### P3.3 Documents per resource (manuals, SOPs, risk assessments)

**What it is.** One place to keep the manual, the standard operating procedure (SOP), the risk assessment
and the certificates for each room, bench or instrument, with versions.

**What exists today.**
- Attachments exist only in the service desk (`core/service_desk/models/attachment.py`), which already
  scans uploaded files.
- A service record holds one certificate file.

**How to do it.**
1. Add a `ResourceDocument` model that links to any resource through the existing generic links
   (`core/labs/models/resource/base/generic_links.py`). It records a type (manual, SOP, risk assessment,
   certificate), a version, a validity date and the uploader.
2. Reuse the storage adapter (`core/infrastructure/storage`) and the service desk's upload scanning.
3. Optional: users must acknowledge the SOP before their first booking. Store the acknowledgement with the
   document version, and link it to P1.2.

**How it helps.** Staff find the right procedure at the bench in seconds. Auditors see that the current
SOP was read. Knowledge no longer lives only in e-mails and shared drives.

Tier T2. Effort M.

#### P3.4 Asset financials: warranty, depreciation, total cost of ownership

**What it is.** Knowing what each asset really costs over its life: purchase, repairs, calibration and
licenses. Also knowing when its warranty ends.

**What exists today.**
- `Equipment.warranty_until` exists (`core/labs/models/resource/equipment/equipment.py:137`), but nothing
  alerts on it.
- Procurement, expenses and license costs are stored separately.
- There is no depreciation.

**How to do it.**
1. Warranty-expiry alerts, in the P1.1 alert task.
2. A read-only "total cost of ownership" report per resource in analytics: acquisition cost from
   procurement allocation, plus expenses, plus license payments. It is computed in one aggregated query,
   not stored.
3. Depreciation only if Finance asks for it (straight-line over the asset's useful life). The book value
   remains a Finance concept, not a field to edit by hand.

**How it helps.** Repair-or-replace decisions are based on data. Warranty claims are made before the
warranty ends. Budget requests can be justified per asset.

Tier T2 (money logic). Effort M.

#### P3.5 Cost allocation and chargeback

**What it is.** Charging other teams or projects for their lab usage: hours booked, multiplied by the rate
for that bench type.

**What exists today.** None (no cost centre or project charge model).

**How to do it.** Only if this is a real business process (D3):
1. Add a cost centre or project on bookings and loans.
2. Add a rate card per bench type.
3. Produce a monthly usage report and export it to Excel. Prices are fixed for each billing period, so
   past reports never change.

**How it helps.** Lab costs are shared fairly, and teams think twice before booking capacity they don't
use.

Tier T2 (money logic). Effort M to L.

#### P3.6 Data retention and privacy

**What it is.** Clear rules for how long personal data is kept (who booked what, session logs, audit
entries), and how it is removed or anonymised when someone leaves. GDPR and most company policies require
this.

**What exists today.**
- Retention jobs exist for technical data: telemetry, license-check runs and device observations.
- No policy for personal data and no anonymisation; the scope of `core/users/features/lifecycle` is not
  verified.

**How to do it.**
1. Write a retention schedule: for each model, what is kept, for how long and why. Privacy or Legal
   approve it (D6).
2. Add an anonymise-on-offboarding command that is safe to run twice. It replaces the person's name and
   e-mail on historical records with a pseudonym, and keeps the counts and audit links intact.
3. Add a beat task that applies the schedule in batches, and log what it removed.

**How it helps.** Legal compliance, smaller risk if a data breach happens, and a clear answer when an
employee asks what data is kept about them.

Tier T2 (deletion and retention). Effort M.

---

### P4: operations and engineering quality

#### P4.1 Error tracking

- **What it is:** a service that collects every unhandled error, with its stack trace and request, so
  developers learn about bugs before users report them.
- **What exists today:** `config/settings/production.py:113` has `TODO (infra-sentry)`.
- **How to do it:** use the company's standard tool (Sentry or similar; D5) for Django, Celery and the
  frontend. Strip personal data before sending. This is a new dependency, so it needs the rule 7 note.
- **How it helps:** faster fixes and fewer silent failures, especially in background jobs that nobody
  watches.

- **Done (branch `claude/determined-ride-nnun4s`, pending review):** self-hosted GlitchTip, with the Sentry
  SDKs in the backend and the frontend. Design, data rules and verification:
  [`error-tracking-glitchtip.md`](error-tracking-glitchtip.md). Server setup: `scripts/deploy/glitchtip/`.

Tier T2. Effort S.

#### P4.2 Metrics and alerting

- **What it is:** numbers over time, such as request rate and latency, errors, Celery queue length, beat
  task lag and outbox backlog, with alerts when they go wrong.
- **What exists today:** none (no Prometheus or OpenTelemetry).
- **How to do it:** expose a metrics endpoint, or push to the company's tool. Add alerts for "outbox not
  draining", "reconcile job did not run for 10 minutes" and "error rate above X".
- **How it helps:** you learn about trouble, such as reminders that stopped sending, before users do.
  Capacity planning becomes data-driven.

Tier T2. Effort M.

#### P4.3 Real readiness check

- **What it is:** a `/ready` endpoint that answers "can this instance serve traffic right now?". It is
  different from `/healthz`, which only answers "is the process alive?".
- **What exists today:** `config/urls.py:17` points `/ready` at the same `healthz` view, so it says OK
  even when the database is down.
- **How to do it:** `/ready` runs `SELECT 1` on the database and a Redis `PING`, each with a short timeout,
  and returns 503 if one fails. `/healthz` stays as it is.
- **How it helps:** the load balancer or orchestrator stops sending traffic to a broken instance, so users
  see fewer errors during outages and deployments.
- **Done (branch `claude/determined-ride-nnun4s`, pending review):**
  - `GET /health/live` and `GET /health/ready` follow OBS-4 and golden example Q
    (`config/features/health/views.py`).
  - The old `/healthz` and `/ready` routes are removed (owner request, 2026-12-17). Their callers moved
    with them: the deploy workflow (`.github/workflows/deploy.yml`) and the frontend's workspace status
    ping (`beauty: src/shared/lib/backendTarget.ts`) now call `/health/ready`. The Router only calls its
    own `/healthz`, so it needs no change.
  - Readiness checks PostgreSQL only, not Redis, because the API is designed to keep serving while Redis
    is down (`redis-outage-and-auth-throttles.md`). A Redis check would take every instance out of
    service during a Redis outage.
  - Tests: `tests/unit/test_health_endpoints.py`.

Tier T1. Effort S.

#### P4.4 and P4.5 Wider lint, format and type checks in CI

- **What it is:** automatic checks on every pull request for code style, formatting and type errors.
- **What exists today:**
  - ruff runs only on `core/users`, two config files and `tests/architecture`
    (`.github/workflows/ci.yml:66`);
  - format and mypy checks are not in CI (`docs/ai-team/quality-gates.md`).
- **How to do it:** extend the checks one app at a time. Fix each app in its own formatting-only pull
  request (rule 10), then add the app to the CI path list so it cannot regress.
- **How it helps:** bugs are caught before review, reviews focus on logic instead of style, and AI-written
  and human-written code stays consistent.

Tier T2 (CI). Effort S per app.

#### P4.6 API error-details audit

- **What it is:** making sure every API error returns the standard shape and a stable code
  (`docs/api/response-standard.md`), so the frontend can show helpful messages.
- **What exists today:** a tracker exists (`docs/proposals/api-error-details-audit.md`), but the audit has
  not started.
- **How to do it:** work through the tracker feature by feature, with a test for each fixed error path.
- **How it helps:** users see clear messages instead of "Something went wrong", and support has fewer
  tickets about unclear errors.

Tier T1 to T2. Effort M.

#### P4.7 Test the import rules between labs features

- **What it is:** an automated test that fails when one labs feature imports another feature's private
  code instead of its `public.py` or `contracts.py` (rule 3).
- **What exists today:** `tests/architecture/test_import_boundaries.py` checks only `core.common` and
  `core.infrastructure` (`docs/architecture/labs-features.md` §2).
- **How to do it:** parse the imports of each `core/labs/features/<x>/` module and allow only
  `core.labs.features.<y>.public` and `.contracts` for other features. Start with an allow-list of the
  violations that exist today, then shrink it over time.
- **How it helps:** the modular design stays modular. Changes in one feature stop breaking others in
  unexpected ways.
- **Done (branch `claude/determined-ride-nnun4s`, pending review):**
  - `tests/architecture/test_labs_boundaries.py` now checks absolute, `from package import name` and
    relative imports.
  - No allow-list was needed: no feature imports another feature's private code today. The only shared
    exception is `core/labs/features/base`, the shared Labs API foundation, and the test also checks that
    `base` imports no feature.
  - Drift outside features, reported and not changed: the model
    `core/labs/models/resource/location/room.py:92,101` imports
    `core.labs.features.locations.rooms.geometry`.

Tier T1. Effort S.

#### P4.8 Authentication hardening

- **What it is:** the open items in `docs/proposals/user-authentication-hardening.md`.
- **How to do it:** the owner decides on the open items, then each one is implemented as its own T2 task.
- **How it helps:** less risk of account takeover.

Tier T2.

---

### P5: later, if demand exists

#### P5.1 Scheduled reports
- **What it is:** a weekly e-mail to group managers with utilisation, overdue loans and upcoming
  calibrations.
- **How to do it:** a beat task that reuses the analytics queries and the Excel export adapter
  (`core/infrastructure/exports/excel.py`), with a subscription setting per manager.
- **How it helps:** managers get the information without logging in.

#### P5.2 Outbound webhooks or an event API
- **What it is:** other company systems are notified when something happens, such as a booking created or
  an equipment status changed.
- **How to do it:** an outbox table and signed HTTP calls with retries.
- **How it helps:** integrations are built without polling or database access.

#### P5.3 Incident and safety reports
- **What it is:** reporting near-misses and accidents, kept separate from IT tickets.
- **How to do it:** a dedicated form and flow. Ask the owner first whether a service desk category is
  enough (D9).
- **How it helps:** a safety culture and evidence for health and safety audits.

#### P5.4 Kiosk or tablet mode
- **What it is:** a screen at the lab door showing today's bookings and free benches.
- **How to do it:** check-in by QR and a "report a problem" button. A read-only frontend route with a
  device token.
- **How it helps:** people see free capacity at a glance.

#### P5.5 Lab Assistant chatbot
- **What it is:** answering questions and doing simple tasks in natural language.
- **How to do it:** already specified in `docs/proposals/assistant-chatbot-api.md`.

## 5. Decisions needed from the owner

| ID | Question |
| --- | --- |
| D1 | Should overdue calibration or a failed safety test **block** bookings and loans, or only warn? |
| D2 | Who grants qualifications (lab operators, group managers, a trainer role), and do qualifications expire? |
| D3 | Is chargeback to other teams a real process (P3.5), or is it out of scope? |
| D4 | Calendar scope: a read-only `.ics` feed and e-mail invites only, or two-way Outlook sync? |
| D5 | Error-tracking and metrics tools: is there a company standard (P4.1, P4.2)? |
| D6 | Who owns the personal-data retention schedule (P3.6)? |
| D7 | Should repeated no-shows have a consequence (P2.3), or only be reported? |
| D8 | Should QR labels keep encoding the SKU, or a URL to the resource page (P3.2)? What happens to labels already printed? |
| D9 | Incident and safety reports: a separate module, or a service desk category (P5.3)? |
| D10 | Priority order: confirm the sequence in section 6, or reorder. |

## 6. Suggested sequencing

| Step | Items | Why in this order |
| --- | --- | --- |
| 1. Quick wins | P4.3 readiness, P4.7 import test, P4.1 error tracking | Small, low risk, and they make the later work safer |
| 2. Maintenance | P1.1 | Uses data that already exists; high audit value |
| 3. Qualifications | P1.2 | Needed before equipment booking goes live |
| 4. Equipment booking | P1.3 | Design already drafted; gated by P1.1 and P1.2 |
| 5. Scheduling | P2.4 limits, P2.1 recurrence, P2.2 calendar, P2.3 no-show report | Improves the daily experience |
| 6. Assets and compliance | P3.3 documents, P3.1 stock, P3.2 scan actions, P3.6 retention, P3.4 | Can run in parallel with step 5 |
| Ongoing | P4.4 and P4.5 CI coverage, P4.6 error audit, P4.2 metrics | One app or feature at a time |

Each step gets its own task brief (`docs/ai-team/templates/task-template.md`) and, for T2, a design note
in `docs/proposals/` before implementation.

## 7. Facts, assumptions and gaps

- **Facts:** every path, line and search result cited above was checked on backend `625037f` and frontend
  `d8b8187`.
- **Assumptions:** the industry checklist, value and effort are judgements. User demand, lab size and
  regulatory scope (for example ISO/IEC 17025 or GLP) are unknown to me.
- **Not verified:**
  - whether some admin-only screens already cover parts of P1.1;
  - whether a per-user cap on active bookings exists anywhere (P2.4);
  - the scope of `core/users/features/lifecycle`.
- **Correction from the first version of this document:** booking check-in, no-show expiry and QR labels
  already exist. P2.3 and P3.2 were narrowed to match.
- **Checks:** documentation-only change; no code gates apply. I ran no tests.
