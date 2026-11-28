# Lab Mango KPI catalogue

**Proposed specification for member and bench management**
Revised 28 November 2026 · Examples use illustrative data.

## Design principles

- **Few headline KPIs.** Four for members and five for benches. Each answers one management question
  and points to one action. Everything else is context and is never scored.
- **Balance volume and behaviour.** Session Hours shows how much the lab is used, so the board separates
  heavy and light users. The booking KPIs show how well that time is used. Session Hours is capped at its
  target, so logging more hours cannot hide poor booking behaviour.
- **Hours before percentages.** Show the hours behind every rate, so a 50 % on a 1-hour booking does not
  read like a 50 % on a 40-hour week.
- **No assumed capacity.** Bench capacity comes from the bench schedule less verified downtime, not from
  8 hours per weekday.
- **Unknown is not zero.** A rate shows N/A when its denominator is zero and Unknown when evidence is
  missing. Unverified cases never count against a member.

## Member scorecard

| KPI | Question | Formula | Initial target | Action when below |
|---|---|---|---:|---|
| **Booking Attendance** | Do members use what they book? | Bookings with verified in-slot use ÷ finished bookings with a resolved outcome | ≥ 90 % | Remind before the slot; review repeated no-shows |
| **Booking Utilization** | Do members book the right length? | Verified in-slot hours (union of linked sessions) ÷ original reserved hours | ≥ 75 % | Suggest shorter slots based on past use |
| **Release Rate** | Do members free the bench when finished? | Hours reopened before the slot end ÷ unused tail hours (tails of 15 min or more). Show the hours released alongside. | ≥ 80 % | Prompt to release at logout |
| **Session Hours** | How much does the member use the lab? | Elapsed time of valid remote sessions in the period; concurrent sessions are merged so they count once. Attainment = min(1, hours ÷ target). | Lab target per period (default: lab median) | Check access or workload; confirm the member still needs a seat |

### Member context (not scored)

| Indicator | Definition | Use |
|---|---|---|
| **Slot Adherence** | Linked minutes inside the slot ÷ all linked minutes | Spot overruns into other members' slots |
| **Unbooked Sessions** | Sessions without a verified booking ÷ all sessions | Booking discipline; drill-down only |
| **Access Location** | Share of sessions from office, home or unknown, from recorded origin evidence | Network and support planning |
| **After-Hours Share** | Session time 20:00–06:00 lab local time ÷ session time | Support staffing; no bonus or penalty |

## Bench scorecard

| KPI | Question | Formula | Initial target | Action when out of range |
|---|---|---|---:|---|
| **Availability** | Is the bench in service when scheduled? | Available hours ÷ scheduled hours, where available = scheduled − verified downtime | ≥ 95 % | Raise maintenance; investigate repeat outages |
| **Utilization** | Is the bench actually used? | Union of remote session intervals inside available hours ÷ available hours | ≥ 60 % | Below 30 %: consider pooling or reassigning. Above 85 %: plan capacity |
| **Booking Occupancy** | Is there demand for the bench? | Hours held by bookings (each hold ends when the calendar reopens) ÷ available hours | ≥ 50 % | Compare with Utilization to separate low demand from wasted bookings |
| **Reserved Unused Hours** | How much capacity is blocked but not used? | Held booking hours − used hours within them. Includes no-show bookings and unreleased tails. | Trending down | Follow up with the members behind the largest totals |
| **Session Hours** | How much work runs on the bench? | Sum of valid remote session time on the bench; concurrent sessions by different members count separately. Attainment = min(1, hours ÷ target). | Lab target per period (default: lab median bench) | Low: promote or reassign the bench. High with high Utilization: plan capacity |

### Bench context (not scored)

| Indicator | Definition |
|---|---|
| **Users Served** | Distinct identified members with observed use; deduplicated across benches for lab totals |
| **Downtime Hours** | Verified unavailable hours inside the schedule, with monitored hours shown alongside |
| **Booking Attendance / Utilization** | The member formulas, aggregated over all bookings on the bench |

## Worked example: a five-hour booking

