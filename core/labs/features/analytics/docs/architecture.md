# Analytics Feature Architecture

> Status: Verified against code on 2026-10-18 · Owner: Labs Engineering (Analytics)

## 1. Purpose and scope

The analytics feature provides operational business intelligence, usage metrics, and capacity tracking across laboratory benches, computing equipment, projects, and users.

- **In Scope:**
  - Aggregated KPIs and time-bounded volume observations (`BookingVolumeObservation`, `ActiveLaboratoryObservation`, `ActiveUserObservation`, `VisitorVolumeObservation`).
  - Utilization projections and efficiency metrics across benches, projects, users, and 2-hour daily timeslot intervals.
  - Computing asset storage capacity measurements and quota alert notifications (`StorageQuotaMeasurement`).
  - Laboratory access visit event tracking (`LaboratoryVisitEvent`).
  - Periodic Celery aggregation and snapshot tasks.
- **Out of Scope:**
  - Authoritative lifecycle state mutations for benches, bookings, or equipment.
  - Interactive booking scheduling or approval decisions.
  - Telemetry agent communication protocols (handled by collector/monitoring integrations).

---

## 2. Responsibilities and ownership

| Concept / Rule | Owned Here? | Notes |
|---|---|---|
| `BookingVolumeObservation` | Yes | Daily/weekly booking volume summaries |
| `ActiveLaboratoryObservation` | Yes | Active bench counts over calendar periods |
| `ActiveUserObservation` | Yes | Active user metrics |
| `VisitorVolumeObservation` | Yes | Physical/remote visitor observations |
| `StorageQuotaMeasurement` | Yes | Storage capacity logs and utilization percent |
| `LaboratoryVisitEvent` | Yes | Access visit events |
| `BenchBooking` | No (Dependency) | Owned by `core.labs.features.bench_bookings` |
| `Bench`, `BenchGroup` | No (Dependency) | Owned by `core.labs.features.benches` |
| `Equipment`, `ComputingProfile` | No (Dependency) | Owned by `core.labs.features.equipment` |
| `LabSessionLog` | No (Dependency) | Owned by `core.labs.models.session` |

---

## 3. Public interface and contracts

The feature exposes its boundary strictly through `public.py`:

- **Commands:**
  - `record_storage_quota_measurement(input_data: RecordStorageQuotaInput, *, actor: Any = None) -> StorageQuotaMeasurement`
  - `record_facility_visit(input_data: RecordFacilityVisitInput, *, actor: Any = None) -> LaboratoryVisitEvent`
- **Scheduled Tasks:**
  - `snapshot_daily_booking_volume(day: str | None = None)` (default: yesterday; ISO date for backfill)
  - `snapshot_daily_active_benches()`
  - `snapshot_daily_active_users()`
  - `snapshot_daily_facility_visitors(day: str | None = None)` (default: yesterday; ISO date for backfill)
  - `send_storage_quota_alerts()`
- **Query Selectors:**
  - `get_booking_volume_metrics(*, unit=None, date_gte=None, date_lt=None)`
  - `get_active_bench_metrics(*, unit=None, date_gte=None, date_lt=None)`
  - `get_active_user_metrics(*, unit=None, date_gte=None, date_lt=None)`
  - `get_facility_visit_metrics(*, unit=None, date_gte=None, date_lt=None)`
  - `resolve_daily_window(date_gte, date_lt, *, today)` (bounded daily window; see `daily-chart-series.md`)
  - `get_bench_group_distribution()`
  - `get_equipment_status_distribution()`
  - `get_bench_efficiency_rankings(*, window_start, window_end, sort_order, top_n)`
  - `get_project_utilization(*, window_start, window_end, sort_order, top_n)`
  - `get_user_utilization(*, window_start, window_end, sort_order, top_n)`
  - `get_user_booking_compliance(*, window_start, window_end, sort_order, top_n)`
  - `get_timeframe_utilization(*, window_start, window_end)`
  - `list_storage_quota_measurements(*, log_date, top_n)`
  - `get_dashboard_summary(*, window_start, window_end)`
  - `get_booked_vs_used(*, window_start, window_end)`
  - `get_equipment_availability(*, window_start, window_end)`
