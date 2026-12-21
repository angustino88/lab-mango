# Task: <short title>

<!-- Working artifact: return it in chat or the pull request; do not commit it to the repository (docs/ai-team/documentation-map.md). -->

**Tier**: T0 / T1 / T2 — <why>
**Assigned role**: <role>

## Outcome
What user or business result should change?

## Acceptance criteria
- [ ] Observable result 1
- [ ] Observable result 2

## Non-goals
What must not change?

## Context
Relevant files, features, APIs, models, ADRs, standards to read.

## Standards preflight (required when an endpoint, serializer, view or query parameter changes)
Filled before implementation by the API Designer or the Lead (`docs/api/mechanisms.md` "Preflight").

| Operation | Rule ID (req / resp) | Applies | Current: pass / violation | Mechanism (registry) | Status |
|---|---|---|---|---|---|
| `POST /api/...` | req SAF-3 | yes | violation | `StrictObjectJSONParser` | opt-in |

Missing mechanisms and how they are handled (built first in `core/common`, or an owner-approved gap):
Breaking or not (resp VER-2):

## Constraints and risks
Security, permissions, data integrity, concurrency, migration, performance, operations.

## Verification required
Tests, linters, types, architecture, schema checks, manual validation.

## Return
`docs/ai-team/templates/handoff-report.md`
