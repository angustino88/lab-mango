# Feature specification: Maintenance (`core/labs/features/maintenance`)

Design and owner decisions: [maintenance service records](../../../../../docs/proposals/maintenance-service-records.md)
(roadmap P1.1, phase A).

## Purpose

Records calibrations, inspections, maintenance and safety tests of rooms, stations, benches and equipment, keeps
their certificates, and lists what is overdue or due soon. Equipment `calibration_status` (owned by the equipment
feature) is computed from these records.

## Model

`ResourceServiceRecord` (`core/labs/models/resource/base/service_record.py`), generic link to the root resource model:
`kind`, `performed_at`, `next_due_at` (empty = no fixed interval), `result` (`pass`, `fail`, `adjusted`, `unknown`),
`vendor`, `certificate_no`, `certificate` (file), `notes`, `performed_by`.

Constraints: `service_record_due_after_service` (check), `service_record_unique_event` (unique resource, kind,
`performed_at`: the race guard for creates).

## API (lab operators, `LAB_OPERATIONS_ACCESS`)

| Method and path | View | Notes |
|---|---|---|
| `GET /api/labs/service-records` | `ServiceRecordListCreateAPIView` | Newest first. `resource_type` (+ `resource_id`), `kind`, `result`; paginated |
| `POST /api/labs/service-records` | same | JSON. 201; 409 `service_record_exists` (details field `service_records.<id>`) |
| `GET /api/labs/service-records/due` | `ServiceRecordDueListAPIView` | Latest record per resource and kind due before now + `within_days` (default 30, 1-365), resources in service only; `due_state`, `kind`, `resource_type`, `q` (resource SKU or name contains); oldest due first |
| `GET /api/labs/service-records/{id}` | `ServiceRecordDetailAPIView` | |
| `GET /api/labs/service-records/{id}/certificate` | `ServiceRecordCertificateAPIView` | Attachment download; 404 without a certificate |
| `POST /api/labs/service-records/{id}/actions/attach-certificate` | `ServiceRecordAttachCertificateAPIView` | Multipart `file`: PDF, PNG or JPEG, at most 10 MB, magic bytes checked; 409 `service_record_certificate_exists` |

Payload: `resource` `{id, name, type}`, `kind`, `result`, `due_state` (`overdue`, `due_soon` or null),
`has_certificate`, `certificate_download_url` (the authenticated endpoint above, never the storage URL).

Equipment calibration lists use `GET /api/labs/equipment` (equipment feature): `calibration_status` (multiple),
`q`, `category`, and `ordering` by `next_calibration_due_at` or `last_calibrated_at` (empty dates last).

## Commands

| Command | Race guard | Twice |
|---|---|---|
| `record_service` | unique constraint `service_record_unique_event` | 409, nothing written |
| `attach_certificate` | row lock on the record; file stored first under a random name, deleted when refused | 409, file removed |

## Not yet

Reminders and "calibration needed" triggers (phase B), work orders (phase C), editing or deleting a record (admin only).
