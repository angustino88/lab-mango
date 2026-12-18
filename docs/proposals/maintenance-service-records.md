# Design: Maintenance phase A, service records and calibration status

- Tier: T2 (migration and constraint, new public API, changed equipment status rule)
- Status: Implemented on branch `claude/determined-ride-nnun4s`; needs human approval before merge.
- Roadmap: [P1.1 maintenance and calibration](professional-lab-management-roadmap.md#p11-maintenance-and-calibration-management), phase A.
- Owner decisions (2026-12-17): phase A only; overdue or needed calibration **warns**, it does not add a new block (D1).
- Scope: `core/labs/features/maintenance/` (new), `core/labs/models/resource/base/service_record.py`,
  `core/labs/models/resource/equipment/equipment.py`, `core/labs/features/equipment/{queries,api}`,
  frontend `beauty`.

## Problem

Most equipment in this lab is calibrated rarely or only when needed. The system already stores service
records (`ResourceServiceRecord`: calibration, inspection, maintenance, safety test) but:

1. They can be written only in Django admin and the workbook import; there is no API or screen.
2. A unit marked `calibration_required` shows `calibration_overdue` when it has **no** calibration record,
   or when its latest calibration has **no next due date** (`equipment/queries/equipment.py:41`,
   `Equipment.calibration_overdue`). A unit calibrated "when needed" therefore looks overdue forever, drops
   out of the bench "ready" list and cannot be lent (`equipment/application/loans.py:247`).
3. Nobody can see what is coming due.

## Decision

### Calibration status (equipment)

A new read-only field `calibration_status` on every equipment payload, computed from
`calibration_required` and the latest calibration record (newest `performed_at`, then `id`):

| Value | When | Effect |
|---|---|---|
| `not_required` | `calibration_required` is off | none |
| `needed` | required and no calibration record | warning only |
| `overdue` | required and the latest calibration's `next_due_at` is in the past (whatever its result) | as today (see below) |
| `needed` | required, not overdue, and the latest calibration has result `fail` | warning only |
| `due_soon` | required, `next_due_at` within 30 days | warning only |
| `ok` | required, calibrated, and no next due date ("when needed") or due later | none |

The first matching row wins.

`is_calibration_overdue` and display status `calibration_overdue` now mean exactly `overdue`: a due date
that has passed. That keeps today's effects for real overdue units: excluded from the bench "ready" list and
refused for lending. **Behavior change:** a required unit with no record, or whose latest calibration has
no next due date, is no longer `calibration_overdue`. Its display status becomes what its other facts say
(usually `available`), it can be placed and lent, and `calibration_status` warns `needed` or says `ok`.
This is the owner's "warn only" choice for these units.

Calibration "modes" need no new field: a unit that does not need calibration has the flag off; an interval
unit's records carry a `next_due_at`; a "when needed" unit's records leave it empty.

### Service records API (new feature `maintenance`)

All under `LAB_OPERATIONS_ACCESS` (lab operators read and write), like downtime. No access-control change.

| Method and path | Purpose |
|---|---|
| `GET /api/labs/service-records` | History, newest first. Filters: `resource_type` + `resource_id`, `kind`, `result`. Paginated. |
| `POST /api/labs/service-records` | Record a service event (JSON or multipart with an optional `certificate` file). 201. |
| `GET /api/labs/service-records/{id}` | One record. |
| `GET /api/labs/service-records/{id}/certificate` | Download the certificate (attachment). 404 when there is none. |
| `GET /api/labs/service-records/due` | Latest record per resource and kind whose `next_due_at` is before now + `within_days` (default 30, 1–365), for resources in service. Each row has `due_state` `overdue` or `due_soon`. Filters: `kind`, `resource_type`, `due_state`. Oldest due first. |

`resource_type` is `room`, `station`, `bench` or `equipment`. Records always link to the root resource model.
`performed_by` is the user who records the event; outside work is named in `vendor`.

Certificates: PDF, PNG or JPEG, at most 10 MB, the content must match the extension (magic bytes). They are
served only through the authenticated download endpoint; the payload says `has_certificate` and gives
`certificate_download_url`, never the storage URL.

Validation (`invalid_input` 400): `performed_at` not more than 5 minutes in the future; `next_due_at` after
`performed_at` (also the existing `service_record_due_after_service` check constraint); notes at most 2000
characters; the resource exists, and equipment is not deleted.

### Race guard and idempotency

New unique constraint `service_record_unique_event` on (resource content type, resource id, kind,
`performed_at`): the same service on the same resource at the same moment is one event. A repeated or
concurrent request gets 409 `service_record_exists` with a details entry, field `service_records.<id>`, naming the
existing record; the second write
changes nothing. When the insert fails, the stored certificate file is deleted again.

**Migration risk:** the migration fails if duplicate rows already exist. Check before deploying:

```sql
SELECT resource_content_type_id, resource_object_id, kind, performed_at, count(*)
FROM labs_resourceservicerecord
GROUP BY 1, 2, 3, 4 HAVING count(*) > 1;
```

### Due list query budget

`due` selects the latest record per (resource, kind) with `DISTINCT ON` in a subquery, keeps resources in
service (one subquery per resource type), and prefetches resources per type. Constant query count per page.

## Not in phase A

Reminders and the daily job (phase B), "calibration needed" from repairs, moves or tickets (phase B), work
orders and any new booking block (phase C), editing or deleting a record (admin only for now), source of
the 30-day window as a setting.

## Alternatives considered

- *A `calibration_mode` field on equipment.* Rejected for phase A: the presence of `next_due_at` on records
  already expresses interval versus "when needed", and a field would need a data migration and a form.
- *Idempotency-Key header (RW-6).* Not implemented anywhere yet; the natural key of a service event is enough.
- *Remove the loan block for overdue units.* Not done: it is deployed behavior (rule 1) and the owner asked
  for no new block, not for removing this one. Open question for the owner.

## Tests

Backend: `core/labs/features/maintenance/tests/` (API, commands, due list, query budget, certificate checks,
duplicate and concurrent create) and `core/labs/features/equipment/tests/` (calibration status table,
display status, loan rule). Frontend: service history section, record form, maintenance page.
