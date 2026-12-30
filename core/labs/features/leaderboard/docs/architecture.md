# Leaderboard Feature Architecture

> Status: Verified against code on 2026-12-23 · Owner: Labs Engineering (Leaderboard)

## 1. Purpose and scope

The leaderboard feature provides gamified user engagement scoring, laboratory and bench utilization rankings, weekly heatmaps, user/bench profiles, and operational dashboard summaries.

- **In Scope:**
  - Persona leaderboard: member scorecard (Booking Attendance, Booking Utilization, Release Rate, Session Hours) ranked by score, with Access Location (office / home / unknown by client network) and other context figures.
  - Bench leaderboard: bench scorecard (Availability, Utilization, Booking Occupancy, Unused Booking Rate, Session Hours) ranked by score.
  - Profile summaries: detailed activity and booking statistics for individual benches and users.
  - Weekly utilization heatmaps (7 days x 24 hours).
  - High-level asset status dashboard summaries.
  - Export capabilities for persona and lab rankings.
- **Out of Scope:**
  - Ingestion of raw session logs (owned by session telemetry).
  - Bench reservation scheduling or resource lifecycle status changes.

---

## 2. Responsibilities and ownership

| Concept / Rule | Owned Here? | Notes |
|---|---|---|
| Member and bench scorecards | Yes | Headline KPIs against targets, 0-100 score (`queries/scorecard.py`) |
| Weekly usage heatmaps | Yes | 7x24 session hour distribution |
| Dashboard summary projection | Yes | Aggregate equipment lifecycle status counts |
| `Bench` | No (Dependency) | Owned by `core.labs.features.benches` |
| `BenchBooking` | No (Dependency) | Owned by `core.labs.features.bench_bookings` |
| `LabSessionLog` | No (Dependency) | Owned by `core.labs.models.session` |
| `ResourceDowntime` | No (Dependency) | Owned by `core.labs.features.downtime`; read-only, for bench Availability |
| `User` | No (Dependency) | Owned by `core.users.models` |

---

## 3. Public interface and contracts

The feature boundary is exposed through `public.py`:

- **Query Selectors:**
  - `compute_leaderboard_persona(window_start: datetime, window_end: datetime) -> list[dict]`
  - `compute_leaderboard_lab(window_start: datetime, window_end: datetime) -> list[dict]`
  - `get_lab_profile(pk: int, window_start: datetime, window_end: datetime) -> dict`
  - `get_lab_weekly_usage(pk: int, window_start: datetime, window_end: datetime) -> list[dict]`
  - `get_user_profile(pk: int, window_start: datetime, window_end: datetime) -> dict`
  - `get_user_weekly_usage(pk: int, window_start: datetime, window_end: datetime) -> list[dict]`
  - `get_dashboard_labs() -> list[dict]`
  - `get_dashboard_summary() -> dict`
- **Domain Exceptions:**
  - `LeaderboardError`
  - `LeaderboardValidationError`
  - `ResourceNotFoundError`
- **HTTP Endpoints (mounted under `/api/labs/`):**
  - `GET /leaderboard/persona`: users ranked by scorecard score, with KPIs and context metrics
  - `GET /leaderboard/lab`: benches ranked by scorecard score, with KPIs and context metrics
  - `GET /leaderboard/export`: export ranking data
  - `GET /benches/<id>/profile`: bench profile statistics (404 if bench missing)
  - `GET /benches/<id>/weekly-usage`: bench weekly heatmap
  - `GET /leaderboard/users/<id>/profile`: user profile statistics (404 if user missing)
  - `GET /leaderboard/users/<id>/weekly-usage`: user weekly heatmap
  - `GET /lab-dashboard`: polymorphic unpaginated/paginated dashboard bench list

---

## 4. Dependencies and layer separation

```mermaid
flowchart LR
  api[api/views.py] --> public[public.py facade]
  public --> queries[queries/ & helpers.py]
  queries --> dep_analytics[analytics public.py (official_hours_in_window)]
  queries --> dep_models[core.labs.models (Bench, BenchBooking, LabSessionLog, ResourceDowntime, User)]
```

- API views never import Django models directly (`test_public_boundary.py` enforced).
- All calculations are pure, side-effect free database reads.
- Bench Availability reads the downtime feature's `ResourceDowntime` directly, for all benches in one query (same-app read; it never writes).
- Bench Utilization takes the official working hours from the analytics feature's `public.py`, so it counts the same hours as the Bench utilization report. Analytics does not import this feature.
- Missing entities cleanly raise `ResourceNotFoundError` which maps to HTTP 404 Problem Details.

---

## 5. Scoring algorithms and metrics

Every KPI, its formula, inclusion rules, targets, the score and the assessment are documented in **[kpis.md](kpis.md)**, the single reference for this feature's metrics.

Access to the KPI assessment: `GET /leaderboard/users/<id>/assessment` for lab coordinators and
administrators (anyone) or a lab member (only their own, `IsOwnAssessmentOrLabStaff`);
`GET /benches/<id>/assessment` for holders of `assessment.read_any` (lab operators) and API keys. The rankings
stay readable by every lab member.

---

## 6. Security and authorization

- All endpoints enforce `HasAPIKey | IsAuthenticated` via `FeatureAPIView`.
- The date window query inputs (`date_gte`, included; `date_lt`, excluded; `YYYY-MM-DD`, server time zone) are validated: strict dates, `date_lt` later than `date_gte`, and a window of at most 1830 days, as in the Bench utilization report. `all_time=true` replaces both bounds: from the day of the first recorded session until now, within the same limit. Selectors receive the half-open window `[window_start, window_end)`.

---

## 7. Observability and OpenAPI integration

- Documented in `openapi/labs-leaderboard.yml` via `drf-spectacular`.
- Polymorphic response contract on `/api/labs/lab-dashboard` supporting both single envelope (`{"data": [...]}`) and paginated envelope (`{"data": [...], "meta": {...}}`).

---

## 8. Tests and boundary enforcement

- `core/labs/features/leaderboard/tests/test_public_boundary.py`: Enforces zero model imports in API views and public facade exports.
- `tests/integration/test_leaderboard_api.py`: 10 integration tests verifying auth, date range filtering, empty display name resilience, and 404 handling.
- `tests/unit/test_leaderboard_helpers.py`: unit tests covering extended-hours rate math, weekday counters and the date window.
