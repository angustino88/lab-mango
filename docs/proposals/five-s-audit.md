# Design: 5S workplace audit

- Tier: T2 (new models and migrations, new public API, new permissions, new scheduled tasks, file uploads)
- Status: Draft, for owner review. Defaults marked **D1 to D5** are proposed and need the owner's decision.
- Date: 2026-12-21
- Scope: new feature `core/labs/features/five_s_audit/`, new models in
  `core/labs/models/auditing/five_s.py`, permissions in `core/users/permissions.py`, Celery beat entries in
  `config/settings/base.py`, frontend `beauty` (`src/features/five-s-audit/`).
- Related: [Resource audit spec](../../core/labs/features/resource_audit/docs/spec.md) (inventory audit,
  the closest existing feature), [response standard](../api/response-standard.md),
  [API contracts](../api/contracts.md), [feature template](../architecture/feature-template.md).

## Problem and acceptance criteria

Lab Mango audits **what** is in a room (inventory audit: is each resource where the records say). It has no
way to audit **the state of the room itself**: is it tidy, clean, labelled, safe, and does it stay that way.
Labs run this as a 5S audit (Sort, Set in order, Shine, Standardize, Sustain), today on paper or in Excel,
with photos in someone's phone and fixes nobody follows up.

**Field constraint (owner, 2026-12-21):** personal phones cannot reach the internal network where Lab Mango
runs. Auditors who bring a company computer (or tablet) on the internal network **enter results directly**
while walking the room (`entry_mode = live`). Auditors without one **print, walk, and enter later** on a
company computer (`entry_mode = paper`). Neither is mandatory: the auditor picks the mode when starting
the audit, can switch while the audit is in progress, and both use the same API, rules and report.

The feature is done when:

1. **AC1.** A lab operator (and, per **D2**, the owner of the room, station or bench) can start a 5S audit
   of one room, station or bench from a picker (or a QR scan on a company device).
2. **AC2.** The audit shows the checks of a published template grouped by the five pillars. Each check is
   scored 0 to 5 or marked not applicable, with an optional remark.
3. **AC3.** A check scored at or below its template's photo threshold cannot be submitted without at least
   one photo attached to that answer. Photos are JPEG, PNG, WebP or HEIC/HEIF (iPhone default), at most
   15 MB as uploaded; the server stores a re-encoded JPEG.
4. **AC4.** Submitting freezes the audit: per-pillar percentages, total percentage and band are computed
   once and stored; answers, photos and scores can no longer change.
5. **AC5.** A reviewer (room owner or lab operator, not the auditor) can sign the audit off or send it back
   once with a comment.
6. **AC6.** Any answer can raise a fix (or a red tag for Sort) with an owner and a due date. A fix can be
   completed only with an **after** photo, and is verified or reopened by the auditor, the room owner or a
   lab operator.
7. **AC7.** Templates are versioned. Publishing creates an immutable version; an audit pins the version it
   started with and snapshots each check's text, so editing a template never changes an old report.
8. **AC8.** Schedules create audits on a cadence for a target and rotate the auditor; due, overdue and
   assigned fixes notify the right people in-app and in Teams.
9. **AC9.** Trends: per target, the total and per-pillar score of the last 24 submitted audits; an overview
   lists every audited target with its latest score, band, next due date and open fixes.
10. **AC10.** Every write is safe to retry (Idempotency-Key or natural target state), so a dropped
    connection during entry or a double click never doubles an answer, a photo or a fix.
11. **AC11.** A submitted audit renders as a printable report: header, score and radar, every answer with
    remarks and photos, before and after pairs, and open fixes.
12. **AC12.** An in-progress audit prints as an A4 audit sheet: target, audit code and QR, the checks by
    pillar with boxes 0 to 5 and N/A, a photo number column, remark lines, the previous audit's open fixes
    to recheck, and Lab Mango hints computed at print time.
13. **AC13.** On a company computer the auditor (or a holder of `five_s_audit.conduct`) enters a paper audit
    in one screen: scores by keyboard, all photos dropped in at once, photos ordered by the time they were
    taken (read from the photo's EXIF on the server) and numbered P1, P2 in that order, each photo assigned
    to a check by typing its number or dragging it. The audit records the date of the walk
    (`conducted_on`) separately from the entry and submit times.

Out of scope for this design: AI photo scoring, face blurring, PDF generation on the server (the report and
the audit sheet are print stylesheets), reading handwriting from a scanned sheet, an offline mobile app, and
linking 5S into the leaderboard (see **D5**). How photos travel from the camera to the company computer is
company policy, not app behavior (Q5).

## Current state (from repository evidence, `main` 6986ad2)

| Area | Evidence | What it gives this feature |
|---|---|---|
| Scoped audit sessions | `core/labs/models/auditing/audit_session.py` (`AuditSession`, `AuditSessionItem`) | Root FK pattern (one of building/room/station/bench, enforced by check constraints), status machine helper `ensure_audit_session_transition`, item snapshots, idempotency columns `idempotency_key` + `request_hash` |
| Safe writes | `core/labs/features/resource_audit/application/sessions.py`, `commands.py:93 advisory_xact_lock` | Advisory lock per `(actor, key)`, lock order session then item, replay header `Idempotency-Replayed` |
| Access | `core/labs/features/base/access.py LAB_OPERATIONS_ACCESS`; `docs/architecture/access-matrix.md` | `lab_operations.manage` is held by Lab Coordinator and Lab Administrator; Entra delegated tokens accepted on audit routes via `with_entra_access_token` |
| Resource ownership | `core/labs/models/resource/base/resource.py` (`ResourceModel.owner`, `department`, `group`) | Room, Station and Bench all inherit `ResourceModel`, so each has an owner for D2 and for notifications |
| Image upload | `core/labs/features/base/resource_images.py` | Pillow content sniffing, 5 MB cap, JPEG/PNG/GIF/WebP allow-list, multipart with exactly one `file` part, `get_media_url` (MinIO presigned or absolute media URL) |
| Attachment storage | `core/service_desk/models/attachment.py`, `.../application/attachment_scanner.py` | `storage_key`, `sha256`, `size`, `content_type`, `scan_status` with pluggable scanner and integrity check |
| Notifications | `core/labs/features/procurement/application/notifications.py`, `telemetry/application/alerts.py` | In-app `Notification` rows written in the transaction, websocket push on commit, Teams card via `queue_teams_message` |
| Scheduling | `config/settings/base.py CELERY_BEAT_SCHEDULE`, `django_celery_beat` DatabaseScheduler | Periodic idempotent tasks, crontab entries |
| Calibration | `core/labs/features/equipment/queries/equipment.py calibration_status_expression` | Hint for the "calibration in date" check |
| Support Desk | `core/service_desk/features/tickets/public.py` | Optional "raise ticket" from a fix (phase 4) |
| Frontend audit | `beauty/src/features/resource-audit/` (`StartAuditSessionModal`, `ScanOmnibar`, `CameraQrModal`, `storage/auditStorage.ts` IndexedDB, `hooks/useAuditSync.ts`, `SessionChecklistPanel`, `CompleteSessionModal`) | Start flow, QR scan, offline queue with idempotency keys, checklist and submit patterns |

Nothing in the code models a checklist, a score or a corrective action today.

## Proposed behavior and invariants

### Concepts

| Term | Meaning |
|---|---|
| Pillar | One of `sort`, `set_in_order`, `shine`, `standardize`, `sustain` (fixed enum, ordered) |
| Template | A named checklist for one kind of area, e.g. "E/E test lab". Has versions |
| Check | One question in a template version, belongs to one pillar |
| Target | Exactly one room, station or bench (**D1**) |
| Audit | One run of one template version against one target |
| Answer | The score (0 to 5, or N/A) and remark for one check in one audit |
| Photo | An image on an audit, optionally tied to an answer or a fix |
| Fix | A corrective action raised from an answer. Kind `fix` or `red_tag` |
| Schedule | "Audit this target with this template every N weeks, auditors in this rotation" |
| Entry mode | `live`: answer directly in the runner on a company computer or tablet on the internal network. `paper`: print the sheet, walk, enter later on a company computer. Chosen at start, switchable while `in_progress` |
| Walk date | `conducted_on`: the day the auditor was in the room. Trends, "on schedule" and the report use it |

### Field capture: print, walk, enter later (optional)

For auditors without a company device in the room. Live entry needs none of this section except
`conducted_on` and photo capture times, which both modes share.

```mermaid
sequenceDiagram
    actor A as Auditor
    participant PC as Company computer
    participant LM as Lab Mango
    A->>PC: Start audit (or open a scheduled one)
    PC->>LM: POST /five-s/audits {entry_mode: paper}
    PC->>LM: GET /five-s/audits/{uid}/sheet
    PC-->>A: Print A4 audit sheet
    Note over A: Walk the room with the sheet and an allowed camera.<br/>Tick 0-5 or N/A, write photo numbers P1, P2... and remarks.
    A->>PC: Back at a company computer, open "Enter results"
    PC->>LM: PATCH audit {conducted_on}
    loop each photo (dropped all at once)
        PC->>LM: POST photos (Idempotency-Key)
        LM-->>PC: taken_at from EXIF, sequence P-number
    end
    PC->>LM: PUT answers (keyboard entry), PATCH photo {answer_id}
    PC->>LM: POST fixes
    PC->>LM: POST actions/submit
```

1. **Start and print.** The auditor starts the audit on a company computer (or opens the scheduled one the
   notification links to) and prints the sheet. Printing records `sheet_printed_at`; reprinting is allowed
   and prints the same audit code. Hints are computed at start and refreshed at print.
2. **Walk.** On paper: a score box per check, a photo number column and a remark line. Photo numbers are
   written in the order the photos are taken (P1 is the first photo of the walk). The sheet asks for an
   overview photo first, so P1 is normally the overview. Open fixes from the previous audit are printed at
   the end so Sustain check 1 can be judged on the spot.
3. **Enter.** The entry screen shows the checks as a table (the same order as the sheet) and a photo tray.
   - Scores by keyboard: `0` to `5`, `N` for N/A, `Enter` to the next row, `Tab` to the remark; the screen
     saves each row as it is left (`PUT answers`).
   - Photos: the auditor drops all files at once. Each uploads on its own request with its own
     Idempotency-Key. The server reads `DateTimeOriginal` from EXIF **before** stripping metadata and returns
     `taken_at` (`taken_at_source = exif`); without EXIF it uses the file's last-modified time sent by the
     browser (`client`), else the upload time (`upload`). The tray sorts by `taken_at`, then by filename, and
     the server numbers the audit's photos `sequence` 1, 2, 3 in that order. These are the P-numbers.
   - Assigning: the row's "Photos" field takes P-numbers ("3, 4") or photos are dragged onto a row. The
     first photo defaults to `overview`; unassigned photos stay `general`. Markup can be added here.
   - A photo whose `taken_at` is not on `conducted_on` (± 1 day) is flagged `time_mismatch` on the entry
     screen and in the report. It is not rejected: phone clocks and time zones are not reliable.
   - Fixes are raised from a row, as in live mode.
4. **Submit.** Same rules as live mode (I3), plus `conducted_on` is required, not in the future and not
   before the audit's `started_at` date minus 1 day (sheets are printed before the walk, but a scheduled
   audit can be walked on the day it appears).

