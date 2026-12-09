# ADR 010 — Distributing the OpenAPI contract to consumers

- Status: **Proposed** (needs repository owner approval; nothing in this ADR is implemented yet)
- Date: 2026-12-09
- Decision owner: repository owner (backend and frontend)
- Scope: how consumers of this backend (React frontend `angustino88/beauty`, the Router, the agent and the
  telemetry gateway) obtain, pin and update the OpenAPI contract, and how breaking changes are caught before
  they reach them
- Related: [ADR 007](007-api-contract-gate.md) (shape rules gate), [API contract guide](../../api/contracts.md),
  [response standard](../../api/response-standard.md) VER-1..3 and DOC-5,
  [routing sync §9](../../agent-platform/routing-sync.md) (Router consumption contract)

## 1. Context (verified 2026-12-09)

### Producer side: strong

| Fact | Evidence |
| --- | --- |
| The contract is generated from code, not written by hand | `core/common/management/commands/spectacular_modules.py` |
| Generated files are committed: `openapi/openapi-full.json` (bundled), `openapi/openapi.yml` + one module per feature, `openapi/api-catalog.json` | `openapi/` |
| CI fails when the committed files differ from the code | `.github/workflows/api-lint.yml:67` (`--check`) |
| Shape rules are gated (ADR 007), Spectral lints the bundle, and every JSON response in the test suite is validated against the committed schema | `api-lint.yml`, `ci.yml`, `conftest.py` |
| Module files consumed by other systems are self-contained (`components` inlined, no external `$ref`) | `openapi/agents.yml`, `openapi/routing-sync.yml` |

### Gaps

| # | Gap | Evidence |
| --- | --- | --- |
| G1 | **No breaking-change check.** DOC-5 says "Breaking-change classification (VER-2) is checked in CI by comparing schema versions", but no workflow, test or script compares the schema with the base branch. `contracts.md` also lists "base-branch contract comparison" as requiring separate evidence. | `docs/api/response-standard.md:299`, `docs/api/contracts.md:55`, `.github/workflows/` (no match for a schema diff) |
| G2 | `info.version` is a constant `1.0.0`; a contract has no identity other than the commit it came from. | `openapi/openapi-full.json:5` |
| G3 | **The frontend's copy of the contract is unpinned and untracked.** `openapi/` is in the frontend's `.gitignore`; codegen reads `./openapi/openapi-full.json`, which each developer copies by hand. The generated client (`src/shared/api/generated/api.ts`, 22k lines) is committed, but nothing records which backend commit it was generated from. | beauty `.gitignore:17`, `scripts/rtk-query-codegen.mjs:9` |
| G4 | **The frontend client has drifted.** Regenerating it from backend `main` (`4917746`) with the frontend's own codegen config changes 1,304 lines: 33 operations missing (DCIM topology, telemetry thresholds and targets, requisition document void and download, equipment reference-data lookups) and 5 existing types changed (`DeviceRead`, `DeviceDetailRead`, `TelemetryEmbeddedDevice`, `AgentTelemetrySamplesBulkCreateApiArg`, `LabsDashboardSummaryRetrieveApiArg`). Nothing reported it. | beauty `main` `baab865` vs backend `main` `4917746`, reproduced with `@rtk-query/codegen-openapi@2.2.0` |
| G5 | The frontend has no CI, so a stale or hand-edited generated client is never detected. | beauty: no `.github/workflows/` |
| G6 | The frontend README says the split `openapi.yml` "is incomplete"; that holds only for the hand-copied folder. The backend's split files are complete and are bundled in CI. | beauty `README.md:87`, `api-lint.yml` (Redocly bundle step) |

Both repositories are public, so access control does not decide between the options below.

## 2. Options considered

