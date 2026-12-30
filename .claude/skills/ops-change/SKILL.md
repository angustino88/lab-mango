---
name: ops-change
description: 'CI/CD, container, config, or observability change with rollout and rollback'
argument-hint: 'What changes, why, which environments'
---
Run this in the `devops-reliability-engineer` subagent, not in the main session. It does not see this conversation: brief it with
`docs/ai-team/templates/task-template.md`, the request below, and this file (`.claude/skills/ops-change/SKILL.md`) as its workflow.

# CI/CD, container, config, or observability change with rollout and rollback

Request: $ARGUMENTS

T2. Never deploy, restart production services, rotate credentials, or touch production data without explicit authorization; never print secrets.
1. Inspect the current pipeline, containers, config, and deploy process.
2. Assess operational impact: startup, migrations, config, resources, new alerts, new failure modes.
3. Define rollout order, feature flags if risky, rollback, and how to verify without touching production.
4. Report with evidence and unverified assumptions (`docs/ai-team/templates/handoff-report.md`).