Who may enter: the auditor, or a holder of `five_s_audit.conduct` on the auditor's behalf (e.g. a
coordinator types up a colleague's sheet). Every answer and photo records `answered_by` / `uploaded_by`;
the report shows "Walked by X on <date>, entered by Y on <date>".

Entry reminder: a paper audit still `in_progress` `FIVE_S_ENTRY_REMINDER_DAYS` (default 2) after
`sheet_printed_at` reminds the auditor once a day (in-app).

A sequence is renumbered only while the audit is `in_progress`, when photos are added or deleted; P-numbers
are frozen at submit so the report matches the paper.


### Scoring (**D3**)

Each check is scored by **counting problems found**, so two auditors land on the same number:

| Problems found | 0 | 1 | 2 | 3 | 4 | 5 or more |
|---|---|---|---|---|---|---|
| Score | 5 | 4 | 3 | 2 | 1 | 0 |

- Each check has a weight 1, 2 or 3 (safety and quality checks weigh more).
- N/A answers are excluded from both numerator and denominator.
- `pillar_pct = round(100 × Σ(score × weight) / Σ(5 × weight))` over the pillar's applicable answers.
  A pillar with no applicable answers is `null` and is excluded from the total.
- `total_pct = round(mean of non-null pillar_pct)`. Pillars weigh equally so that one long pillar does not
  dominate.
- Band from the template version: `good` if `total_pct ≥ good_from` (default 80), `needs_work` if
  `≥ poor_below` (default 60), else `poor`.
- **Critical cap:** if any answer to a check with `is_critical = true` scores `≤ 2`, the band is at best
  `needs_work`, whatever the percentage. The report states why.
- Rounding: half up, done once at submit, stored as integers. Nothing recomputes a submitted audit.

### Photo rule (**D4**)

Per check, `photo_rule` is one of:

| Value | Rule at submit |
|---|---|
| `never` | No photo required (photos still allowed) |
| `on_low` (default) | An answer with `score ≤ template_version.photo_threshold` (default 2) needs ≥ 1 photo |
| `always` | Every non-N/A answer needs ≥ 1 photo |

Per template version, `require_overview_photo` (default `true`) requires one photo of kind `overview` on the
audit. Submit fails with `422 photo_required` listing the answer ids that lack one.

### Auto hints

A check may have `auto_source`. At audit start the backend computes a **hint** for the check from Lab Mango
data and stores it on the answer as `hint` (text) and `hint_score` (suggested score or null). Hints never
set the score; the auditor still answers.

| `auto_source` | Hint computed from |
|---|---|
| `placement` | Count of active equipment whose latest inventory audit in this target is `FAIL`/`MISSING`, or whose placement differs from the last completed inventory session of the target. Link to start an inventory audit session scoped to this target |
| `calibration` | Count of active equipment placed under the target with `calibration_status = overdue` |
| `previous_fixes` | Fixes from the previous submitted audit of the same target: open, done, verified, reopened |
| `schedule` | Whether this audit was walked within its schedule window (`conducted_on` vs `due_on`: `on_time`, `late by N days`, `unscheduled`); computed at submit |
| `trend` | Totals of the last three submitted audits of the target |

### Audit lifecycle

```mermaid
stateDiagram-v2
    [*] --> scheduled: schedule tick
    [*] --> in_progress: start
    scheduled --> in_progress: start
    scheduled --> cancelled: cancel / expired
    in_progress --> submitted: submit (rules pass)
    in_progress --> cancelled: cancel
    submitted --> reviewed: review approve
    submitted --> in_progress: review return (once)
    reviewed --> [*]
    cancelled --> [*]
```

Invariants:

- **I1.** At most one audit per target in `scheduled` or `in_progress` (partial unique constraints, one per
  root FK). Starting a second returns `409 five_s_audit_open` with the open audit's uid.
- **I2.** Answers and photos can be written only while `in_progress`. Fixes can be raised while
  `in_progress` or `submitted`, and progressed in any audit state except `cancelled`.