| Option | Pinning | Reviewability of a bump | Detects drift / breaks | Cost and friction |
| --- | --- | --- | --- | --- |
| **A. Git submodule of `lab-mango` in each consumer** | Commit SHA | Bump shows only `Subproject commit a→b`; the contract diff is in another repo | No | Checks out the whole backend (repo ≈13.5 MB, including deploy config and 3D assets) for one 2.2 MB file; every clone, CI job, Docker build and cloud agent session needs `--recurse-submodules`, or codegen fails on an empty folder; detached HEAD; accidental bumps in unrelated commits |
| B. Submodule of a dedicated `labmango-api-contract` repo | Commit SHA | Same as A | No | Adds a third repo and a backend job (with a write token) to push generated files into it; same submodule friction |
| **C. Pinned snapshot + lock file in each consumer** | Commit SHA + sha256 | Bump PR shows the contract diff and the regenerated client diff side by side | Yes, with consumer CI parity check | One small sync script per consumer; no cross-repo secret |
| D. Versioned package or release assets (npm `@labmango/api-contract`, PyPI, GitHub Release) | Semver tag | Changelog in release notes | Only with extra tooling | Release process, registry and versioning policy; worth it once consumers outside this team exist |
| E. Consumers fetch `/api/schema` from a running backend | None | None | No | Builds depend on a live server and on which department backend answered; not reproducible |

## 3. Decision (proposed)

**Do not use a submodule. The backend stays the only producer. Consumers pin a snapshot by backend commit
SHA (option C), and the backend gains the breaking-change gate that DOC-5 already promises.** Option D replaces
C only when a consumer outside this team appears (see D7).

### D1. Contract identity

A contract version is the backend commit SHA on `main` that produced it. Consumers record that SHA; they do not
read `info.version`. Bumping `info.version` stays optional until D7.

### D2. Breaking-change gate in backend CI (closes G1, implements DOC-5)

Add a job to `api-lint.yml` that compares the PR's `openapi/openapi-full.json` with the same file on the base
branch and classifies changes by VER-2:

- breaking (removed or renamed operation, path or response field; changed type or format; a new required
  request field; a removed enum value; tighter validation) **fails the job** unless the PR carries an
  owner-applied `api-breaking-approved` label and adds the renames to
  [contract-migration-frontend-guide.md](../../api/contract-migration-frontend-guide.md) (AGENTS.md rule 6,
  VER-1);
- non-breaking changes are written to the job summary as a changelog for consumers.

