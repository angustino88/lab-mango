# Design: benches with several computers

- Tier: T2 (public API contract) · Status: Approved by the repository owner · Date: 2026-12-22

## Problem and acceptance criteria
A bench can hold several computers, but the dashboard returned only the first. The `activity_status` filter already
matched any of them, so filtering by "offline" could list a bench that showed "active". The status chips counted
computers under the label "benches".

1. The bench list and the bench detail return every computer on the bench, in the order of its position.
2. Existing clients keep working: `computing` and `activity_distribution` do not change.
3. The summary gives, per status, the number the `activity_status` filter lists.
4. No extra queries.

## API contract
| Operation | Change | VER-2 |
|---|---|---|
| `GET /api/labs/dashboard` | new `data[].computers`, a list of the `computing` shape | non-breaking (new response field) |
| `GET /api/labs/dashboard/benches/{bench_id}` | new `data.computers`, a list of the detail `computing` shape | non-breaking |
| `GET /api/labs/dashboard/summary` | new `data.bench_activity_distribution` | non-breaking |

`computing` is `computers[0]`, or `null` when the list is empty. Changing `activity_distribution` to count benches
was rejected: the same field with a new meaning is a breaking change (VER-2).

A bench with a free and an offline computer counts under both statuses, so `bench_activity_distribution` can add up
to more than `total_benches`. The rule "free" therefore means "at least one computer is free".

## Standards preflight
| Rule | Applies | Result | Mechanism |
|---|---|---|---|
| SAF-3, SAF-4, BDY-*, RW-5, RW-6, HTTP-4 | no: the three operations are reads without a body | n/a | n/a |
| QRY-1 to QRY-5 | no query parameter added or changed | unchanged | n/a |
| ERR-1, DOC-2, SEC-1 | no error case, permission or status added | unchanged | n/a |
| REL-15 | yes: computers are embedded resources | pass | `embedded_resource` (already on both computer serializers) |
| NAM-2, NAM-3, ENU-1 | yes: same fields as `computing` | pass; `activity_status` stays the string it is in `computing` | n/a |
| PRF-1, PRF-2 | yes | pass: query-count test with three computers per bench | existing `Prefetch` |
| PRF-3 | yes: a nested list | bounded by the equipment physically assigned to one bench; `equipment_by_category` on the detail has the same bound | page size caps the list |
| DOC-1 | yes | pass: `openapi/` regenerated in the same change | `spectacular_modules` |

## Read paths and query budget
| Endpoint | Query function | Budget |
|---|---|---|
| list | `list_dashboard_benches`: the prefetch already loads every assignment, computing profile and activity | unchanged |
| detail | `get_dashboard_bench_detail`: same | unchanged |
| summary | `get_dashboard_summary`: a second aggregate on the existing activity query | unchanged |

There is no write path, model or migration change.

## Authorization and threat notes
The permissions of the three operations do not change. IP address, remote user and RDP link of the second computer
become visible to the people who already see them for the first one in the list. The detail still leaves them out:
both fields are built by one function that follows `include_remote_details`.

## Rollout and rollback
The backend and the frontend can be released in either order: the frontend falls back to `computing` and
`activity_distribution`. Rollback is a revert.

## Tests
`TestDashboardBenchWithSeveralComputers` in `tests/api/test_views.py`: order, both endpoints, no remote data on the
detail, empty list, removed and deleted computers, maintenance of one computer, summary against filter, queries.