- **HTTP Endpoints (mounted under `/api/labs/analytics/`):**
  - `GET /booking` (Polymorphic: trend count or historical list; `unit`, `date_gte`, `date_lt`)
  - `GET /lab-count` (Polymorphic: trend count or historical list; `unit`, `date_gte`, `date_lt`)
  - `GET /user-count` (Polymorphic: trend count or historical list; `unit`, `date_gte`, `date_lt`)
  - `GET /bench-group`
  - `GET /lab-equipment-status`
  - `GET /lab-efficiency`, `GET /project-usage`, `GET /user-lab-usage`, `GET /user-booking-efficiency`,
    `GET /lab-usage-by-timeframe` (required window `ends_at_gte` included, `starts_at_lt` excluded: sessions,
    bookings and usage records with `ends_at >= ends_at_gte` and `starts_at < starts_at_lt` count, time clipped
    to the window; a row with no time inside, such as one that ends exactly at `ends_at_gte`, is left out; unknown
    keys and invalid values return 400). `lab-usage-by-timeframe` takes the slot and the weekday from the lab's clock
    (`TIME_ZONE`), whatever offset the window is sent in; weekend time is not counted. The official working hours
    (Mon-Fri 09:00-17:00) behind `lab-efficiency` and `booked-vs-used` are read from the same clock; these two reports
    accept a window of at most 1830 days (about five years). `lab-efficiency` is bench utilization: one row per
    bench, the share of those hours it was occupied (from login to logout on any of its computers, overlaps once). Time
    outside official hours does not count, and a bench with none inside them has no row; a computer that stood on no
    bench has its own row, named "No bench". The leaderboard's `utilization_rate` counts the same official
    hours, but only of sessions that started in the window, and divides them by the bench's available hours (less
    downtime), so the two percentages can still differ a little.
  - `GET, POST /storage-quota` (GET takes `log_date`: the measurements of that day on the lab's clock)
  - `GET, POST /lab-visits` (GET takes `unit`, `date_gte`, `date_lt`; the summary counts distinct visitors)
  - `GET /booked-vs-used` (reserved bench hours vs recorded session hours; per-bench booked hours, laboratory-wide used hours; same required `ends_at_gte` / `starts_at_lt` window, time clipped to it)
  - `GET /equipment-availability` (uptime percent, unavailable hours, outage count per equipment from status history; same required `ends_at_gte` / `starts_at_lt` window)
  - `GET /no-shows` (required `starts_at_gte` included / `starts_at_lt` excluded: bookings with `starts_at_gte <= starts_at < starts_at_lt`)
  - `GET /finance/summary`, `GET /finance/monthly-trends`, `GET /finance/expense-type-breakdown` (required `month_gte` included / `month_lt` excluded, YYYY-MM, 1 to 24 months; for January to March send `month_gte=2026-01&month_lt=2026-04`)

---

## 4. Dependencies and layer separation

```mermaid
flowchart LR
  api[api/views.py] --> public[public.py facade]
  public --> app[application/commands.py & tasks.py]
  public --> queries[queries/observations.py, utilization.py, storage.py]
  app --> models[core.labs.models.analytics]
  queries --> models
  queries --> dep_models[core.labs.models (benches, bookings, equipment)]
```

- API views never import Django models directly (`test_public_boundary.py` enforced).
- All writes execute within atomic transactions.
- Queries are strictly read-only and side-effect free.

---

## 5. Main workflows

### Storage Quota Ingestion & Alerting
```mermaid
sequenceDiagram
  participant Collector as Agent / Collector
  participant API as Analytics API
  participant App as Application Layer
  participant DB as PostgreSQL
  Collector->>API: POST /api/labs/analytics/storage-quota
  API->>App: record_storage_quota_measurement(input)
  App->>DB: INSERT StorageQuotaMeasurement (atomic)
  DB-->>App: measurement instance
  App-->>API: result DTO
  API-->>Collector: 200 OK (StorageQuotaCreated)
```

---

## 6. Invariants, concurrency, and failure handling

1. **Unique Observation Intervals:**
   Observations enforce database unique constraints on `(period_start, period_end, granularity, source)` to prevent duplicate snapshots.
2. **Quota Math:**
   `utilization_percent` is derived and validated in `clean()`; non-negative constraints enforced on storage fields.
3. **Atomic Writes:**
   All command implementations are decorated with `@transaction.atomic`.
4. **Idempotent Ingestion:**
   External collectors pass external references to avoid duplicate visit logs.

---

## 7. Security and authorization

- **Authentication:** Analytics endpoints use the labs `FeatureAPIView` default, `LAB_OPERATIONS_ACCESS` (`lab_operations.manage`: lab operators, and API keys), unless a view overrides it. The finance reports use `FINANCE_ACCESS` (`finance.manage`, the same people; owner decision 2026-11-11). Plain lab members get `403` (verified for the count endpoints in `tests/test_daily_series.py`).
- **Query Parameter Validation:** Date strings, sort order, and limit values are strictly validated via DRF serializers with explicit bounds.

---

## 8. Observability and operations

- **Celery Tasks:** The four `snapshot_daily_*` tasks are code-owned entries in `CELERY_BEAT_SCHEDULE` (`config/settings/base.py`, `analytics-snapshot-daily-*`), run at 00:15 `CELERY_TIMEZONE` and record the local day that just ended. Admins may disable them in Django admin. Days before the schedule existed: `manage.py backfill_analytics_daily_snapshots --since YYYY-MM-DD` (bookings and visitors only).
- **Email Notifications:** RFC 5545 `.ics` attachments generated cleanly with CRLF line endings and line folding at 75 octets.
- **OpenAPI Integration:** Fully documented in `openapi/labs-analytics.yml` through `drf-spectacular`.

---

## 9. Tests and boundary enforcement

- `core/labs/features/analytics/tests/test_public_boundary.py`: Enforces zero model imports in API views and full public export coverage.
- `tests/integration/test_analytics_api.py`: 37 behavioral integration tests covering all 12 original endpoints.
- `tests/integration/test_analytics_insights_api.py`: 23 integration tests covering the three insight endpoints (auth, strict query 400s, envelope, KPI values).
- `tests/unit/test_analytics_helpers.py`: 19 unit tests for calculation utilities and bucket aggregations.
- `tests/unit/test_analytics_tasks.py`: database tests for the daily snapshots and mock-based tests for alert dispatch.
- `core/labs/features/analytics/tests/test_daily_series.py`: daily chart series (window, zero-fill, live today, query budget), HTTP validation and access, backfill command.
