---
name: independent-review
description: 'Independent review of the current changes'
argument-hint: 'Paste the task brief and acceptance criteria'
---
Run this in the `independent-code-reviewer` subagent, not in the main session. It does not see this conversation: brief it with
`docs/ai-team/templates/task-template.md`, the request below, and this file (`.claude/skills/independent-review/SKILL.md`) as its workflow.

# Independent review of the current changes

Review the working-tree/branch diff against the acceptance criteria below. Do not trust any author summary; run the quality gates you can (`docs/ai-team/quality-gates.md`). Return `docs/ai-team/templates/review-report.md`.

Request: $ARGUMENTS
