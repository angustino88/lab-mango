# Leaderboard KPI catalogue

> Status: verified against code on 2026-12-23 · Owner: Labs Engineering (Leaderboard)
> Code: `queries/selectors.py` (KPI values), `queries/scorecard.py` (targets, status, score, access location),
> `queries/assessment.py` (rating and wording). Rationale: [proposed-kpi-catalogue.md](proposed-kpi-catalogue.md).

This is the single reference for every KPI the leaderboard computes. Each perspective has a few **headline
KPIs** that are scored and rank the board, plus **context** figures that are shown but never scored. The API
field names are those of `GET /leaderboard/persona` (members) and `GET /leaderboard/lab` (benches); the
assessment key is `kpis[].kpi.value` of `GET .../assessment`.

## 1. Common definitions

| Term | Definition |
|---|---|
| **Window** | The requested period `[date_gte, date_lt)`: from `date_gte` 00:00 (included) to `date_lt` 00:00 (excluded), server time zone (default: the last 30 days, at most 1830 days). With `all_time=true` it runs from the day of the lab's first recorded session until now, so time before the lab had data does not lower the figures; with no session recorded it is the last 30 days. For April 6–10, send `date_gte=2026-04-06&date_lt=2026-04-11`. |
| **Session** | One completed remote session reported by the agent (`LabSessionLog`) with a login and a logout, whose login falls in the window. Session time is `logout − login`. |
| **Session owner** | The app user the session log resolved (`LabSessionLog.user`); for older rows without that link, the user whose username equals the login name (case ignored, `DOMAIN\` dropped). An ambiguous name counts for nobody. |
| **Session bench** | The bench the computer stood on at login (`LabSessionLog.bench`). |
| **Expected booking** | A bench booking that is approved, not cancelled and has started inside the window. Expired bookings are included (no-shows). |
| **Finished booking** | An expected booking whose slot is over or that was completed. Only finished bookings count for Booking Attendance. |
| **Booking owner** | The requester, else the creator. |
| **Booking timeline** | All sessions linked to one booking (`LabSessionLog.booking`) merged into one set of intervals: overlapping sessions count once. |
| **Unused tail** | Booked time after the timeline's last session, counted from **15 minutes** (`EARLY_RELEASE_MIN_SECONDS`). |
| **Released tail** | The part of the unused tail freed by completing the booking before its end (`completed_at`). |
| **Hold** | From `starts_at` to the completion time when the booking was completed early, else to `ends_at`, never past now: the time the booking kept the bench from others. |
| **Nominal hours** | 8 hours per weekday of the window. There is no bench schedule yet. |
| **Downtime** | Recorded, not cancelled `ResourceDowntime` windows of the bench, clipped to the window (up to now), overlaps counted once. Downtime of a room or station is not yet included. |
| **Available hours** | Nominal hours × Availability. |
| **Official working hours** | Monday to Friday, 09:00–17:00 lab time (`official_hours_in_window`, analytics feature). Only bench Utilization is limited to them; bookings, holds and Session Hours count at any time. |

Ratios are fractions `0–1` rounded to 2 decimals, shown as percentages. A KPI is **null** ("—") when its
denominator is zero; null KPIs are left out of the score.

## 2. Score and ranking

- **Attainment per KPI (0–1):** higher is better, `min(1, value ÷ target)`; lower is better, `1` up to the
  target, then `1 − (value − target) ÷ (1 − target)`.
- **Status:** *On target* when the target is reached; *Near target* within 15 points of a ratio target (or at
  least 85 % of an hours target); otherwise *Below target*; *Not applicable* when null.
- **Score (0–100):** `round(100 × average attainment)` over the applicable headline KPIs, unweighted.
- **Minimum evidence:** members need **5 finished bookings** and benches **20 available hours** in the window;
  otherwise `score` is null ("Insufficient data").
- **Ranking:** by score, highest first; rows without a score last, by Session Hours.
- **Session Hours target:** `LEADERBOARD_MEMBER_SESSION_HOURS_TARGET` / `LEADERBOARD_BENCH_SESSION_HOURS_TARGET`
  (hours per 30 days, scaled to the window) when set; otherwise the median Session Hours of the members (or
  benches) with any session in the window. Returned as `session_hours_target`.

## 3. Member scorecard

| KPI | API field | Assessment key | Formula | Target |
|---|---|---|---|---:|
| **Booking Attendance** | `booking_attendance` | `booking_attendance` | finished bookings with timeline time inside the slot ÷ finished bookings (`attended_bookings` ÷ `resolved_bookings`) | ≥ 90 % |
| **Booking Utilization** | `booking_utilization` | `booking_utilization_rate` | Σ (timeline ∩ slot) ÷ Σ booked time, over expected bookings | ≥ 75 % |
| **Release Rate** | `early_release_rate` | `release_rate` | Σ released tail ÷ Σ unused tail; hours released in `released_hours` | ≥ 80 % |
| **Session Hours** | `session_hours` | `session_hours` | union of the member's session intervals, in hours (concurrent sessions once) | lab target |

Example: four bookings used fully and one no-show → Attendance 4 ÷ 5 = 80 % (near), Utilization 16 ÷ 20 h
= 80 %, Release Rate not applicable (no unused tail), Session Hours 16 h against a 16 h median → score
`(0.8 ÷ 0.9 + 1 + 1) ÷ 3` = **96**.

### Member context (not scored)

| Indicator | API field | Definition |
|---|---|---|
| **Access Location** (Remote from Office / Remote from Home) | `access_location`, `office_session_rate`, `home_session_rate`, `unknown_location_rate` | Share of sessions by the client computer name the agent reported (`LabSessionLog.remote_host`), as before: a name starting with `LEADERBOARD_HOME_HOST_PREFIXES` (default `10.`, the unresolved VPN address) is **home**; any other name is **office**. Sessions without a name use the client IP when networks are configured (`LEADERBOARD_OFFICE_NETWORKS` office; `LEADERBOARD_VPN_NETWORKS` or a public address home); otherwise **unknown**. `access_location` is the larger known share (office on a tie). |
| Slot Adherence | `slot_adherence` | Σ (timeline ∩ slot) ÷ Σ timeline. |
| Unbooked Sessions | `ad_hoc_rate` | sessions without a linked booking ÷ sessions. |
| After-Hours Share | `extended_hours_rate` | session time 20:00–06:00 (server time zone) ÷ session time. No bonus or penalty. |
| Volume | `total_sessions`, `total_usage_minutes`, `active_usage_minutes`, `avg_session_minutes`, `longest_session_minutes`, `labs_accessed`, `total_bookings`, `no_show_bookings`, `idle_reserved_minutes`, `last_remote_at`, `top_projects` | As named. |

## 4. Bench scorecard

| KPI | API field | Assessment key | Formula | Target |
|---|---|---|---|---:|
| **Availability** | `availability` | `availability` | `1 − downtime ÷ window length` (window up to now) | ≥ 95 % |
| **Utilization** | `utilization_rate` | `bench_utilization_rate` | union of the bench's session intervals inside official working hours ÷ available hours | ≥ 70 % |
| **Booking Occupancy** | `booking_fill` | `booking_occupancy_rate` | Σ hold ÷ available hours | ≥ 50 % |
| **Unused Booking Rate** | `reserved_unused_rate` (`reserved_unused_minutes`) | `reserved_unused_rate` | Σ (hold − timeline ∩ hold) ÷ Σ hold: no-shows and unreleased time | ≤ 10 % |
| **Session Hours** | `session_hours` | `session_hours` | Σ session time on the bench, in hours; concurrent sessions by different members each count | lab target |

Also returned: `nominal_minutes`, `available_minutes`, `downtime_minutes`, `held_minutes`. Context (not
scored): `active_users` (Active Users), `total_sessions`, `total_usage_minutes` (active minutes),
`total_bookings`, `no_show_bookings`, `resolved_bookings`, `booking_attendance`, `booking_utilization`,
`early_release_rate`, `idle_reserved_minutes`, `last_remote_at`, `top_projects`.

## 5. KPI assessment

`GET /leaderboard/users/<id>/assessment` (holders of `assessment.read_any` for anyone; a lab member for
themselves) and `GET /benches/<id>/assessment` (holders of `assessment.read_any`).

- **Scorecard:** one line per headline KPI with `unit` (`ratio` or `hours`), `value`, `previous_value`,
  `target` (in the unit), `attainment`, `status` and `weight` (always 1). The score is the board score.
- **Rating:** ≥ 85 *Exceeds expectations*; ≥ 70 *Meets expectations*; ≥ 50 *Partially meets
  expectations*; otherwise *Below expectations*; below the minimum evidence, *Insufficient data*.
- **Strengths:** KPIs on target, with the figure behind them. **Development areas:** KPIs near or below
  target (below first), each with the finding and a recommended action.
- **Trend:** the same computation over the equal-length previous window (`previous_value`, `previous_score`). With
  `all_time=true` there is nothing before the period, so both are null.

## 6. Configuration

| Setting (environment variable) | Default | Use |
|---|---|---|
| `LEADERBOARD_HOME_HOST_PREFIXES` | `10.` | Client computer names that mean a home (VPN) session. |
| `LEADERBOARD_OFFICE_NETWORKS` | empty | Office client networks (CIDR), for sessions without a computer name. |
| `LEADERBOARD_VPN_NETWORKS` | empty | VPN client networks (CIDR), counted as home, for sessions without a computer name. |
| `LEADERBOARD_MEMBER_SESSION_HOURS_TARGET` | 0 (median) | Member Session Hours target per 30 days. |
| `LEADERBOARD_BENCH_SESSION_HOURS_TARGET` | 0 (median) | Bench Session Hours target per 30 days. |

## 7. Known gaps

- Capacity is nominal (8 h per weekday); a bench schedule would replace it.
- The calendar reopening is taken as the booking's `completed_at`.
- Unresolved booking references (`unverified_booking` sessions) are not yet routed for review; they count as
  unbooked sessions.
- A session without a client computer name and without configured networks is counted as unknown origin.
