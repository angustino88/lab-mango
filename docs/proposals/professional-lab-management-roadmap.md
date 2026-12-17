# Proposal: Roadmap to a professional lab management system (gap analysis)

- Tier: T0 (documentation only). Each item below that gets approved becomes its own task, most of them T2.
- Status: **Proposed, needs owner prioritisation.** Nothing here is approved or implemented.
- Date: 2026-12-17. Repository state inspected: `main` at `625037f`.

## 1. Summary

Lab Mango already covers more ground than most internal lab tools. Rooms, stations, benches, equipment,
licenses, keys and lockers, telemetry, procurement, expenses, bookings with approvals, a service desk,
analytics and a leaderboard are all in place. Its foundations are solid: PostgreSQL exclusion constraints
against double booking, notification outboxes, an API contract gate and architecture tests.

A professional lab management system usually has a few things this one does not have yet. The main gaps:

1. **Maintenance and calibration are recorded but not managed.** No schedules, work orders, due-date
   alerts or API.
2. **People are not qualified before they use equipment.** There is no training or authorisation gate.
3. **Booking lacks the usual conveniences:** recurring bookings, calendar feeds or invites, and check-in or
   no-show handling. Equipment booking is still a draft.
4. **Compliance tooling is thin:** no data-retention or anonymisation policy, no general document store,
   and no asset labels (QR codes).
5. **Operations:** no error tracking or metrics, readiness does not check dependencies, and CI lints only
   part of the code.

Section 4 lists the proposed work in priority order. Section 5 lists the decisions the owner needs to make.

## 2. Method

I inspected models, feature packages, URL routing, Celery beat schedules, settings, CI workflows and the
existing proposals in `docs/proposals/`. I checked each gap with a repository search (for example,
`grep -rliE "training|qrcode|rrule|text/calendar" core`). Anything I could not confirm in code is marked
**not verified**. I took the industry comparison from common expectations of LIMS, CMMS and
lab-scheduling products (asset register, preventive maintenance, competency gating, scheduling, audit trail,
chargeback). It is a checklist, not a vendor benchmark.

## 3. What already exists (verified)

| Capability | Evidence |
| --- | --- |
| Resource hierarchy: rooms, stations, slots, benches, equipment | `core/labs/models/resource/` |
| Separate lifecycle, downtime, availability and activity states | `core/labs/models/resource/base/`, `docs/proposals/resource-status-and-downtime.md` |
| Bench bookings with approval, exclusion constraint, reconcile job, slot watch (waitlist-like) | `core/labs/models/booking/base.py:38`, `core/labs/models/booking/slot_watch.py`, `config/settings/base.py:393` |
| Equipment loans, reservations, overdue reminders | `core/labs/features/equipment/application/loans.py`, `reservations.py`, `reminders.py` |
| Licenses, license checks by agent, renewal alerts | `core/labs/features/licenses`, `license_checks`, task `labs.licenses.send_alerts` |
| Key lockers and key loans | `core/labs/models/keys/` |
| Telemetry with thresholds, roll-ups and storage maintenance | `core/labs/models/telemetry/`, `labs.telemetry.*` tasks |
| Procurement (requisitions, approval, receiving), expenses, billing, currencies | `core/labs/models/procurement/`, `core/labs/models/finance/` |
| Physical audit sessions and change log | `core/labs/models/auditing/` |
| Service desk with SLA, attachments, outbox notifications | `core/service_desk/` |
| Analytics snapshots, leaderboard, dashboard, DCIM topology | `core/labs/features/analytics`, `leaderboard`, `dashboard`, `dcim_topology` |
| Workbook import and export | `core/labs/features/workbook_import` |
| Entra SSO, OTP, roles, URS group sync | `core/users/features/` |

Drafts already in `docs/proposals/` that cover part of this roadmap (do not duplicate them):
`equipment-booking.md` (draft), `stock-items.md` (draft), `equipment-management-redesign.md` (draft),
`user-authentication-hardening.md` (proposed), `faceted-filtering.md` (proposed),
`api-error-details-audit.md` (not started), `legacy-booking-session-migration.md` (on hold).

## 4. Proposed improvements, in priority order

The proposed tiers follow `AGENTS.md`. "Value" is my judgement, to be confirmed by the owner.

### P1: highest value, builds on models that already exist

#### P1.1 Maintenance and calibration management (preventive maintenance)

- **Today:** `ResourceServiceRecord` stores calibration, inspection, maintenance and safety-test records
  with `next_due_at` (`core/labs/models/resource/base/service_record.py:32`). Equipment can be shown as
  `calibration_overdue` (`core/labs/features/equipment/queries/equipment.py:55`). But:
  - no feature package or API creates or lists service records (the only writers are admin and imports,
    not verified exhaustively);
  - the `due_before()` queryset (`service_record.py:27`) has no callers, and no beat task sends
    "calibration due" alerts;
  - there are no recurring maintenance plans, work orders or checklists.
