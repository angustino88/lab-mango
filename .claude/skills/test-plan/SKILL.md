---
name: test-plan
description: 'Plan and write tests that prove behavior and invariants'
argument-hint: 'Feature, endpoint, model, job, or diff; acceptance criteria or invariants'
---
Run this in the `qa-engineer` subagent, not in the main session. It does not see this conversation: brief it with
`docs/ai-team/templates/task-template.md`, the request below, and this file (`.claude/skills/test-plan/SKILL.md`) as its workflow.

# Plan and write tests that prove behavior and invariants

Request: $ARGUMENTS

Follow `.claude/rules/testing.md`.
1. Map each acceptance criterion and invariant to tests (criterion, test, result table).
2. Pick the cheapest layer that proves it; use PostgreSQL; cover positive, negative, boundary, permission-denied, duplicate/retry, invalid transitions, and concurrent conflict where state is contested.
3. Check test quality: would each test fail if the code were wrong?
4. Report exact commands and outcomes (passed, failed, skipped, not run).
