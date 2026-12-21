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
first, so submit and a parallel photo upload never interleave.

## Access

`FIVE_S_AUDIT_ACCESS` (`core/labs/features/base/access.py`) lets every Labs role reach the endpoints because target owners
self-audit (D2). Each audit then admits: holders of `five_s_audit.conduct` (Lab Coordinator and up), its auditor, and the
owner of its room, station or bench. Others get `404`. `five_s_audit.manage` (Lab Administrator) cancels any audit.
The routes answer `404` while `FIVE_S_AUDIT_ENABLED` is off (default).

## Cross-feature edges

- Reads `labs.Room`, `labs.Station`, `labs.Bench` through the ORM (`queries/targets.py`) for the target picker, QR lookup and
  overview: a same-app read edge, documented here because the locations and benches features export no target lookup yet.
- `core.users.public` for permissions and Entra token authentication.

## Deviations from the spec (phase 1)

- **No `Idempotency-Key` header.** The shared HTTP idempotency mechanism is "missing" in `docs/api/mechanisms.md`, and the
  mechanism gate forbids local copies. Retries stay safe by natural state instead: a repeated start answers
  `409 five_s_audit_open` with the open audit's id; the same photo file is attached once per audit (unique on the uploaded
  bytes' SHA-256); answers, mark-printed, submit and review are target states.
- **Integer ids in URLs** (response standard REL-2) instead of audit uids; `uid` is still returned.
- **Dates end in `_date`** (NAM-3): `conducted_date`, `due_date`, `start_date`, `next_due_date`.
- **`PROTECT` instead of `CASCADE`** from answers and photos to their audit (model conventions section 5).
- **Owners see their own targets** in the list and the overview (the spec gave the overview to operators only), so a
  self-auditing owner has a screen to work from.
- Auto hints (`hint`, `hint_score`) are empty until phase 4.