A member books Bench A from 09:00 to 14:00. They connect at 09:00, finish at 13:00 and release the booking at
13:15. The bench is scheduled 09:00–17:00 with no other bookings or downtime that day.

| Scorecard | KPI | Result | Working |
|---|---|---:|---|
| Member | Booking Attendance | 1 of 1 | Verified use inside the slot |
| Member | Booking Utilization | 80 % | 4 h used ÷ 5 h booked |
| Member | Release Rate | 75 % (0.75 h) | 0.75 h released ÷ 1 h unused tail |
| Member | Session Hours | 4 h | 09:00–13:00 connected |
| Bench | Availability | 100 % | 8 h available ÷ 8 h scheduled |
| Bench | Utilization | 50 % | 4 h used ÷ 8 h available |
| Bench | Booking Occupancy | 53 % | 4.25 h held ÷ 8 h available |
| Bench | Reserved Unused Hours | 0.25 h | 4.25 h held − 4 h used |
| Bench | Session Hours | 4 h | One 4-hour session |

Releasing at 13:00 raises Release Rate to 100 % and lowers Occupancy to 50 %. Booking Utilization stays at
80 % because it measures against the original booking.

## Assessment and recognition

- **Status** per KPI: On target, Near target (within 15 points of the target), Below target, or N/A.
- **Score** is the unweighted average attainment of the applicable headline KPIs. With four or five
  KPIs, weights add complexity without changing decisions.
- **Minimum sample:** no score below 5 resolved bookings (member) or 20 available hours (bench) in the
  period; show Insufficient data instead.
- **Recognition** replaces points-based ranking. Publish the members on target for all four KPIs and a
  **Most Improved** award for the largest gain in Booking Attendance between comparable periods (15/20 to
  18/20 is +15 points). Ties share the award. Hold recognition while unresolved bookings could change the
  result.
- **Review cadence:** monthly for members, weekly for bench operations. Confirm targets after one quarter
  of baseline data.

## Changes from the current leaderboard

| Current | Proposal |
|---|---|
| Show-up Rate counts linked sessions wholly outside the slot and bookings still in progress | Booking Attendance requires verified in-slot use on finished bookings |
| Early Release Rate measures to the completion time | Release Rate measures to the actual calendar reopening and reports the hours |
| Active Time Ratio, Workday Utilization and Ad-hoc Session Rate are scored | Removed from the score. Unbooked Sessions kept as context. Active time is reported only where Activity Coverage is high |
| RFO/RFH is estimated from login frequency | Access Location uses recorded origin evidence. Historical sessions stay Unknown |
| Extended-hours use earns bonus points | After-Hours Share is context only |
| Points rank by session count and active hours | Session Hours is a scored KPI capped at its target; recognition is based on the headline KPIs and improvement |
| Bench capacity is 480 min per weekday; Bench Utilization sums active time and is capped at 100 % | Capacity from the bench schedule less downtime; Utilization uses the interval union |
| Downtime is always 0 | Availability uses measured downtime, or Unknown |
| Idle Reserved Minutes covers only unreleased tails | Reserved Unused Hours also includes no-show bookings |
| 8 user and 5 bench KPIs, with weights | 4 member and 5 bench KPIs, unweighted |

## Release conditions

Publish a KPI only when its inputs are validated:

- **Calendar reopening event:** needed for Release Rate, Booking Occupancy and Reserved Unused Hours.
- **Bench schedules and downtime history:** needed for Availability, Utilization and Occupancy.
- **Booking verification:** split sessions into verified, unbooked and unresolved. Route unresolved
  sessions for review and keep them out of member results.
- **Session origin evidence:** needed for Access Location.
- **Activity Coverage:** the share of session time with agent activity data, shown beside any active-time
  figure.

Every rate shows its period, lab time zone and denominator. Facility totals sum hours and counts before
calculating percentages.

## Basis of the proposal

The comparison draws on the current leaderboard selectors and assessment (`kpis.md`), the session model, and
the React leaderboard mapper, table, ranking, assessment chart and Excel export. Targets are starting points
and need confirmation against production data and local operating policy before rollout.
