# 5S audit: feature architecture

Design and acceptance criteria: [`docs/proposals/five-s-audit.md`](../../../../../docs/proposals/five-s-audit.md)
(lab-mango PR 165). Models: [Labs model architecture, "5S workplace audits"](../../../models/docs/labs-model-architecture.md).

## Layers

| Layer | Modules |
|---|---|
| Commands | `application/audits.py` (start, edit, answer, mark printed, begin), `application/lifecycle.py` (submit, review, cancel), `application/photos.py` (add, assign, delete, renumber) |
| Pure rules | `application/policies.py` (who may do what), `application/scoring.py` (D3), `application/photo_files.py` (decode, EXIF time, re-encode) |
| Reads | `queries/audits.py` (visibility, list, detail, sheet, report, photo), `queries/overview.py`, `queries/templates.py`, `queries/targets.py`, `queries/scores.py` |
| HTTP | `api/views.py`, `api/serializers.py`, `api/urls.py` under `/api/labs/five-s/...` |
| Public | `public.py`: `latest_score_for_target` and `FiveSTargetScore` |

Lock order: `FiveSSchedule` -> `FiveSAudit` -> `FiveSAnswer` -> `FiveSPhoto` / `FiveSFix`. Every write locks the audit row
first, so submit and a parallel photo upload never interleave. The audit lock is `FOR NO KEY UPDATE`: a new
audit of the same target refers to this one, and must not wait for it while a send-back waits for the open-audit index.

## Access

`FIVE_S_AUDIT_ACCESS` (`core/labs/features/base/access.py`) lets every Labs role reach the endpoints because target owners
self-audit (D2). Each audit then admits: holders of `five_s_audit.conduct` (Lab Coordinator and up), its auditor, and the
owner of its room, station or bench. Others get `404`. `five_s_audit.manage` (Lab Administrator) cancels any audit.

## Cross-feature edges

- Reads `labs.Room`, `labs.Station`, `labs.Bench` through the ORM (`queries/targets.py`) for the target picker, QR lookup and
  overview: a same-app read edge, documented here because the locations and benches features export no target lookup yet.
- `core.users.public` for permissions and Entra token authentication.
- `core.websocket` (`models.Notification`, `public.queue_teams_message`, `publish_service.publish_user_notification`) for
  in-app notifications and Teams cards, written in the command's transaction and pushed after commit, as procurement does.

## Deviations from the spec (phase 1)

- **No `Idempotency-Key` header.** The shared HTTP idempotency mechanism is "missing" in `docs/api/mechanisms.md`, and the
  mechanism gate forbids local copies. Retries stay safe by natural state instead: a repeated start answers
  `409 five_s_audit_open` with the open audit's id; the same photo file is attached once per audit (unique on the uploaded
  bytes' SHA-256); answers, mark-printed, submit and review are target states.
- **Integer ids in URLs** (response standard REL-2) instead of audit uids; `uid` is still returned.
- **Dates end in `_date`** (NAM-3): `conducted_date`, `due_date`, `start_date`, `next_due_date`.
- **`PROTECT` instead of `CASCADE`** from answers and photos to their audit (model conventions section 5).
- **The seeded checklist is a starting point**, "Embedded lab 5S" (20 checks), for rooms, stations and benches and
  for on-site and remote work alike. Managers add, change and remove checks in the app. Being on schedule and
  the score trend are shown by the app and are no longer scored.
- **Any problem on a critical (safety) check caps the band** at `needs_work`; the spec capped it from three problems on.
- **Photos are needed only for a problem on a safety check** in the seeded checklist; the overview photo is optional. The
  spec asked for one overview photo and one for every score of 2 or less. A manager can change both per checklist.
- **Owners see their own targets** in the list and the overview (the spec gave the overview to operators only), so a
  self-auditing owner has a screen to work from.
- Auto hints (`hint`, `hint_score`) are empty until phase 4.

## Fixes (phase 2)

- `application/fixes.py`: raise, edit, complete, verify, reopen and cancel. Lock order: the audit row, then the fix.
  Every transition appends a `FiveSFixEvent`.
- A fix owner may not otherwise read the audit, so `lock_fix` locks the audit without its read check and then allows
  anyone who reads the audit or owns the fix. The same rule lets the owner read the fix, its check's photos and its after
  photos (`queries/fixes.py`, `queries.get_photo`).