Tool: [`oasdiff`](https://github.com/oasdiff/oasdiff) (`oasdiff breaking base.json pr.json --fail-on ERR`), a
single pinned binary used only in CI. Per AGENTS.md rule 7: **purpose**, VER-2 classification; **alternative**,
an in-house differ in `core/common/openapi/` in the style of `contract_rules.py`, which needs no dependency but
covers fewer cases and must be maintained here; **maintenance owner**, to be named by the owner. Not verified:
oasdiff has not yet been run against this repository's schemas.

### D3. Pinned snapshot in each consumer (closes G3)

In the frontend:

```
openapi/openapi-full.json     committed, byte-identical to the backend file at the pinned SHA
openapi/contract.lock.json    {"source": "angustino88/lab-mango", "path": "openapi/openapi-full.json",
                               "commit": "<40-char SHA>", "sha256": "<hash of the file>"}
```

- Remove `openapi/` from the frontend `.gitignore`. Both repositories are public, and the committed
  `api.ts` already holds every path and schema, so tracking the JSON exposes nothing new. **Owner to confirm**
  that the ignore entry has no other reason.
- `npm run api:sync -- [<backend ref>]` (default `main`) resolves the ref to a SHA, downloads the file at that
  SHA, checks the hash, writes the lock file and runs `api:generate`. `api:generate` stays offline and reads
  only the committed snapshot. `OPENAPI_SPEC` stays as an escape hatch for testing an unmerged backend branch,
  but a PR may not merge with a snapshot that does not match its lock file.
- Generated code stays in the frontend: RTK Query codegen injects into the frontend's own `baseApi`, so a
  prebuilt client package would not fit.

### D4. Consumer CI (closes G4 and G5)

Add a frontend workflow that runs on every PR:

1. `sha256sum` of `openapi/openapi-full.json` equals `contract.lock.json`'s `sha256`;
2. `npm run api:generate && git diff --exit-code src/shared/api/generated/` (the same parity idea as the
   backend's `--check`);
3. `npm run typecheck`, `npm run lint`, `npm test`.

Step 3 is where a changed type such as `DeviceRead` (G4) turns into a compile error at the call site.

### D5. Propagation: pull, do not push

A scheduled frontend workflow (weekdays, and on manual dispatch) runs `api:sync -- main`. When the SHA
changed, it opens or updates one PR, "contract: bump to `<short SHA>`", whose body lists the backend commits
in the range and the oasdiff changelog. The PR uses the frontend's own `GITHUB_TOKEN`, so no cross-repo secret
is needed. A push trigger from the backend (`repository_dispatch`) can come later; it needs a token that can
write to the frontend.

Coordinated breaking releases (ADR 007 §5, "the frontend must ship the field renames together with the
backend release") pin the frontend to the release commit's SHA in the same PR that adapts the UI.

### D6. Other consumers

The Router pins `openapi/routing-sync.yml`, and the agent and gateway pin `openapi/agents.yml`, with the
same lock-file pattern (D3) and their own parity check. Each pins only its slice, because the module files are
self-contained. The Router's contract tests (`routing-sync.md` §9) run against the pinned slice. These
repositories are outside this session and **not verified**.

### D7. When to move to option D

Publish versioned release assets (GitHub Release on a `contract-vX.Y.Z` tag, `info.version` set to the same
value and bumped by D2's classification: major for breaking, minor otherwise) when one of these holds: a
consumer outside this team, a consumer that cannot fetch from GitHub, or more than one backend line released in
parallel. Until then, a commit SHA is a version identifier that cannot drift.

## 4. Why not a submodule

A submodule gives one thing, a pinned SHA, and D3's lock file gives the same. It does not solve this
repository's actual problems: it would not have reported the 33 missing operations or the 5 changed types (G4),
and it does not classify breaking changes (G1). It adds costs:

- the consumer needs one file but checks out the whole backend;
- a bump shows as a SHA change, so frontend reviewers do not see the contract diff in their own PR;
- every clone path (developers, CI, Docker `COPY . .`, cloud agent sessions) must remember
  `--recurse-submodules`, and forgetting it fails codegen with a confusing "file not found";
- the Router and agent would each vendor the whole backend for one module file.

## 5. Consequences

- Every frontend change that touches the API is generated from a known backend commit, and the PR shows it.
- Drift becomes a scheduled PR instead of a surprise; G4's 1,304-line catch-up happens once, in the first bump.
- Backend PRs that break consumers fail CI unless the owner approves them explicitly.
- New, small maintenance surface: the sync script, two workflows and the oasdiff pin.

## 6. Rollout (each step is a separate, reviewable change)

| Step | Repo | Tier | Change |
| --- | --- | --- | --- |
| 1 | backend | T2 (CI) | D2 breaking-change job; update DOC-5 to point to it |
| 2 | frontend | T1 | D3: track `openapi/`, add `contract.lock.json` and `api:sync`, first bump to backend `main` (absorbs G4; fix the 5 changed types at their call sites) |
| 3 | frontend | T2 (CI) | D4 CI workflow; correct README line 87 (G6) |
| 4 | frontend | T2 (CI) | D5 scheduled bump workflow |
| 5 | Router, agent | n/a | D6, in their own repositories |

## 7. Open questions for the owner

1. Does `openapi/` in the frontend `.gitignore` have a reason other than size (D3)?
2. oasdiff, or an in-house differ, for D2? Who maintains it?
3. Should the scheduled bump (D5) run daily or on backend release only?
4. Is a breaking change allowed during the current redesign window (VER-1) without the label, or should the
   gate apply from now on?