- **I3.** Submit requires every check answered (score or N/A), the photo rule met and, if the template
  version demands it, an overview photo. It computes and stores scores in the same transaction.
- **I4.** `review return` is allowed once per audit (`returned_count ≤ 1`); it moves the audit back to
  `in_progress` and clears stored scores. A second return is `409 five_s_audit_return_limit`.
- **I5.** The reviewer must not be the auditor (`422 reviewer_is_auditor`), unless the actor is a lab
  administrator and the target has no other owner or operator (logged).
- **I6.** A cancelled audit keeps its answers and photos for history but is excluded from trends and from
  "previous audit" lookups.
- **I7.** A `scheduled` audit whose `due_on` is more than `FIVE_S_SCHEDULED_EXPIRY_DAYS` (default 14) in
  the past is cancelled by the schedule tick with reason `expired`; the schedule records a miss. An audit
  that is `in_progress` (printed, waiting for entry) never expires.
- **I12.** `conducted_on` is required at submit for both entry modes (live mode sets it to the start date
  and lets the auditor correct it).
- **I13.** Switching `entry_mode` while `in_progress` keeps every answer, photo and fix; it only changes
  which screen opens the audit and whether entry reminders apply. A paper audit can be finished in the live
  runner and the other way round. Trends, the overview's "latest", "previous audit" and the `schedule`
  hint order and compare by `conducted_on`, then `submitted_at`.

### Fix lifecycle

```mermaid
stateDiagram-v2
    [*] --> open: raise
    open --> done: complete (after photo)
    done --> verified: verify
    done --> open: reopen (with comment)
    verified --> open: reopen at a later audit
    open --> cancelled: cancel (with comment)
```

- **I8.** `complete` requires at least one photo of kind `after` linked to the fix
  (`422 after_photo_required`).
- **I9.** Only the fix owner (or a lab operator) completes; only the auditor, the target owner or a lab
  operator verifies or reopens; the completer cannot verify their own fix unless they are a lab
  administrator.
- **I10.** A red tag (`kind = red_tag`) needs a decision before completion: `dispose`, `move`, `keep` or
  `return_to_owner`. When the item is an inventory resource, `resource_uid` links it; completing a red tag
  never changes the resource (the same rule as inventory audits: audits never mutate lifecycle).
- **I11.** Overdue is derived (`status = open and due_on < today`), not stored.

### Template versions

- A template has many versions; exactly one version per template may be `published` (partial unique).
  Publishing a draft retires the previous published version. Retired versions stay readable.
- A published or retired version and its checks are immutable (enforced in the application layer and by
  `PROTECT` from answers).
