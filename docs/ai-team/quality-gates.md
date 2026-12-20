# Quality Gates

Owner of verification commands. Run every gate whose "When" matches the change and report each as
**passed / failed / not run** with the exact command (AGENTS.md rule 8). Commands run from the repository
root with the project virtualenv (`uv run ...`, or `.venv/Scripts/python.exe` on Windows).

## Configured gates
| Gate | Command | When | In CI |
|---|---|---|---|
| Lint, changed files | `uv run ruff check <changed paths>` | every Python change | only `core/users`, `config/settings/base.py`, `config/urls.py`, `tests/architecture` |
| Format, changed files | `uv run ruff format --check <changed paths>` | every Python change | no |
| Types, changed files | `uv run mypy <changed paths>` | every Python change | no |
| Focused tests | `uv run pytest <feature>/tests -q` | every behavior change, first | full suite in `.github/workflows/ci.yml` |
| Architecture tests | `uv run pytest tests/architecture -q` | any import or new module | yes |
| Missing migrations | `uv run python manage.py makemigrations --check --dry-run` | models touched | yes |
| Deploy check | `uv run python manage.py check --deploy` with `DJANGO_SETTINGS_MODULE=config.settings.production` | settings, auth, middleware touched | yes |
| OpenAPI regenerate | `uv run python manage.py spectacular_modules --output-dir openapi` | API, serializer, or schema touched | no |
| OpenAPI tests | `uv run pytest tests/unit/test_openapi*.py core/common/openapi/tests -q --ds=config.settings.test` | API/schema sources, generator, contracts package, or OpenAPI tooling changed | `.github/workflows/api-lint.yml` |
| OpenAPI parity + validation | `uv run python manage.py spectacular_modules --output-dir openapi --check --settings=config.settings.test` | API/schema sources, generator, contracts package, dependencies, or generated files changed | `.github/workflows/api-lint.yml` |
| API contract gate | `uv run python -m core.common.openapi.contract_rules openapi/openapi-full.json` (CI runs it as `core/common/openapi/tests/test_contract_rules.py`) | API, serializer, or schema touched | `.github/workflows/api-lint.yml` (OpenAPI tests step) |
| API response contract (DOC-4) | runs inside every test via `conftest.py` (`openapi_response_contract`); report instead of failing with `RESPONSE_CONTRACT_REPORT=<file> uv run pytest -q` | API, serializer, view or schema touched | `.github/workflows/ci.yml` (Tests step, full suite) |
| API runtime probes | `uv run pytest tests/architecture/test_runtime_conformance.py -q` (baseline `core/common/openapi/runtime_baseline.json`, prune with `RUNTIME_PROBES_PRUNE=1`) | API, serializer, view, parser, middleware or schema touched | `.github/workflows/ci.yml` (Tests step, full suite) |
| API mechanism gate | `uv run pytest tests/architecture/test_api_mechanisms.py -q` (baseline `tests/architecture/api_mechanism_baseline.json`, prune with `API_MECHANISMS_PRUNE=1`) | any `core/` Python change | `.github/workflows/ci.yml` (Tests step) |
| Standards baselines only shrink | `python scripts/openapi/check_baselines_shrink.py origin/main` | any baseline file changed | `.github/workflows/api-lint.yml` (pull requests; skipped with the owner label `standards-baseline-approved`) |
| Spectral | see `.github/instructions/api-design.instructions.md` step 5 | `openapi/` or API/schema sources changed | `.github/workflows/api-lint.yml` |

The API workflow runs from `.github/workflows/` and retains bundling and Spectral's error threshold.
Its Python job uses test settings, disables dotenv loading, and supplies synthetic `DJANGO_SECRET_KEY`,
`DATABASE_URL`, and `CELERY_BROKER_URL` configuration. Schema/tooling tests need no database or broker
service; any accidental database access fails under pytest-django.

`--check` generates in memory, validates schemas and offline references, then reports sorted missing,
extra, and changed top-level YAML/JSON files. It never writes or cleans the output directory, ignores
non-YAML/JSON files, and excludes only the catalog's root `generated_at` value from comparison. YAML
and full JSON use exact text comparison (with universal newline handling); catalog JSON compares parsed
content. `--check` cannot be combined with `--dry-run` or `--no-clean`.

Use `--validate` with normal generation or `--dry-run` for validation without parity checking. Validation
uses the installed `drf_spectacular.validation.validate_schema` and verifies JSON pointers offline;
remote/external references are rejected rather than fetched. Standalone modules and the full schema
are validated, while the split master is validated after resolving its path and root component links
in memory. The components fragment is checked through those schemas, not as a standalone OpenAPI
document. This does not replace Spectral, certify endpoint behavior, or validate example payloads.
If validation fails in existing feature schemas, report the constraint and fix it in a separate feature
change; do not weaken this gate. Regenerate and commit artifacts separately when parity fails.

## Supply chain and secrets
| Gate | Command | When | In CI |
|---|---|---|---|
| Known vulnerabilities in `uv.lock` | `python scripts/security/pip_audit_gate.py` (baseline `scripts/security/pip_audit_baseline.json`, prune with `--prune`) | dependencies or `uv.lock` changed; CI also runs it weekly | `.github/workflows/security.yml` |
| Secrets in history | `gitleaks git --redact --config .gitleaks.toml .` (gitleaks 8.30.1) | every change | `.github/workflows/security.yml` |
| Breaking API changes | `oasdiff breaking <base openapi-full.json> openapi/openapi-full.json --fail-on ERR` (oasdiff 1.46.0) | API or schema changed | `.github/workflows/api-lint.yml` (pull requests; skipped with the owner label `breaking-change-approved`) |
| Dependency updates | Dependabot (`.github/dependabot.yml`): `uv` and GitHub Actions, weekly, grouped | n/a | GitHub |

Rules:
- A new advisory fails CI, also on a pull request that did not touch dependencies: upgrade the package in its own
  change. The baseline lists only advisories whose fix needs a planned major upgrade, and it only shrinks.
- A gitleaks finding is a real secret until proven otherwise: rotate it, then remove it from history. Only a value
  checked by hand to be no credential goes in `.gitleaksignore`, with the reason.
- Workflow actions are pinned to a commit SHA with the version as a comment; Dependabot updates both.
- Tools (AGENTS.md rule 7). All run only in CI or on demand, never in production, and add nothing to `uv.lock`:
  - pip-audit (PyPA): reads the PyPI advisory data. Alternative considered: Safety, whose database needs an
    account and licence.
  - gitleaks: one pinned binary with a checksum. Alternative considered: GitHub secret scanning, which depends
    on the repository plan and does not run on pull requests from this CI.
  - oasdiff: one pinned binary with a checksum. Alternative considered: openapi-diff (needs a JVM).
  - Maintenance owner: the repository owner. Dependabot pull requests are reviewed like any change.

## Not configured (report as "not run (not configured)"; do not add tooling inside a feature task)
`lint-imports` · `bandit` / `semgrep`.

## Rules
- Lint and type-check only the paths you changed; the repository has a known Ruff backlog outside the CI scope.
  A pre-existing failure in an untouched line is reported as "pre-existing", not fixed.
- Run focused tests first, then the wider suite for the touched app.
- Report skipped and flaky tests with counts.
- Weakening a gate (new `# noqa`, `# type: ignore`, `pytest.skip`, `xfail`, lowered threshold, narrowed CI
  path) needs a stated reason in the handoff and owner approval.