- After photos are uploaded on the audit's photo route with `kind=after` and `fix_id`. They have no P-number and no
  answer, are added while the fix is open (whatever the audit's status), and pair with the check's photos in the report.
- `application/notifications.py`: who is told what (spec table "Notifications"). Rows and cards carry the target name,
  score, band, fix title and dates, never remarks, comments or photo links. The actor is never told of their own action.
- `application/reminders.py` and `tasks.py`: `labs.five_s_audit.remind_fixes`, daily at 08:00. One in-app reminder per
  fix owner per day (the link carries the date, so a second run finds it), and on Mondays a Teams digest per owner of a
  place with overdue fixes (keyed by ISO week).

Deviations: the Teams card to the lab operations channel for a `poor` audit is left out (no 5S channel is configured);
the target owner gets the in-app row. Fix raising has no `Idempotency-Key` (see above); a double tap raises two fixes,
which the auditor can cancel.

## Schedules and trends (phase 3)

- `application/schedules.py`: create, change and switch off schedules (5S managers only), the hourly tick and the daily
  entry reminder. Lock order: schedule, then audit.
- The tick expires scheduled audits more than `FIVE_S_SCHEDULED_EXPIRY_DAYS` past due first (I7: cancelled with reason
  `expired`, the schedule's `missed_count` goes up), then creates the audit for each schedule whose window opened
  (`next_due_date - lead_days <= today`). The auditor is the next active user in the rotation, or the target's owner.
  Unique `(schedule, due_date)` and the one-open-audit uniques make a repeated or parallel tick create nothing more;
  `select_for_update(skip_locked=True)` keeps two workers apart. Missed periods are skipped, never piled up.
- A scheduled audit starts as paper; its auditor starts it with `actions/start` and may pick direct entry.
- Migration `0004` lets an expired scheduled audit be cancelled without a start time.
- The overview lists targets with an active schedule before their first audit, with `next_due_date`,
  `open_audit_due_date` and `is_audit_overdue`; overdue audits sort first.
- `queries/schedules.py`: `target_trend` returns up to 24 scored audits of one target, oldest first, for operators and
  the target's owner.
- The `schedule` auto hint (on time or late at submit) comes with the other hints in phase 4.

## Checklist editor, hints, reference photos and tickets (phase 4)

- `application/templates.py`: 5S managers create checklists (each starts with an empty draft v1), rename them, change
  their target types or switch them off. A draft is copied from the published version, one draft at a time; its checks
  are replaced whole and numbered within each pillar. Publishing retires the previous version under the template row
  lock. Published and retired versions never change (`five_s_template_version_locked`), because answers point at their
  checks. The published version can't be retired while an active schedule uses the checklist (`template_in_use`).
- The template list shows active checklists with a published version; managers pass `include_inactive` for the rest.
- `application/hints.py`: `calibration`, `previous_fixes` and `trend` hints are filled when an audit starts (for a
  scheduled audit, when the tick creates it); `schedule` is filled at submit. A hint is text plus an optional
  suggested score and never sets the score. A hint that fails only logs.
- `application/references.py`: the target's owner or a 5S manager sets a reference photo through the photo pipeline.
  Replacing one keeps the old row with `replaced_at`, so past audits still show what was compared. Operators, the
  owner and the target's current auditor read it (`GET .../reference-photo`, also on the audit detail).
- `fixes.raise_ticket`: a 5S manager opens one Support Desk ticket per fix, linked to the room, station or bench, with
  the fix title, check and due date (never remarks or photos). The idempotency key is the fix uid.

Cross-feature edges added: `core.labs.features.equipment.public.count_calibration_overdue_at` for the calibration hint,
and `core.service_desk.features.tickets.public.create_ticket` for tickets.

Deviations from the spec:

- `placement` hints aren't computed yet: the equipment placement data has no "expected position" to compare with.
- Opening a ticket writes an `updated` fix event with the ticket key; there is no separate event kind.
- A `GET` for the reference photo was added so the target pages can show it outside an audit.

## Edge cases

- **Sending back while a newer audit is open.** The target may have one open audit (I1), so the review answers
  `409 five_s_audit_open` with the open audit's id; cancel or finish that one first.
- **Printing a scheduled audit's sheet starts it** (paper, `started_at` now), so it gets entry reminders and never
  expires (I7). Every print refreshes the start hints; `sheet_printed_at` keeps the first print. The `can_start`
  capability tells the client an audit is scheduled and the caller may start or print it.
- **Cancelling an audit cancels its open fixes** (event `cancelled`), and its done fixes cannot be verified or reopened
  (I2). No more reminders go out for them.
- **Duplicate files.** Audit photos are unique per audit, after photos per fix, so one picture can
  show several fixes done, and a picture already on the audit can still be an after photo.
- **Uploads check access before decoding.** The audit (and fix) is locked and checked in a short transaction, then the
  file is decoded and stored with no lock held, then the same check runs again in the transaction that inserts the row.
- **Every check N/A** cannot be submitted (`answers_missing`): there is no score to give.
- **Who hears about a submitted audit.** The target's owner. When there is no active owner, or the owner audited the
  place themselves, the lab operators are asked to review instead.
- **Months.** A schedule that starts on the 29th to 31st returns to that day after a shorter month. When a manager moves the
  next due date, the rhythm starts again from that date (`start_date` moves with it).
- **Deleted places.** The tick passes over the schedule of a deleted room, station or bench; it goes on if the place is
  restored.
- **A fix raised twice.** The same fix from the same person within a minute returns the first one (AC10).
- **Late schedules.** The tick uses the latest period that has come due; a period already past
  `FIVE_S_SCHEDULED_EXPIRY_DAYS` is skipped without an audit, a notification or a miss.
- **A checklist in use.** Switching a checklist off, or removing a target type, answers `409 template_in_use` while an
  active schedule needs it. Schedules and checklist changes meet on the template row lock.
- **Reference photo on past audits.** A submitted audit shows the photo that was current when it was submitted.
- **Overview for former auditors.** People without `five_s_audit.conduct` who audited a place they don't own see only
  their own audits and fixes in its row (D5).
