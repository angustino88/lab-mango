# DCIM backend work: handoff for the next session

Branch `claude/sleepy-planck-6eu46d`. PR: https://github.com/angustino88/lab-mango/pull/110.
Frontend PR: https://github.com/angustino88/beauty/pull/91 (its `docs/dcim/HANDOFF.md` has the full status, all four prompts
and the design images).

## Sources

- Prompts: `docs/dcim/prompts/dcim-hires-models-prompt.md`, `docs/dcim/prompts/dcim-rack-station-fix-prompt.md`.
- Missing API fields asked for by the frontend: `docs/dcim-api-requests.md` in beauty, and
  https://github.com/angustino88/lab-mango/issues/114.

## Status

- Rack stations (kind, default units, rack shelves, audit command): done.
- 22 embedded lab models and 5 rack devices (`EMBEDDED_BATCH_3` in `reference_models.py`): done.
- Hi-res phase 1 (room and close-up levels, `detail_file`, `detail_url`, export script): done.
- Next: hi-res phases 2–6, https://github.com/angustino88/lab-mango/issues/113.

## Decisions to keep

- The database is blank: schema changes go into `core/labs/migrations/0001_initial.py`, not a new migration. Still a T2
  change (design note and human approval before merge).
- The legacy `server-rack` GLB must stay byte-identical (sha256 `c59813ba…8bdb842`). The `room` level must keep
  building today's bytes; check every model's sha256 before and after a Builder change.
- Keep the rack contract: `asset.extras.labmango_rack` (`schema_version`, `units`, `u_bottom_m`, `u_top_m`).
- Original designs only: no vendor names, logos or trademarks.
- Reference models are built in Python (Builder and Pillow), deterministic, under 512 KB in `room`;
  `detail` at most 40,000 triangles and 2 MB.

## How to check

```bash
service postgresql start
uv run --frozen pytest core/labs/features/visual_models core/labs/features/locations -q -p no:cacheprovider
uv run --frozen ruff check <changed files> && uv run --frozen ruff format <changed files>
uv run --frozen python manage.py makemigrations --check --dry-run
uv run --frozen python manage.py spectacular_modules --output-dir openapi --check --settings=config.settings.test
```

The database, Celery and Django settings come from environment variables (`DATABASE_URL`,
`CELERY_BROKER_URL`, `DJANGO_SECRET_KEY`, `DJANGO_SETTINGS_MODULE`). Tests that need Redis fail in a
container without it.

After changing a serializer, regenerate OpenAPI with `uv run python manage.py spectacular_modules --output-dir openapi`.

Visual review of models:

```bash
uv run python scripts/visual_models/export_reference_models.py --output-dir /tmp/models --only server-rack,oscilloscope
```

Serve the folder and open `index.html` (room and close-up side by side). Contact sheets for PRs go in
`docs/screenshots/visual-models/`.
