# Onboarding (Get Started guide progress)

Keeps each person's progress through the frontend's Get Started guide, so it follows them between the office PC
and a lab bench PC, and a person promoted from Lab Member to Lab Coordinator gets the coordinator track as new.

## Model
`core/users/models/onboarding.py` `UserOnboardingTrack`: one row per user and track, created the first time the
person acts on that track (reads never create rows).

| Field | Meaning |
|---|---|
| `track_key` | `member_v1`, `coord_v1`, `finance_v1`, `admin_v1`. A new guide version is a new key, so people see it as new. |
| `status` | `not_started`, `in_progress`, `completed`, `dismissed`. Its own state machine, never mixed with `User.is_active`. |
| `completed_steps` | Stable keys of the guide modules finished, in order (at most 64, each `^[a-z0-9][a-z0-9-]{0,63}$`). |
| `rules_acknowledged_at` | When the person confirmed they read the lab rules at the end of the guide. Kept on reset. |
| `completed_at` | Set exactly when `status` is `completed`. |
| `version` | Raised on every change. |

Guards in PostgreSQL: `users_onboarding_one_row_per_track` (unique user and track),
`users_onboarding_valid_track_key`, `users_onboarding_valid_status`, `users_onboarding_completed_has_time`.

## Who sees which track
A track follows a permission, never a role name (`queries.TRACK_REQUIREMENTS`): `dashboard.read` opens
`member_v1`, `lab_operations.manage` opens `coord_v1`, `finance.manage` opens `finance_v1`, `workbook.import` opens
`admin_v1`. A track the caller's permissions do not open answers `404 onboarding_track_not_found`, like an unknown one.

`is_new_user` is true for 14 days (`NEW_USER_WINDOW`) from the first Microsoft sign-in
(`User.first_signed_in_at`, else `date_joined`), so an account provisioned long before use still gets the welcome; the frontend opens the welcome
on its own only for them and shows older accounts a quiet hint, so staff are not interrupted when the guide ships.

## API (signed-in people only; API keys have no guide)
| Operation | Does |
|---|---|
| `GET /api/users/me/onboarding` | `is_new_user` and every open track (not started when no row exists). Two queries. |
| `POST /api/users/me/onboarding/tracks/{track_key}/actions/complete-step` | Body `{"step_key"}`. Adds the step; not started or dismissed becomes in progress. |
| `POST .../actions/complete` | Finished; the first finish time is kept. |
| `POST .../actions/dismiss` | Skip for now; a finished track stays finished. |
| `POST .../actions/reset` | Start over: no steps, not started; the rules acknowledgement stays. |
| `POST .../actions/acknowledge-rules` | Records the lab rules acknowledgement; the first time is kept. |

Every action is idempotent (the same call twice leaves the same state and answers the same track), so retries need
no `Idempotency-Key` (resp RW-6 covers non-idempotent actions). Race guard: the unique constraint behind
`get_or_create`, then `select_for_update` on the row by every writer.

Not a gate: nothing here blocks bookings or any other action. A hard training gate would be a separate feature.