- **Proposal:** a `maintenance` feature that owns:
  - maintenance plans per resource or category (interval, kind, lead time, responsible group);
  - work orders with their own state machine (`planned → scheduled → in_progress → done/cancelled`),
    kept separate from resource lifecycle and booking status (rule 2);
  - completing a work order writes the `ResourceServiceRecord` and, when needed, the downtime window,
    through the equipment and locations `public.py`;
  - an idempotent beat task for due and overdue alerts, using the existing notification outbox pattern;
  - an option to block bookings while calibration is overdue (owner decision D1).
- **Tier:** T2 (models, migrations, background job, new API).

#### P1.2 Training and qualification gate (competency management)

- **Today:** no training, certification or qualification model (search for `training` finds nothing in `core`).
  Any user with the role can book any bench or equipment.
- **Proposal:** a qualification is a named skill with an optional expiry, granted to a user by an
  authorised trainer. Equipment and bench types declare the qualifications they require. The booking and
  loan commands check them server-side, and a short-lived booking still has a database-level guard where
  possible. Expiry reminders run as a beat task. This is a standard requirement for safety audits
  (ISO/IEC 17025 competence records, laboratory safety programmes).
- **Tier:** T2 (authorization, booking path, migrations).

#### P1.3 Finish equipment booking

- **Today:** the `EquipmentBooking` model exists (`core/labs/models/booking/equipment_booking.py`). The
  design is draft revision 2 (`docs/proposals/equipment-booking.md`), and no booking API is routed in
  `core/labs/api_urls.py`.
- **Proposal:** finish the owner review of the existing draft and implement it. No new design is needed.
  P1.2 should gate it from day one.
- **Tier:** T2.

### P2: user experience of scheduling

#### P2.1 Recurring bookings
No recurrence support (search for `recurr|rrule` finds only finance and visual models). Labs often book
"every Tuesday 09:00 to 12:00 for 8 weeks". Proposal: a booking series that expands into individual
bookings. Each occurrence still passes the exclusion constraint. Conflicts are reported per occurrence,
and the user chooses whether to accept a partial series. T2.

#### P2.2 Calendar integration
No iCalendar output in labs (no `text/calendar` or `VCALENDAR` outside analytics notifications). Proposal:
- a personal, token-protected, read-only `.ics` feed of the user's bookings, loans and work orders;
- `.ics` invites attached to booking confirmation e-mails;
- later and optional: two-way Outlook sync through Microsoft Graph. Entra is already in place, but this
  needs a dependency and permission review under rule 7.

T2 (new public endpoint, token auth).

#### P2.3 Check-in, no-show and auto-release
The reconcile job completes bookings at their end time (`labs.bench_bookings.reconcile_statuses`), but I
found no check-in step (not verified in full). Proposal: check-in by QR code (see P3.2) or by agent
activity. Bookings with no check-in after N minutes are released and the freed slot goes to slot-watch
subscribers. A no-show count can feed analytics and fair-use rules. T2.

#### P2.4 Fair-use quotas and booking rules
Configurable per bench type or group: maximum booking length, maximum future horizon, maximum concurrent
bookings, and blackout periods. Rules are enforced in the command and, where possible, in PostgreSQL. T2.

### P3: asset and compliance completeness

#### P3.1 Consumables and stock
Already designed in `docs/proposals/stock-items.md` (draft). Recommend finishing the owner decisions and
linking stock to procurement receiving, so goods received become stock.

#### P3.2 Asset labels and mobile scanning
No QR or label generation (search for `qrcode` finds nothing; `reportlab` is already a dependency and is
used in `core/labs/features/procurement/api/pdf_records.py`). Proposal: printable PDF label sheets with a
QR code that links to the resource page, used by audit sessions, check-in (P2.3) and service-desk
"report a problem with this item". A QR library would be a new dependency (rule 7). An alternative is
reportlab's built-in barcode module, which needs no new dependency. T1 if it uses the existing dependency.

#### P3.3 Documents per resource (manuals, SOPs, risk assessments, certificates)
Attachments exist only in the service desk (`core/service_desk/models/attachment.py`) and as a single
certificate file on a service record. Proposal: generic versioned documents attached to any resource,
reusing the service desk's attachment scanning and storage adapter (`core/infrastructure/storage`).
Optionally, require users to acknowledge an SOP before their first booking, which ties into P1.2. T2.

#### P3.4 Asset financials: warranty, depreciation, total cost of ownership
`Equipment.warranty_until` exists (`core/labs/models/resource/equipment/equipment.py:137`), but there are
no warranty-expiry alerts and no depreciation. Proposal: warranty alerts in the P1.1 alert task; a
read-only total cost of ownership per resource (acquisition from procurement plus expenses plus license
costs) in analytics; depreciation only if Finance asks for it. T2 (money logic).

