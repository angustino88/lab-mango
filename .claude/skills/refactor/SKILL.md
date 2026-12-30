---
name: refactor
description: 'Behavior-preserving refactor in small reviewable steps'
argument-hint: 'Module or feature, the reason, and files that must not change'
---
The main session runs this as the Lead (`docs/ai-team/engineering-lead.md`).

# Behavior-preserving refactor in small reviewable steps

Request: $ARGUMENTS

Behavior must stay identical.
1. Add characterization tests first where coverage is missing.
2. Plan small steps; each step leaves all tests green and is reviewable on its own.
3. No unrelated cleanup, no new dependencies, no public contract changes.
4. Run the quality gates (`docs/ai-team/quality-gates.md`) after each step; then hand off to `independent-code-reviewer`.
