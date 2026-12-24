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
| **Utilization** | Is the bench actually used? | Union of remote session intervals inside available hours ÷ available hours | ≥ 70 % (60 % until 24 December 2026) | Below 30 %: consider pooling or reassigning. Above 85 %: plan capacity |
| **Booking Occupancy** | Is there demand for the bench? | Hours held by bookings (each hold ends when the calendar reopens) ÷ available hours | ≥ 50 % | Compare with Utilization to separate low demand from wasted bookings |
| **Reserved Unused Hours** | How much capacity is blocked but not used? | Held booking hours − used hours within them. Includes no-show bookings and unreleased tails. Scored as a share of held hours (lower is better). | ≤ 10 % of held hours | Follow up with the members behind the largest totals |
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

## Worked example: a monthly board

One lab, November 2026. Member targets are those in the scorecard. The member Session Hours target is the
lab median. Benches have a lab-set Session Hours target of 120 h per month.

### Members

| Member | Booking Attendance | Booking Utilization | Release Rate | Session Hours |
|---|---|---|---|---|
| A | 10 / 10 = 100 % | 32 h / 40 h = 80 % | 6 h / 8 h = 75 % | 48 h |
| B | 9 / 10 = 90 % | 18 h / 36 h = 50 % | 2 h / 10 h = 20 % | 30 h |
| C | 6 / 8 = 75 % | 20 h / 24 h = 83 % | 3 h / 3 h = 100 % | 20 h |
| D | 12 / 12 = 100 % | 45 h / 50 h = 90 % | 4 h / 4 h = 100 % | 60 h |

The Session Hours target is the median of 20, 30, 48 and 60 h, which is (30 + 48) ÷ 2 = **39 h**.

| Rank | Member | Attendance | Utilization | Release | Session Hours | Score | Without Session Hours |
|---:|---|---:|---:|---:|---:|---:|---:|
| 1 | D | 1.00 | 1.00 | 1.00 | 1.00 | **100** | 100 |
| 2 | A | 1.00 | 1.00 | 0.94 Near | 1.00 | **98** | 98 |
| 3 | C | 0.83 Near | 1.00 | 1.00 | 0.51 Below | **84** | 94 |
| 4 | B | 1.00 | 0.67 Below | 0.25 Below | 0.77 Below | **67** | 64 |

Working for member C: Attendance 75 % ÷ 90 % = 0.83, Utilization 83 % passes 75 % (1.00), Release 100 %
passes 80 % (1.00), Session Hours 20 ÷ 39 = 0.51. The score is (0.83 + 1 + 1 + 0.51) ÷ 4 = 0.84, so **84**.

What the board tells the manager:

- **D** uses the lab most and books well. D is on target for all four KPIs and is recognised.
- **A** books well and works a lot. A releases slightly late (75 % against 80 %), so a release reminder is
  enough.
- **C** books carefully but uses the lab little. Without Session Hours, C would score 94 and look like a top
  user. Scoring hours shows the difference. Check whether C still needs regular access.
- **B** has a typical workload but books twice what B uses and rarely releases the bench. B blocks about
  18 h of booked time a month. Suggest shorter bookings and releasing at logout.

### Benches

| Bench | Scheduled | Downtime | Available | Used (union) | Held | Unused within holds | Session Hours |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | 160 h | 0 h | 160 h | 112 h | 120 h | 16 h | 150 h |
| 2 | 160 h | 16 h | 144 h | 36 h | 72 h | 42 h | 40 h |
| 3 | 160 h | 4 h | 156 h | 94 h | 80 h | 10 h | 110 h |

| Bench | Availability | Utilization | Occupancy | Reserved Unused | Session Hours | Score |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 100 % → 1.00 | 70 % → 1.00 | 75 % → 1.00 | 13 % → 0.96 Near | 150 h → 1.00 | **99** |
| 3 | 98 % → 1.00 | 60 % → 0.86 Near | 51 % → 1.00 | 13 % → 0.97 Near | 110 h → 0.92 Near | **95** |
| 2 | 90 % → 0.95 Near | 25 % → 0.36 Below | 50 % → 1.00 | 58 % → 0.46 Below | 40 h → 0.33 Below | **62** |

Working for bench 2: Availability 90 % ÷ 95 % = 0.95. Utilization 25 % ÷ 70 % = 0.36. Occupancy 50 % meets
50 % (1.00). Reserved Unused is 42 ÷ 72 = 58 %, so 1 − (0.58 − 0.10) ÷ 0.90 = 0.46. Session Hours
40 ÷ 120 = 0.33. The score is (0.95 + 0.36 + 1 + 0.46 + 0.33) ÷ 5 = 0.62, so **62**.

What the board tells the manager:

- **Bench 1** is the busiest. Session Hours (150 h) is higher than the used union (112 h) because members
  share it at the same time. With 70 % Utilization, plan extra capacity before it becomes a bottleneck.
- **Bench 3** is healthy. It is just below the utilization and hours targets.
- **Bench 2** looks booked (50 % Occupancy), but most of that time is unused: 42 of 72 held hours are idle,
  and 16 h of downtime cut its availability. Fix the downtime, follow up with the members holding the
  unused bookings, and consider pooling the bench if Session Hours stays low.

## Assessment and recognition

- **Status** per KPI: On target, Near target (within 15 points of the target; for hours, at least 85 % of
  the target), Below target, or N/A.
- **Attainment** per KPI (0–1): higher is better, `min(1, value ÷ target)`. Lower is better, `1` up to the
  target, then `1 − (value − target) ÷ (1 − target)`.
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

## Implementation status

Implemented on 29 November 2026 (reference: [kpis.md](kpis.md)). All headline KPIs, the score, the ranking,
the assessment and Access Location are live. Differences from this proposal, until the data exists:

- **Availability** uses nominal hours (8 h per weekday) and recorded bench downtime. There is no bench
  schedule yet.
- **Release Rate, Booking Occupancy and Reserved Unused Hours** take the booking's completion time as the
  calendar reopening.
- **Access Location** keeps the lab's existing rule: a client computer name that is an unresolved `10.`
  address is Remote from Home, any other name Remote from Office. Office and VPN networks are an optional
  fallback for sessions without a name.
- **Unresolved booking references** are not yet routed for review.

## Basis of the proposal

The comparison draws on the current leaderboard selectors and assessment (`kpis.md`), the session model, and
the React leaderboard mapper, table, ranking, assessment chart and Excel export. Targets are starting points
and need confirmation against production data and local operating policy before rollout.
