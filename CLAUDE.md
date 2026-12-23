@AGENTS.md

# Claude Code setup

All project rules are in `AGENTS.md` (imported above) and the documents it names. This file covers only how the
Claude Code pieces fit together.

## Path-scoped rules
`.claude/rules/*.md` load by themselves when a file matching their `paths` is read or written with the file tools.
They do not load for a file seen only in a diff or search result, or changed by a shell command such as `sed -i`:
read the matching rule yourself in those cases.

For an API change, also read the sections of `docs/api/request-standard.md` and `docs/api/response-standard.md` that
`.claude/rules/api-design.md` points to, and the registry and preflight in `docs/api/mechanisms.md`.

When adjacent code and an owner document disagree, follow the document (AGENTS.md "Existing code is
transitional"). Find a conforming example before copying a nearby one.

## The team
- The main session is the **Engineering Lead**: it tiers the task, sets the acceptance criteria and checks the
  evidence. For T1 and T2 work, follow `docs/ai-team/engineering-lead.md`. It makes T0 changes, and T1 changes it can
  finish in a handful of tool calls, itself.
- Each subagent has to rebuild context, so start one for a sizeable, independent piece of work, for the specialists
  a T2 change needs, and for every review the tier requires in AGENTS.md "Risk tiers". The main session never stands
  in for the independent reviewer. The specialists have no Agent tool, so only the main session delegates.
- Specialists are the subagents in `.claude/agents/`. Pick them with `docs/ai-team/team.md` "Routing by change type".
  Every brief uses `docs/ai-team/templates/task-template.md`, because a subagent does not see this conversation.
- Workflows are the skills in `.claude/skills/` (for example `/api-change`, `/feature`, `/bug-fix`). Use the one that
  matches the task. `/independent-review` and `/security-audit` are this project's reviews; the built-in `/review` and
  `/security-review` do not follow the project's review format.
- A T2 change is not done until the independent reviewer has run on the diff and the human owner has approved.
