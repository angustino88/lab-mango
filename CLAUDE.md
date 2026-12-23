@AGENTS.md

# Claude Code additions

All rules are in `AGENTS.md` (imported above) and the documents it names. This file adds none; it only maps the
Copilot-specific setup onto Claude Code, which does not read `.github/` on its own.

## Path-scoped instructions (Copilot `applyTo`, not loaded automatically here)
Before editing a file, read every `.github/instructions/*.instructions.md` whose `applyTo` glob matches it. The
most common ones:

| Files you touch | Read first |
|---|---|
| `**/api/**`, `serializers*.py`, `views*.py`, `urls*.py`, `permissions*.py`, `openapi/**` | `api-design.instructions.md`, then the sections of `docs/api/request-standard.md` / `docs/api/response-standard.md` it points to, and the registry and preflight in `docs/api/mechanisms.md` |
| `**/api/**`, `permissions*.py`, `policies*.py`, `**/auth*/**`, `settings*` | also `security.instructions.md` |
| `**/api/**`, `serializers*.py`, `tasks*.py` | also `query-performance.instructions.md` |
| `**/queries/**`, `selectors*.py` | `query-performance.instructions.md`, `database.instructions.md` |
| `**/models/**`, `**/migrations/**` | `database.instructions.md` |
| `**/application/**`, `tasks*.py`, `handlers*.py` | `write-safety.instructions.md`; for `tasks*.py` and `handlers*.py` also `async-and-integrations.instructions.md` |
| `**/tests/**` | `testing.instructions.md` |
| `Dockerfile*`, `docker-compose*.yml`, `.github/workflows/**`, `settings*`, `logging*.py` | `observability-and-operations.instructions.md` |
| any `core/**/*.py` | `architecture.instructions.md`, `django-conventions.instructions.md`, `coding.instructions.md` |

When adjacent code and an owner document disagree, follow the document (AGENTS.md "Existing code is
transitional"). Find a conforming example before copying a nearby one.

## The team
- The main session is the **Engineering Lead** (`.github/agents/engineering-lead.agent.md`): it tiers the task, sets
  the acceptance criteria and checks the evidence. That file's read-only limit describes Copilot's Lead; this
  session can edit, so it makes T0 changes, and T1 changes it can finish in a handful of tool calls, itself.
- Each subagent has to rebuild context, so start one for a sizeable, independent piece of work, for the specialists
  a T2 change needs, and for every review the tier requires in AGENTS.md "Risk tiers". The main session never stands
  in for the independent reviewer. The specialists have no Agent tool, so only the main session delegates.
- Specialists are subagents in `.claude/agents/`; each one follows its role file in `.github/agents/`. Pick roles
  with `docs/ai-team/team.md` "Routing by change type". Every brief uses
  `docs/ai-team/templates/task-template.md`, because a subagent does not see this conversation.
- Workflows are `.github/prompts/*.prompt.md` (for example `api-change`, `feature`, `bug-fix`, `review`).
  When the user names one, or the task matches one, read it and follow its steps.
- A T2 change is not done until the independent reviewer has run on the diff and the human owner has approved.
