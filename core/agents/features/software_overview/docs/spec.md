# Software overview

`GET /api/software-overview` (`agent.manage`, users only) puts the numbers of the other software features on one page. It
stores nothing and has no rules of its own.

| Part | From |
|---|---|
| `packages`, `installations`, `outdated_computer_count`, `outdated_packages` | `software.public.software_of_lab`; what "out of date" means is in `software/docs/spec.md` |
| `computers` | `software.public.count_computers` |
| `failures`, `failed_computer_count` | `software_jobs.public.recent_failures`: what failed in the last 7 days and is still open (see the state of a request in its spec), one entry per package and version |
| `problem_rules` | `software_rules.public.rules_with_a_problem`; paused rules are left out |
| `attention_count` | Failures, computers that are not ready and rules with a problem. The lists hold at most 5 of each |

It uses the `public.py` of `software`, `software_jobs` and `software_rules`; nothing imports it. The number of queries is
fixed, plus one permission check for each author of a rule. Every report is read once, only its names and versions of
packages in the repository count.
