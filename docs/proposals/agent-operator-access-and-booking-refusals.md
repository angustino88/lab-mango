# Agent: lab operator access and booking refusal reasons

Status: implemented on branch `claude/awesome-johnson-dihmk8`, **pending owner approval** (risk tier T2:
public agent API contract and an authorization-related read). Date: 2026-11-30.

## Problem

1. The agent enables its operator-only screens (update check, Settings, Server config, Device monitor, Log
   check, Health check) from a hand-edited list on each computer (`login.admin_usernames`). The backend
   already knows who is a lab operator (`LabsPermission.LAB_OPERATIONS_MANAGE`, granted to `coord` and
   `admin`), but the agent cannot ask. Role changes in Lab Mango never reach the computers.
2. Booking validate and check-in answer every refusal with the same `is_eligible: false` /
   `is_checked_in: false` (owner decisions O15, O24). The agent can only say "this code cannot be used now",
   so users cannot tell a typo from a booking that starts in an hour or is still waiting for approval.

## Decision (requested)

### D1. `POST /agent/users/actions/check-access`

Signed agent request (`AgentSignatureAuthentication`, same headers, throttle and 401 behaviour as the other
`/agent/...` routes). Body `{"username": "<max 150>"}`; unknown fields are 422. Answer:

```json
{"data": {"username": "Operator", "is_known": true, "is_active": true, "is_lab_operator": true}}
```

* Username matched case-insensitively (the `users_user_username_ci_unique` constraint makes it unambiguous).
* Unknown username: `is_known: false`. Deactivated account: `is_active: false`. Both: `is_lab_operator: false`.
* `is_lab_operator` is `has_permission(user, LAB_OPERATIONS_MANAGE)` through
  `core.users.public.lab_access_for_username`, so `ROLE_PERMISSIONS` stays the only place that decides it.
  Superusers are operators.
* It is a display gate on the computer only. Every backend action still checks the person's own permission;
  nothing on the backend trusts the agent's answer.
* Published in `GET /agent/info` as capability `user_access` and endpoint `user_access`.

Disclosure: an enrolled agent can learn whether a username exists and whether it is an operator. Agents are
enrolled, signed, revocable lab computers that already resolve usernames against the directory, and operator
membership is not secret inside the lab. Alternatives considered: returning only for the user checked in
with a booking (rejected: operators usually sign in without a booking); returning the full permission set
(rejected: more than the agent needs).

### D2. Refusal reasons on validate and check-in (supersedes the "uniform answer" part of O15 and O24)

A refusal now carries a `refusal` object; success bodies are unchanged and old agents ignore the new field:

```json
{"data": {"is_eligible": false,
          "refusal": {"code": "not_started", "message": "This booking has not started yet.",
                      "starts_at": "2026-11-30T14:00:00+07:00", "ends_at": "2026-11-30T15:00:00+07:00"}}}
```

| code | when |
| --- | --- |
| `not_found` | no booking has this code (or blank) |
| `computer_not_placed` | this computer has no active bench |
| `wrong_computer` | the booking is on another bench |
| `pending_approval` / `rejected` | approval is not granted |
| `cancelled` / `completed` / `expired` | the booking is finished |
| `not_started` | before its start |
| `check_in_window_closed` | reserved, and more than 10 minutes after its start |
| `ended` | after its end |

Rules: the bench is checked before anything else, and `not_found`, `computer_not_placed` and
`wrong_computer` never carry booking times, so an agent learns nothing about another bench's booking
beyond the fact that the code exists. `booked_for` is never sent on a refusal. Booking codes carry 56 bits
of randomness and the agent routes are signed and throttled, so the existence signal cannot be used to
enumerate codes. Eligibility is unchanged: `policies.is_agent_login_eligible` is now
`agent_login_refusal(...) is None`.

`complete` and `extend` are unchanged (`extend` already explains its refusals).

## Evidence

* Code: `core/users/access.py` (`lab_access_for_username`), `core/agents/api/views.py`
  (`AgentUserAccessAPIView`, `_refusal_body`), `core/labs/features/bench_bookings/application/policies.py`
  (`agent_login_refusal`), `check_agent_booking_login.py`, `check_in_agent_booking.py`,
  `agent_booking_locks.py` (`lock_agent_booking_or_reason`).
* Tests: `core/agents/tests/api/test_agent_user_access.py`, `core/agents/tests/api/test_agent_booking_validation.py`,
  `core/labs/features/bench_bookings/tests/application/test_check_agent_booking_login.py`,
  `test_check_in_agent_booking.py`.
* Agent side: `angustino88/agent` branch `claude/awesome-johnson-dihmk8`.

## Residual risks

* An operator removed in Lab Mango keeps the agent screens until the agent's cache expires (5 minutes) or
  the next sign-in.
* When the backend is unreachable the agent falls back to its local list.