- A data migration seeds template **"E/E test lab 5S"** v1 with the 25 checks in
  [Appendix A](#appendix-a-default-checklist-ee-test-lab), published. The migration creates it only when
  no template with its `code` exists, so a deleted seed is not recreated.

### Schedules

- A schedule targets one room, station or bench with one template (latest published version at creation
  time of each audit), a cadence (`weekly`, `every_2_weeks`, `monthly`, `every_2_months`), a start date and
  an ordered rotation of auditors (users). Rotation empty means "the target's owner".
- The schedule tick (Celery beat, hourly) creates a `scheduled` audit when `next_due_on - lead_days ≤
  today`, assigns the next auditor in rotation, advances `next_due_on`, and notifies. Unique
  `(schedule, due_on)` on audits makes the tick idempotent.

## Module ownership and allowed dependencies

```
core/labs/models/auditing/five_s.py          # models (labs app, app_label "labs")
core/labs/features/five_s_audit/
  public.py            # functions other features may call (latest_score_for_target, open_fix_count)
  contracts.py         # enums and DTOs shared with api (Pillar, Band, PhotoRule, AutoSource ...)
  exceptions.py        # domain errors -> problem codes
  application/
    templates.py       # create_draft, update_draft, publish, retire
    audits.py          # start, save_answer, submit, review, cancel
    photos.py          # add_photo, delete_photo
    fixes.py           # raise_fix, complete, verify, reopen, cancel
    schedules.py       # create/update schedule, tick
    scoring.py         # pure functions: pillar_pct, total_pct, band (no ORM)
    hints.py           # auto hints; reads other features via their public.py only
    notifications.py   # in-app + Teams, written in transaction, pushed on commit
  queries/
    audits.py templates.py fixes.py trends.py overview.py
  api/ serializers.py views.py urls.py
  tasks.py             # Celery: schedule tick, overdue fix reminders
  docs/                # spec.md + architecture.md when the feature lands (proposal moves here)
  tests/
```

Allowed dependencies: `core.labs.features.base` (views, access, image upload helpers),
`core.labs.features.resource_audit.public` (latest audit per resource, for the `placement` hint),
`core.labs.features.equipment.public` (calibration status), `core.labs.features.locations.public`
(target lookup and active placement under a target), `core.users.public` (permissions, users),
`core.websocket.public` (Teams), `core.infrastructure.storage` (media URLs),
`core.service_desk.features.tickets.public` (phase 4 only). Nothing imports `five_s_audit` internals; other
features use `five_s_audit.public`.

## API contract

All routes under `/api/labs/`, slashless, schema tag `5S Audit`, response envelopes and problem responses
per [response standard](../api/response-standard.md). New endpoints only; no breaking change. Create
writes (start, photo, fix) accept an optional `Idempotency-Key` header with the same semantics as resource audit scans
(same key and body replays with `Idempotency-Replayed: true`; same key, other body is
`422 idempotency_key_reuse`).

### Templates

| Method and path | Permission | Contract |
|---|---|---|
| `GET /five-s/templates` | conduct | List templates with their published version summary |
| `POST /five-s/templates` | manage | Create template + draft v1 `{code, name, target_kinds[]}` |
| `GET /five-s/templates/{template_id}/versions/{version}` | conduct | Version with checks ordered by pillar, position |
| `POST /five-s/templates/{template_id}/versions` | manage | New draft copied from the published version |
| `PATCH /five-s/template-versions/{version_id}` | manage | Edit a draft: thresholds, `require_overview_photo`, checks (full replace list) |
| `POST /five-s/template-versions/{version_id}/actions/publish` | manage | Publish; retires the previous published version |
| `POST /five-s/template-versions/{version_id}/actions/retire` | manage | Retire (only if not the only published version used by an active schedule: `409 template_in_use`) |

### Audits

| Method and path | Permission | Contract |
|---|---|---|
| `GET /five-s/audits` | conduct, or read-own | Paged list; filters `target_kind`, `room_id`, `station_id`, `bench_id`, `status`, `band`, `auditor_id`, `started_at_gte`, `started_at_lt`, `q` |
| `POST /five-s/audits` | conduct (+ owner rule D2) | Start `{target: {kind, id} \| {qr_uid}, template_id, entry_mode: live \| paper}` (required); snapshots checks into answers; computes hints. `409 five_s_audit_open` per I1. Idempotency-Key |
| `GET /five-s/audits/{audit_uid}` | conduct, or read-own | Audit with answers (pillar order), photos (URLs), fixes, scores if submitted |
| `PATCH /five-s/audits/{audit_uid}` | auditor or conduct | `notes`, `conducted_on`, `entry_mode` while `in_progress` |
| `GET /five-s/audits/{audit_uid}/sheet` | auditor or conduct | Print projection: target, audit code (short form of uid), QR payload, checks by pillar with guidance, hints refreshed now, previous audit's open fixes. Sets `sheet_printed_at` (first print) via `POST .../actions/mark-printed`, which the print view calls; GET stays safe |
| `POST /five-s/audits/{audit_uid}/actions/mark-printed` | auditor or conduct | Records `sheet_printed_at` if empty; natural target state |
| `PUT /five-s/audits/{audit_uid}/answers/{answer_id}` | auditor or conduct | `{score: 0..5 \| null, not_applicable: bool, remark}`; natural target state (repeat = same state). `409 five_s_audit_closed` if not `in_progress` |
| `POST /five-s/audits/{audit_uid}/actions/start` | auditor | `scheduled -> in_progress` |
| `POST /five-s/audits/{audit_uid}/actions/submit` | auditor | Validates I3, stores scores. Already submitted with no changes: `200` replay. Errors `422 answers_missing`, `422 photo_required` |
| `POST /five-s/audits/{audit_uid}/actions/review` | reviewer | `{decision: approve \| return, comment}`; I4, I5 |
| `POST /five-s/audits/{audit_uid}/actions/cancel` | auditor or manage | `{reason}` |
| `GET /five-s/audits/{audit_uid}/report` | conduct, or read-own | Report projection (same data, report shape: before/after pairs resolved, previous audit comparison) |

### Photos

| Method and path | Permission | Contract |
|---|---|---|
| `POST /five-s/audits/{audit_uid}/photos` | auditor or conduct (audit photos); fix owner (after photos) | `multipart/form-data`: one `file` part plus `kind` (`overview`, `before`, `after`, `general`), optional `answer_id`, `fix_id`, `client_modified_at`, `original_filename` (display only, never a path), `markup` (JSON). Returns `taken_at`, `taken_at_source`, `sequence`, `time_mismatch`. `413` over 15 MB, `415` for other types, `422` as resource images. Idempotency-Key |
| `PATCH /five-s/photos/{photo_uid}` | uploader or conduct | `answer_id`, `kind`, `markup`, `caption` while the owning audit is `in_progress` (or for `after` photos, while the fix is `open`). Assigning a photo to an answer is how paper entry links P-numbers to checks |
| `DELETE /five-s/photos/{photo_uid}` | uploader | Same window as PATCH; soft delete (`deleted_at`) |
| `PUT /five-s/targets/{kind}/{id}/reference-photo` | manage or target owner | Phase 4: reference photo for the "layout matches reference" check |

### Fixes

| Method and path | Permission | Contract |
|---|---|---|
| `GET /five-s/fixes` | conduct, or own fixes | Filters `status`, `overdue`, `owner_id`, `room_id`, `audit_uid`, `kind` |
| `POST /five-s/audits/{audit_uid}/fixes` | auditor or manage | `{answer_id, kind, title, description, owner_id, due_on, resource_uid?}`; Idempotency-Key |
| `PATCH /five-s/fixes/{fix_uid}` | auditor or manage | Title, description, owner, due date while `open` |
| `POST /five-s/fixes/{fix_uid}/actions/complete` | fix owner or manage | `{note, red_tag_decision?}`; I8, I10 |
| `POST /five-s/fixes/{fix_uid}/actions/verify` | verifier (I9) | `done -> verified` |
| `POST /five-s/fixes/{fix_uid}/actions/reopen` | verifier (I9) | `{comment}` required |
| `POST /five-s/fixes/{fix_uid}/actions/cancel` | auditor or manage | `{comment}` required |
| `POST /five-s/fixes/{fix_uid}/actions/raise-ticket` | manage | Phase 4: creates a Support Desk ticket linked to the target and stores `ticket_key` |

### Schedules, overview and trends

| Method and path | Permission | Contract |
|---|---|---|
| `GET POST /five-s/schedules` | manage | `{target, template_id, cadence, start_on, lead_days, rotation: [user_id]}` |
| `PATCH DELETE /five-s/schedules/{schedule_id}` | manage | Delete = deactivate (`is_active = false`); open scheduled audits stay |
| `GET /five-s/overview` | conduct | One row per audited or scheduled target: latest submitted score and band, previous score, next due, open and overdue fix counts. Filters `building_id`, `department_id`, `owner_id`, `band`, `overdue` |
| `GET /five-s/trends` | conduct, or read-own | `?target_kind&target_id&limit≤24`: series of `{audit_uid, submitted_at, total_pct, pillar_pct{...}}` |

### Problem codes (new)

`five_s_audit_open` (409), `five_s_audit_closed` (409), `five_s_audit_return_limit` (409),
`answers_missing` (422, lists answer ids), `photo_required` (422, lists answer ids or `overview`),
`after_photo_required` (422), `red_tag_decision_required` (422), `reviewer_is_auditor` (422),
`template_not_published` (422), `template_in_use` (409), `target_kind_not_allowed` (422, template's
`target_kinds` excludes it), `conducted_on_required` (422), `conducted_on_invalid` (422, in the future or
before the start date minus 1 day), plus the existing `idempotency_key_reuse`, `payload_too_large`,
`unsupported_media_type`, `validation_failed`, `not_found`, `permission_denied`.

## Data model, constraints, concurrency

All models in `core/labs/models/auditing/five_s.py`, `app_label = "labs"`, exported from
`core/labs/models/__init__.py`, documented in the Labs model architecture document when implemented.

```mermaid
erDiagram
    FiveSTemplate ||--o{ FiveSTemplateVersion : has
    FiveSTemplateVersion ||--o{ FiveSCheck : has
    FiveSTemplateVersion ||--o{ FiveSAudit : "pinned by"
    FiveSSchedule ||--o{ FiveSAudit : creates
    FiveSAudit ||--o{ FiveSAnswer : has
    FiveSCheck ||--o{ FiveSAnswer : "answered by"
    FiveSAudit ||--o{ FiveSPhoto : has
    FiveSAnswer ||--o{ FiveSPhoto : "evidence"
    FiveSAnswer ||--o{ FiveSFix : raises
    FiveSFix ||--o{ FiveSPhoto : "after photos"
    FiveSFix ||--o{ FiveSFixEvent : logs
    Room ||--o{ FiveSAudit : target
    Station ||--o{ FiveSAudit : target
    Bench ||--o{ FiveSAudit : target
```

Note: the proposal page split template and version into one model for brevity; this design separates
`FiveSTemplate` and `FiveSTemplateVersion` so versioning has its own constraints, and adds the append-only `FiveSFixEvent`
(nine models; phase 4 adds `FiveSReferencePhoto`).

### Inheritance

| Model | Base classes | Kind |
|---|---|---|
| `FiveSTemplate`, `FiveSTemplateVersion`, `FiveSSchedule`, `FiveSAudit`, `FiveSFix` | `TimeStampedModel`, `UserStampedModel` | abstract (field reuse), as `AuditSession` |
| `FiveSCheck`, `FiveSAnswer`, `FiveSPhoto` | `TimeStampedModel` | abstract |
| `FiveSFixEvent` | `models.Model` | none (append-only log) |

### Target columns (shared shape)

`FiveSAudit` and `FiveSSchedule` (and phase 4 `FiveSReferencePhoto`) carry `target_room`, `target_station`,
`target_bench` (nullable FKs, `PROTECT`) plus `target_kind` (`room`, `station`, `bench`). Check constraint
`<model>_exactly_one_target`: exactly one FK is set and it matches `target_kind`. This mirrors
`audit_session_at_most_one_root`, but requires exactly one. Building is not a target (**D1**).

### `FiveSTemplate`

| Field | Type | Notes |
|---|---|---|
| `code` | `SlugField(64)`, unique | Stable key, used by the seed migration |
| `name` | `CharField(120)` | |
| `description` | `TextField`, blank | |
| `target_kinds` | `ArrayField(CharField(16))` | Subset of `room`, `station`, `bench`; non-empty (check `five_s_template_target_kinds_nonempty`) |
| `is_active` | `BooleanField`, default true | Inactive templates cannot start audits |

### `FiveSTemplateVersion`

| Field | Type | Notes |
|---|---|---|
| `template` | FK `FiveSTemplate`, `PROTECT` | |
| `version` | `PositiveSmallIntegerField` | Unique with template (`five_s_template_version_uniq`) |
| `status` | `draft`, `published`, `retired` | Partial unique `five_s_one_published_version` on `(template)` where `status = published` |
| `good_from`, `poor_below` | `PositiveSmallIntegerField` 0–100 | Defaults 80, 60; check `poor_below < good_from` |
| `photo_threshold` | `PositiveSmallIntegerField` 0–5 | Default 2 |
| `require_overview_photo` | `BooleanField` | Default true |
| `published_at`, `published_by` | datetime, FK user | Set on publish |

### `FiveSCheck`

| Field | Type | Notes |
|---|---|---|
| `version` | FK `FiveSTemplateVersion`, `CASCADE` | Cascade only matters for drafts; published versions are `PROTECT`ed by answers |
| `pillar` | enum of 5 | |
| `position` | `PositiveSmallIntegerField` | Unique `(version, pillar, position)` |
| `prompt` | `CharField(255)` | |
| `guidance` | `TextField`, blank | What counts as a problem, shown in the runner |
| `weight` | `PositiveSmallIntegerField` 1–3 | Check constraint |
| `photo_rule` | `never`, `on_low`, `always` | Default `on_low` |
| `is_critical` | `BooleanField` | Critical cap |
| `auto_source` | `none`, `placement`, `calibration`, `previous_fixes`, `schedule`, `trend` | Default `none` |

### `FiveSSchedule`

| Field | Type | Notes |
|---|---|---|
| target columns | see above | |
| `template` | FK `FiveSTemplate` | The latest published version is pinned per audit |
| `cadence` | `weekly`, `every_2_weeks`, `monthly`, `every_2_months` | |
| `start_on`, `next_due_on` | date | |
| `lead_days` | `PositiveSmallIntegerField`, default 2 | Audit appears this many days before `next_due_on` |
| `rotation` | `ArrayField(BigIntegerField)` of user ids | Empty = target owner; resolved to active users at tick time |
| `rotation_index` | `PositiveSmallIntegerField` | |
| `is_active` | bool | Partial unique `five_s_schedule_one_active_per_target` per target FK and template |
| `missed_count` | `PositiveIntegerField` | Incremented when a scheduled audit expires (I7) |

### `FiveSAudit`

| Field | Type | Notes |
|---|---|---|
| `uid` | UUID, unique | Public id in URLs |
| target columns | see above | Partial uniques `five_s_audit_one_open_per_room/station/bench` where `status in (scheduled, in_progress)` (I1) |
| `template_version` | FK `FiveSTemplateVersion`, `PROTECT` | Must be `published` at start |
| `schedule` | FK `FiveSSchedule`, `SET_NULL`, null | |
| `due_on` | date, null | Unique `(schedule, due_on)` where schedule is not null (`five_s_audit_schedule_due_uniq`) |
| `status` | `scheduled`, `in_progress`, `submitted`, `reviewed`, `cancelled` | Transition helper `ensure_five_s_audit_transition` |
| `entry_mode` | `live`, `paper` | Required at start (the UI asks); switchable while `in_progress` (I13) |
| `conducted_on` | date, null | Walk date; required (check constraint) when `status in (submitted, reviewed)` |
| `sheet_printed_at` | datetime, null | First print |
| `auditor` | FK user, `PROTECT` | Assigned or starter |
| `reviewer` | FK user, null | |
| `started_at`, `submitted_at`, `reviewed_at`, `cancelled_at` | datetime, null | Check constraints tie each to its status |
| `cancel_reason` | `CharField(255)` | `expired` for I7 |
| `returned_count` | `PositiveSmallIntegerField` | Check `≤ 1` |
| `review_comment`, `notes` | text | |
| `total_pct` | `PositiveSmallIntegerField`, null | Null unless `submitted`/`reviewed` (check constraint) |
| `pillar_pct` | `JSONField`, null | `{"sort": 84, ...}`, null pillar allowed |
| `band` | `good`, `needs_work`, `poor`, null | |
| `capped_by_critical` | bool | |
| `previous_audit` | FK self, `SET_NULL`, null | Latest submitted or reviewed audit of the same target at start |
| `idempotency_key`, `request_hash` | as `AuditSession` | Unique `(auditor, idempotency_key)` where key not null |

Indexes: `(target_room, -conducted_on)`, `(target_station, -conducted_on)`, `(target_bench,
-conducted_on)` for trends and "latest"; `(status, entry_mode, sheet_printed_at)` for entry reminders; `(status, due_on)` for the tick; `(auditor, status)`.

### `FiveSAnswer`

| Field | Type | Notes |
|---|---|---|
| `audit` | FK `FiveSAudit`, `CASCADE` | |
| `template_check` | FK `FiveSCheck`, `PROTECT` | Unique `(audit, template_check)`. Not named `check`: that would shadow `Model.check()` |
| `pillar`, `position`, `prompt`, `guidance`, `weight`, `photo_rule`, `is_critical` | snapshot copies | Frozen at start (AC7) |
| `score` | `PositiveSmallIntegerField`, null | Check `0..5` |
| `not_applicable` | bool | Check: not both `score` set and `not_applicable` |
| `remark` | `CharField(500)` | |
| `hint`, `hint_score` | `CharField(255)`, small int null | From auto source |
| `answered_by`, `answered_at` | FK user, datetime | |

### `FiveSPhoto`

| Field | Type | Notes |
|---|---|---|
| `uid` | UUID, unique | |
| `audit` | FK `FiveSAudit`, `CASCADE` | Every photo belongs to an audit (after photos: the fix's audit) |
| `answer` | FK `FiveSAnswer`, `SET_NULL`, null | |
| `fix` | FK `FiveSFix`, `SET_NULL`, null | |
| `kind` | `overview`, `before`, `after`, `general` | Check: `after` requires `fix` |
| `storage_key` | `CharField(255)`, unique | `five_s/photos/<yyyy>/<mm>/<uuid>.jpg`; never the client filename |
| `original_filename` | `CharField(255)`, blank | Display only (helps match camera files), sanitized |
| `original_format` | `jpeg`, `png`, `webp`, `heif` | Format as uploaded |
| `sequence` | `PositiveSmallIntegerField`, null | P-number within the audit, by `taken_at` then filename; unique `(audit, sequence)` for non-deleted audit photos (`kind != after`); frozen at submit |
| `file` | `ImageField` | Same storage as resource images (MinIO when enabled) |
| `content_type`, `size`, `sha256`, `width`, `height` | | Sniffed and computed on upload |
| `taken_at` | datetime | From EXIF `DateTimeOriginal` (+ `OffsetTimeOriginal`, else the lab's `TIME_ZONE`), else `client_modified_at`, else upload time |
| `taken_at_source` | `exif`, `client`, `upload` | |
| `time_mismatch` | bool | `taken_at` not within `conducted_on` ± 1 day; recomputed when `conducted_on` changes |
| `caption` | `CharField(255)` | |
| `markup` | `JSONField`, default list | Shapes in normalized 0–1 coordinates: `{type: circle\|arrow\|rect, x, y, w, h, color}`, ≤ 20 shapes, validated |
| `uploaded_by` | FK user | |
| `scan_status` | as `TicketAttachment` | Pluggable scanner via `FIVE_S_PHOTO_SCANNER`; default integrity check |
| `deleted_at` | datetime, null | Soft delete |
| `idempotency_key`, `request_hash` | | Unique `(uploaded_by, idempotency_key)` |

On upload the server reads the EXIF capture time and orientation, then re-encodes the image with Pillow to
JPEG (quality 85, long edge at most 2560 px, orientation applied), which drops all metadata including GPS.
Only the re-encoded file is stored. Uploads come from a company computer with camera originals (typically
2 to 8 MB, HEIC from iPhones), so the cap is 15 MB per file (`FIVE_S_PHOTO_MAX_BYTES`), separate from the
5 MB resource image cap. HEIC/HEIF needs `pillow-heif` (new dependency, Q4); until it is approved the
endpoint returns `415` with a hint to set the iPhone camera to "Most Compatible" (JPEG). Decoding runs with
Pillow's decompression-bomb limit (`Image.MAX_IMAGE_PIXELS`, 64 MP) and a per-request timeout.

### `FiveSFix`

| Field | Type | Notes |
|---|---|---|
| `uid` | UUID, unique | |
| `audit` | FK `FiveSAudit`, `PROTECT` | |
| `answer` | FK `FiveSAnswer`, `PROTECT` | |
| `kind` | `fix`, `red_tag` | |
| `title` | `CharField(160)` | |
| `description` | text | |
| `owner` | FK user, `PROTECT` | |
| `due_on` | date | Check `due_on ≥ created date` at creation (application rule) |
| `status` | `open`, `done`, `verified`, `cancelled` | Transition helper; reopen returns to `open` and increments `reopened_count` |
| `red_tag_decision` | `dispose`, `move`, `keep`, `return_to_owner`, blank | Check: blank unless `kind = red_tag`; required to complete a red tag |
| `resource_uid` | UUID, null | Optional link to an inventory resource (red tags) |
| `ticket_key` | `CharField(32)`, blank | Phase 4 Support Desk link |
| `completed_at`, `completed_by`, `verified_at`, `verified_by` | | |
| `last_comment` | text | Reopen and cancel comments; full history in `FiveSFixEvent` |
| `idempotency_key`, `request_hash` | | |

`FiveSFixEvent` (append-only: `fix`, `event` enum, `actor`, `comment`, `at`) records every transition for
the report and the fix drawer. It holds no state of its own.

### Write paths

Lock order everywhere: `FiveSSchedule` → `FiveSAudit` → `FiveSAnswer` (by pk) → `FiveSFix` (by pk).

| Write path | Race | Guard (constraint / lock order) | Idempotency | Concurrency test |
|---|---|---|---|---|
| Start audit | Two auditors start the same room | Partial uniques `five_s_audit_one_open_per_*`; `IntegrityError` → `409 five_s_audit_open` | Key: advisory lock `five-s-audit:{actor}:{key}` + `(auditor, idempotency_key)` | Two threads start same target: one 201, one 409 |
| Save answer | Two devices of one auditor | `select_for_update` on audit (status check), then answer | Natural target state (PUT) | Interleaved PUTs end in the last write; closed audit → 409 |
| Add photo | Retry after timeout; many photos uploaded in parallel during paper entry | Audit locked for status; `sequence` renumbered for the whole audit inside that lock (rows locked by pk); unique `(uploaded_by, idempotency_key)` and `(audit, sequence)` | Key | Same key twice → one row; 20 parallel uploads → sequences 1..20 with no gaps or duplicates, ordered by `taken_at` |
| Assign photo to answer | Two editors drag the same photo | Audit lock, then photo | Natural target state (PATCH) | Last write wins; closed audit → 409 |
| Set `conducted_on` | Entry while photos upload | Audit lock; `time_mismatch` recomputed for its photos in the same transaction | Natural target state | Flags consistent after both commit |
| Submit | Submit while a photo upload commits | Audit `select_for_update`; photo insert also locks audit first | Natural: already `submitted` with identical answers → 200 replay | Submit and photo upload in parallel: either photo counted or upload gets 409 |
| Review | Two reviewers | Audit lock; transition helper | Natural target state | Second approve returns 200 replay; return after approve → 409 |
| Raise fix | Double tap | Audit lock | Key | Same key twice → one fix |
| Complete / verify / reopen fix | Owner completes while verifier reopens | `select_for_update` on fix; transition helper | Natural target state | Verify on `open` → 409 |
| Schedule tick | Two beat workers | `select_for_update(skip_locked=True)` on due schedules; unique `(schedule, due_on)` | Natural (unique) | Two ticks in parallel → one audit per due date |
| Publish version | Two admins publish two drafts | Template row lock; partial unique `five_s_one_published_version` | Natural | Parallel publish → one published, other 409 |

## Read paths and query budget

| Endpoint | Query function | Prefetch / annotations | Budget | Page cap |
|---|---|---|---|---|
| `GET /five-s/audits` | `queries.audits.list_audits` | `select_related` target FKs, auditor, template_version__template; annotate open fix count | 2 (count + page) | 100 |
| `GET /five-s/audits/{uid}` | `queries.audits.get_audit` | answers (ordered), photos (not deleted), fixes + owner | 5 | — |
| `GET /five-s/audits/{uid}/sheet` | `queries.audits.get_sheet` | answers (ordered), hints (recomputed: one query per auto source), previous audit's open fixes | 8 | — |
| `GET /five-s/audits/{uid}/report` | `queries.audits.get_report` | as detail + previous audit pillar scores + fix events | 7 | — |
| `GET /five-s/fixes` | `queries.fixes.list_fixes` | audit target, owner; annotate `is_overdue` | 2 | 100 |
| `GET /five-s/overview` | `queries.overview.list_targets` | `Subquery` latest/previous submitted audit per target via the `(target_*, -submitted_at)` indexes; `Count` open/overdue fixes with `filter=` | 3 (one per target kind) + count | 100 |
| `GET /five-s/trends` | `queries.trends.series` | values only | 1 | 24 points |
| `GET /five-s/templates` | `queries.templates.list` | published version via `FilteredRelation` | 2 | 100 |

Photo URLs come from `get_media_url` per row (no query). Every list endpoint gets an
`assertNumQueries` test.

## Authorization and threat notes

New permissions in `core/users/permissions.py` (regenerate `access-matrix.md`):

| Permission | Allows | Default roles |
|---|---|---|
| `five_s_audit.conduct` | Start and run audits of any target, raise fixes, read all audits, overview and trends | Lab Coordinator, Lab Administrator |
| `five_s_audit.manage` | Templates, schedules, cancel any audit, act on any fix | Lab Administrator |

Object rules (application layer, tested):

- **D2 owner self-audit:** the owner of a room, station or bench may start and run audits of that target
  without `conduct`, and read that target's audits and trends.
- A fix owner may read the fix, its answer and the audit's photos tied to that answer, and complete the
  fix, without `conduct`.
- The reviewer of an audit is the target owner or a holder of `conduct` (I5).
- Lab Members without these rules see nothing (**D5**: scores are not shown lab-wide).

Threats:

- Uploads: content sniffing, type allow-list, size cap, decompression-bomb limit, server re-encode (drops
  EXIF and polyglot payloads), random storage key, presigned URLs when MinIO is on. Photos are only served
  to users who can read the audit. `pillow-heif` bundles libheif, a native parser: it is pinned, covered by
  pip-audit, and can be switched off with `FIVE_S_ACCEPT_HEIF = False`.
- Photos come from a device outside Lab Mango (a personal or company camera) and reach the company computer
  by whatever path the company allows. Many automotive labs restrict photos of prototypes on personal
  devices; the sheet prints a configurable line (`FIVE_S_SHEET_PHOTO_NOTICE`) with the lab's photo rule.
- The printed sheet carries the target name, check text and previous open fix titles. It carries no
  scores of other targets, no remarks and no personal data beyond the auditor's name.
- People in photos: the runner shows a reminder not to photograph people; the reference photo and
  overview photo prompts say "room or bench only". No automatic blurring in this design.
- `markup` JSON is validated against a schema (types, ≤ 20 shapes, numbers in 0–1); it is never rendered
  as HTML.
- Teams cards carry target name, score, band and counts only, never remarks or photo links.
- Entra delegated tokens are accepted on the audit, answer and photo routes, as on audit scan routes, so a
  company laptop or tablet signed in with the company account can use the live runner.

## Async and integration behavior

Celery beat entries (`config/settings/base.py`):

| Name | Task | Schedule | Behavior |
|---|---|---|---|
| `five-s-schedule-tick` | `labs.five_s_audit.tick_schedules` | hourly, minute 5 | Create due audits (I7 expiry first), notify assignee. Batched 200 schedules per run |
| `five-s-entry-reminders` | `labs.five_s_audit.remind_entries` | daily 09:00 | Paper audits printed `FIVE_S_ENTRY_REMINDER_DAYS` ago and not submitted: one in-app reminder per auditor per day |
| `five-s-fix-reminders` | `labs.five_s_audit.remind_fixes` | daily 08:00 (`CELERY_TIMEZONE`) | Due tomorrow and overdue fixes: one in-app notification per owner per day (dedupe key `five-s-fix:{owner}:{date}`), weekly Teams digest per target owner |

Notifications (in-app rows in the transaction, websocket push on commit, as procurement does):

| Event | Recipients | Channel |
|---|---|---|
| Audit scheduled (assigned) | assigned auditor | in-app, with a link to print the sheet |
| Paper audit not entered | auditor | in-app (daily, see entry reminders) |
| Audit submitted | target owner, reviewer candidates | in-app; Teams card to the lab operations channel when band is `poor` |
| Audit returned | auditor | in-app |
| Fix raised or reassigned | fix owner | in-app + Teams card to the owner |
| Fix done | auditor, target owner | in-app |
| Fix reopened | fix owner | in-app |
| Fix overdue | fix owner (daily), target owner (weekly digest) | in-app, Teams |

Email is not used in phase 1 to 3; the existing booking/service desk email channels can be added later.

## Frontend (beauty)

Feature folder `src/features/five-s-audit/`, Tailwind kit components only (no new UI library).

| Route | Screen | Reuses |
|---|---|---|
| `/five-s` | Overview: targets table with score, band badge, 6-audit heat strip, next due, open/overdue fixes; "Start audit" | DataGrid, filters, `AuditBadges` pattern |
| `/five-s/audits/:uid/sheet` | Audit sheet (print view, A4 portrait, black and white safe): header with target, audit code, QR, auditor, "Walked on ____"; one block per pillar with rows `# · check · guidance (short) · 0 1 2 3 4 5 N/A boxes · Photo no. · Remark`; previous open fixes; "New fixes" lines (what, who, by when); photo rule notice | print stylesheet |
| `/five-s/audits/:uid/enter` | Paper entry (desktop, opens for `paper` audits): left, the checks table in sheet order with keyboard scoring and a "Photos" P-number field per row; right, the photo tray (drop zone, thumbnails with P-number, time, `time_mismatch` badge, drag to a row, markup); top, "Walked on" date; bottom bar shows what blocks submit (missing scores, photo rule, walk date) | `SessionChecklistPanel`, `CompleteSessionModal` patterns; DataGrid keyboard navigation |
| `/five-s/audits/:uid` | Live runner (company laptop or tablet on the internal network, opens for `live` audits): pillar tabs with progress, check cards with 0–5 + N/A buttons, hint chip, remark, photo strip, "Add fix"; sticky submit bar | `SessionChecklistPanel`, `ChecklistShowMore`, `CompleteSessionModal` patterns |
| `/five-s/audits/:uid/report` | Report: score, radar, pillar bars vs previous audit, answers with photos, before/after pairs, fixes; print stylesheet | — |
| `/five-s/fixes` | Fixes: list by owner and due, overdue first; drawer with photos, events, complete (camera), verify, reopen | DataGrid, drawer |
| `/five-s/templates`, `/five-s/schedules` | Admin: template version editor (drag order within pillar), publish; schedules list and form | Form kit (RHF + Zod) |
| Room, station, bench detail | "5S" tab: trend chart, last audits, open fixes, reference photo (phase 4) | — |

- Start: `StartFiveSAuditModal` with target picker, template pre-selected from the target kind, and two
  equal buttons: "Enter now" (live runner) and "Print sheet, enter later" (paper). The modal remembers the
  user's last choice per device. The audit page offers "Switch to paper" and "Switch to direct entry"
  while `in_progress`. QR scan (`ScanOmnibar`, `CameraQrModal`) is offered on devices
  with a camera.
- Photo upload in paper entry: multi-file input and drag and drop; up to 4 uploads in flight; files sent as
  is (the browser can't decode HEIC, and the server reads EXIF before re-encoding); per-file progress and
  retry with the same Idempotency-Key. Thumbnails come from the server's re-encoded JPEG.
- Markup editor (circle, arrow, rectangle) on a canvas overlay; markup stored as JSON, never burned into the
  image.
- Live runner photo capture: on a tablet or a laptop with a camera, `<input type="file" accept="image/*"
  capture="environment">` opens the camera; on a laptop without one, the same multi-file upload as paper
  entry. The live runner is responsive: one column on a tablet, pillar tabs plus the photo strip side by side
  on a laptop.
- No offline outbox: both modes enter results while connected to the internal network. The idempotent
  writes keep a dropped Wi-Fi connection during entry harmless (the runner retries with the same keys).
- Navigation: entry "5S audit" in the inventory group beside "Inventory audit"
  (`src/components/layout/navigation.ts`), requiring `five_s_audit.conduct`; owners reach their targets'
  audits from the resource pages.
- Charts: small SVG radar and sparkline components on `--lm-*` tokens; pillar colors as tokens
  `--lm-5s-sort`, `--lm-5s-set`, `--lm-5s-shine`, `--lm-5s-standardize`, `--lm-5s-sustain` in
  `tokens.css` and `docs/design-system.md`.

## Migration, rollout, rollback

Each phase is one backend PR and one frontend PR; each is usable on its own.

| Phase | Backend | Frontend |
|---|---|---|
| 1. Audit and report | Models (all nine phase 1 to 3 tables, so no later schema churn), seed template migration, permissions, templates read, audits, answers, photos (EXIF time, sequence, re-encode), sheet, submit, review, cancel, report, list | Overview (without schedule columns), live runner, audit sheet print view, paper entry screen, report |
| 2. Fix and verify | Fix endpoints, fix events, notifications, reminder task | Fixes page and drawer, add fix from runner, after photo |
| 3. Plan and trend | Schedules, tick task, entry reminders, overview due columns, trends | Schedules admin, 5S tab on resources |
| 4. Smarter checks | Template editor endpoints, reference photos, auto hints, raise-ticket | Template editor, reference photo compare, hint chips |

Rollout: feature flag `FIVE_S_AUDIT_ENABLED` (settings, default false) hides routes and the nav entry
until phase 1 is accepted. Rollback: disable the flag; migrations are additive. Down-migrations drop the
tables (photos in storage under `five_s/` are left and can be removed with a management command
`purge_five_s_photos --orphaned`).

Retention: audits and photos are kept indefinitely by default; `FIVE_S_PHOTO_RETENTION_DAYS` (unset) lets
an operator delete photo files of cancelled audits and of reviewed audits older than N days, keeping the
scores. Decision open (Q2).

## Observability

- Structured log events: `five_s.audit.started|submitted|reviewed|returned|cancelled|expired`,
  `five_s.fix.raised|completed|verified|reopened`, `five_s.photo.uploaded|rejected` (with reason), with ids,
  never remarks.
- Task logs report counts per run (`created`, `expired`, `reminded`).
- GlitchTip captures exceptions as everywhere else.

## Test plan (criterion → test)

| Criterion | Tests |
|---|---|
| AC1, I1 | start by picker and by QR uid; second open audit → 409; owner can start own target (D2), member cannot start other target |
| AC2, AC7 | answers snapshot check text and weight; editing a new draft leaves old audit answers unchanged; published version immutable |
| AC3, D4 | submit fails `photo_required` with ids; `always` rule; overview photo rule; 16 MB upload → 413; PDF renamed `.jpg` → 415; decompression bomb rejected; EXIF GPS removed after upload |
| AC4, scoring | pure tests of `scoring.py`: N/A exclusion, null pillar, rounding, critical cap, band edges 59/60/79/80 |
| AC5, I4, I5 | approve, return once, second return 409, reviewer equals auditor 422 |
| AC6, I8–I10 | complete without after photo 422; red tag without decision 422; completer cannot verify own fix; reopen requires comment; overdue derived |
| AC8 | tick creates one audit per due date under parallel runs; rotation advances; expired scheduled audit cancelled and `missed_count` incremented; reminders deduped per day |
| AC9 | overview and trends query budgets; cancelled audits excluded |
| AC10 | replay of start, photo and fix with same key; same key other body → 422 `idempotency_key_reuse` |
| AC11 | report projection includes before/after pairs, previous audit comparison and "walked by / entered by" |
| AC12 | sheet projection: checks in pillar order, hints refreshed, previous open fixes; mark-printed sets `sheet_printed_at` once |
| AC13, I12 | EXIF `DateTimeOriginal` with and without offset; no EXIF → `client` then `upload`; GPS absent in stored file; HEIC accepted with `pillow-heif` and 415 without; 20 parallel uploads give sequences 1..20 ordered by `taken_at`; deleting P3 renumbers while `in_progress`, frozen after submit; `time_mismatch` recomputed when `conducted_on` changes; submit without `conducted_on` → 422; coordinator enters for auditor, report shows both; trends ordered by `conducted_on` |
| Authorization | each endpoint × role matrix; photo URL not returned to users who cannot read the audit |
| Contracts | OpenAPI regenerated, Spectral lint passes, contract gate shows only additions |

## Alternatives considered

1. **Extend `AuditSession` with a `kind = five_s`.** Rejected: session items are resources with
   pass/fail/missing; 5S items are checks with scores, photos and fixes. Sharing the table would add
   nullable columns to both and couple two lifecycles. The patterns (roots, idempotency, locks) are copied
   instead.
2. **Generic inspection forms (any questions, any sections).** Rejected for now: pillars, the Sustain
   look-back and the radar report are what make 5S useful, and a generic engine is a larger product.
   Templates already allow other area types; a generic engine can come later by making `pillar` a
   template-defined section.
3. **Pass/fail per check instead of 0–5.** Simpler, but hides progress: a bench going from four problems to
   one still "fails". Kept as **D3**.
4. **Offline mobile app (PWA) for live entry in the room.** Rejected for now: personal phones cannot
   reach the internal network to download the checklist or sync. Auditors with a company computer use the
   live runner online; the others use paper and enter later.
5. **Scan the filled sheet and read the ticks automatically.** Rejected for now: handwriting and tick
   recognition on lab printouts is unreliable and still needs a human check; keyboard entry of 25 digits
   takes about a minute.
6. **Fixes as Support Desk tickets only.** Rejected: most fixes are a five-minute tidy with an after
   photo; tickets add triage overhead. Phase 4 keeps an optional link for fixes that need facilities or IT.

## Open questions and owner decisions

| Id | Question | Proposed default |
|---|---|---|
| D1 | Which targets? | Room, station and bench; building not a target |
| D2 | Who may audit? | Lab operators any target; target owners their own target (self-audit) |
| D3 | Scale? | 0–5 by problem count, weights 1–3 |
| D4 | When is a photo required? | Score ≤ 2, plus one overview photo per audit |
| D5 | Are scores visible lab-wide or on the leaderboard? | No: operators and the target owner only |
| Q1 | Should a `poor` audit post to the lab operations Teams channel? | Yes, card without remarks or photos |
| Q2 | Photo retention? | Keep indefinitely; optional retention setting |
| Q3 | Is "E/E test lab 5S" the right seed, and are other templates needed at launch (office, storage room)? | Seed only the E/E lab template |
| Q4 | Add `pillow-heif` so iPhone HEIC photos upload as they are? | Yes; until then, 415 with the "Most Compatible" hint |
| Q5 | Which camera may auditors use in the lab, and how do photos reach the company computer (USB, approved share, company camera)? | Owner to confirm the lab's photo rule; the sheet prints it |

## Appendix A: default checklist (E/E test lab)

Weights: 1 normal, 2 important, 3 safety. Critical checks are marked **C**. `photo_rule` is `on_low`
unless noted.

| Pillar | # | Check | Weight | Auto source |
|---|---|---|---|---|
| Sort | 1 | Only equipment needed for current work is on benches; idle devices returned or tagged | 2 | |
| Sort | 2 | No unused cables, adapters, broken parts or packaging on benches or floor | 1 | |
| Sort | 3 | Prototype ECUs and harnesses are labelled with owner and project | 2 | |
| Sort | 4 | Personal items are in lockers, not on benches | 1 | |
| Sort | 5 | Red-tag area has nothing past its decision date | 1 | `previous_fixes` |
| Set in order | 1 | Every device is in its recorded place | 2 | `placement` |
| Set in order | 2 | Shelves, drawers and tool boards are labelled; shadow boards complete | 1 | |
| Set in order | 3 | Cables routed and tied; no trip hazards; no chained power strips (**C**) | 3 | |
| Set in order | 4 | Bench and room QR labels present and readable | 1 | |
| Set in order | 5 | Common tools within reach; any item found in 30 seconds | 1 | |
| Shine | 1 | Bench tops, ESD mats and floor free of dust, solder residue and debris | 2 | |
| Shine | 2 | Equipment vents, fans and screens clean | 1 | |
| Shine | 3 | Bins emptied; e-waste and batteries in the right containers (**C**) | 3 | |
| Shine | 4 | Cleaning schedule posted and signed for this period | 1 | |
| Shine | 5 | ESD mats and wrist straps tested and in date | 2 | |
| Standardize | 1 | Bench layout matches its reference photo | 1 | (phase 4 reference photo) |
| Standardize | 2 | Labels, colour codes and floor markings consistent across the room | 1 | |
| Standardize | 3 | Setup documents and SOPs are one scan away | 1 | |
| Standardize | 4 | Emergency stop, extinguisher, exits and safety signs visible and unobstructed (**C**, `always`) | 3 | |
| Standardize | 5 | Calibration stickers in date on measuring equipment | 2 | `calibration` |
| Sustain | 1 | Fixes from the last audit are closed and still held | 2 | `previous_fixes` |
| Sustain | 2 | Audit done on schedule | 1 | `schedule` |
| Sustain | 3 | Target owner and team know their 5S roles | 1 | |
| Sustain | 4 | Daily five-minute tidy happens and is signed | 1 | |
| Sustain | 5 | Score steady or rising over the last three audits | 1 | `trend` |

The checklist is a starting point drafted for this proposal from public lab 5S forms (Mettler Toledo
"Lean lab 5S audit", Penn State Materials Research Institute "5S Audit") adapted to E/E test benches. The
0–5 problem-count scale follows the Mettler Toledo form.
