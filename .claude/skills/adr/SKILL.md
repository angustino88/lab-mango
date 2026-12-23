---
name: adr
description: 'Write an Architecture Decision Record'
argument-hint: 'The decision, context, options considered, decision owner'
---
Run this in the `architecture` subagent, not in the main session. It does not see this conversation: brief it with
`docs/ai-team/templates/task-template.md`, the request below, and this file (`.claude/skills/adr/SKILL.md`) as its workflow.

# Write an Architecture Decision Record

Request: $ARGUMENTS

Use `docs/ai-team/templates/adr-template.md`. Decide the path via `docs/ai-team/documentation-map.md` (default `docs/architecture/decisions/NNN-short-title.md`) and state it.
1. Inspect existing ADRs and the code the decision affects; do not invent context.
2. Record the decision, at least two realistic options with trade-offs, and consequences (compatibility, operations, security).
3. Define enforcement: import-linter contract, test, or CI gate.
4. Status is Proposed until the decision owner accepts it. Documentation only.