#### P3.5 Cost allocation and chargeback
No cost centre or project charge model (search for `cost_center|chargeback` finds nothing). If labs
recharge other teams, add a cost centre on bookings and loans, and a periodic usage report priced by a
rate card. **Ask the owner first.** This is only worth building if chargeback is a real business process. T2.

#### P3.6 Data retention and privacy
Retention exists for telemetry, license-check runs and device observations. I found no policy for
personal data: no anonymisation (search for `anonymi` finds nothing) and no user-offboarding purge
(the `users/features/lifecycle` package exists; its scope is not verified). Proposal: a written retention
schedule per model, plus an idempotent anonymise-on-offboarding command that keeps audit integrity.
T2 (deletion and retention), and needs Legal or Privacy input.

### P4: operations and engineering quality

| # | Gap | Evidence | Proposal | Tier |
| --- | --- | --- | --- | --- |
| P4.1 | No error tracking | `config/settings/production.py:113` (`TODO (infra-sentry)`) | Sentry, or the company's standard tool. New dependency, rule 7. | T2 |
| P4.2 | No metrics | No Prometheus or OpenTelemetry in `core`/`config` | Request, Celery-queue and beat-lag metrics; alert on stalled outboxes | T2 |
| P4.3 | Readiness equals liveness | `config/urls.py:17`: `/ready` uses the same `healthz` view | `/ready` checks the database, Redis and broker with short timeouts; `/healthz` stays as it is | T1 |
| P4.4 | CI lints only part of the code | `.github/workflows/ci.yml:66` lints `core/users`, two config files and `tests/architecture` | Widen ruff step by step, one app at a time (formatting-only PRs, rule 10) | T2 (CI) |
| P4.5 | No mypy or format check in CI | `docs/ai-team/quality-gates.md` ("In CI: no") | Add `ruff format --check` and mypy on the paths that already pass | T2 (CI) |
| P4.6 | API error details not audited | `docs/proposals/api-error-details-audit.md` (not started) | Run the existing tracker | T1 to T2 |
| P4.7 | Labs feature-to-feature import rules not tested | `docs/architecture/labs-features.md` §2 | Extend `tests/architecture/test_import_boundaries.py` so features import each other only via `public.py` and `contracts.py` (rule 3) | T1 |
| P4.8 | Authentication hardening still proposed | `docs/proposals/user-authentication-hardening.md` | Owner decision on the open items | T2 |

### P5: later, if demand exists

- **Scheduled reports:** e-mail a weekly utilisation, overdue-loan or calibration report to group managers.
  This reuses analytics and the Excel export adapter.
- **Outbound webhooks or an event API** for other company systems (booking created, equipment status
  changed), built on an outbox.
- **Incident and safety reports**, kept separate from IT service-desk tickets, if a safety process needs
  them. Ask the owner whether the service desk should cover this instead.
- **Kiosk or tablet mode** at the lab door: today's bookings, check-in, report a problem.
- **Lab Assistant chatbot:** already specified in `docs/proposals/assistant-chatbot-api.md`.

## 5. Decisions needed from the owner

| ID | Question |
| --- | --- |
| D1 | Should overdue calibration or a failed safety test **block** bookings and loans, or only warn? |
| D2 | Who grants qualifications (lab operators, group managers, a trainer role), and do qualifications expire? |
| D3 | Is chargeback to other teams a real process (P3.5), or is it out of scope? |
| D4 | Calendar scope: a read-only `.ics` feed only, or two-way Outlook sync? |
| D5 | Error-tracking and metrics tools: is there a company standard (P4.1, P4.2)? |
| D6 | Who owns the personal-data retention schedule (P3.6)? |
| D7 | Priority order: confirm P1 → P4.3/P4.7 (quick wins) → P2 → P3, or reorder. |

## 6. Suggested sequencing

1. **Quick wins (T1):** P4.3 readiness check, P4.7 import-boundary test, P3.2 labels with reportlab.
2. **P1.1 maintenance**, which turns existing data into a working process, then **P1.2 qualifications**.
3. **P1.3 equipment booking**, gated by qualifications, then **P2.3 check-in** and **P2.1 recurrence**.
4. **P2.2 calendar feed**, **P3.3 documents** and **P3.1 stock**, alongside P4 CI hardening.

Each step gets its own task brief (`docs/ai-team/templates/task-template.md`) and, for T2, a design note
in `docs/proposals/` before implementation.

## 7. Facts, assumptions and gaps

- **Facts:** every path, line and search result cited above was checked on `625037f`.
- **Assumptions:** the industry checklist and the value ranking are judgements. User demand, lab size and
  regulatory scope (for example ISO/IEC 17025 or GLP) are unknown to me.
- **Not verified:**
  - whether some admin-only screens already cover parts of P1.1 or P2.3;
  - the frontend's current features (separate repository);
  - the scope of `core/users/features/lifecycle`.
- **Checks:** documentation-only change; no code gates apply. I ran no tests.
