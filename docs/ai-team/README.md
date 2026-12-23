# Lab Mango backend AI team (Claude Code)

Everything is plain files read by Claude Code. Edit them directly; there is nothing to generate.

| Path | What it is |
|---|---|
| `AGENTS.md` | Always-on rules: sources of truth, non-negotiables, risk tiers, definition of done |
| `CLAUDE.md` | Loads `AGENTS.md` and says how rules, subagents and skills fit together |
| `docs/ai-team/engineering-lead.md` | The Lead's method; the main session plays this role |
| `.claude/agents/*.md` | 9 specialist subagents the main session delegates to |
| `.claude/rules/*.md` | Standards that load automatically for files matching `paths` |
| `.claude/skills/*/SKILL.md` | Workflows: `/feature` `/bug-fix` `/api-change` `/db-migration` `/model-design` `/model-implement` `/integration` `/refactor` `/performance` `/ops-change` `/test-plan` `/adr` `/architecture-review` `/architecture-design` `/architecture-update` `/security-audit` `/release-check` `/independent-review` |
| `docs/ai-team/team.md` | Roster, routing by change type, handoff protocol, decision rights |
| `docs/ai-team/quality-gates.md` | Gates to run and how to report them |
| `docs/ai-team/prompt-formats.md` | Fill-in prompt format per kind of work, mapped to skills and agents |
| `docs/ai-team/templates/` | Task brief, design doc, ADR, handoff, review report, feature architecture doc, model group doc, model catalog doc |
| `docs/ai-team/documentation-map.md` | Where architecture docs live, by domain, and which model-doc layout each domain uses (with Adopted/Proposed status). The architecture agent follows it; fill in your domains |
| `docs/ai-team/domain-glossary.md` | Domain terms; owner must complete |

## Architecture agent
`architecture` has three modes, one skill each:
- **Review** (`/architecture-review`): read-only; findings with priority, confirmed vs potential status, evidence.
- **Generate** (`/architecture-design`): proposed design, Mermaid diagrams, ADR; documentation only.
- **Update** (`/architecture-update`): targeted doc edits with an impact scan and consistency check.
Its report names the agent that should take each follow-up; the main session starts it.

## How to work
1. Describe the task, or start a skill. The main session tiers it and delegates.
2. Delegate with a full brief; one writer per file set.
3. Independent review (`/independent-review`) for T1/T2; human approval for T2 merges and all releases.

## Maintaining the setup
- **Tools.** `independent-code-reviewer` and `security-engineer` have no Edit or Write tool, because they must not
  edit. They keep Bash to run the gates.
- **Model.** The subagents set no `model`, so they use the session's model. To pin one, add `model:` to that agent's
  frontmatter.
- **Rules.** A `paths` pattern is relative to the repository root. When code moves, check that the patterns still
  match it.
- **Names.** Do not call a skill `review` or `security-review`: Claude Code has built-in commands with those names.
- Check what loaded with `/context`; run `/doctor prompt-audit` after larger edits.
