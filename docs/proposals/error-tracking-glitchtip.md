# Design: Error tracking with self-hosted GlitchTip

- Tier: **T2** (new dependencies, new integration, deploy and CSP changes). Needs security and QA review, an
  independent review and owner approval before merge.
- Status: **Implemented on branch `claude/determined-ride-nnun4s`** (lab-mango and beauty), pending review.
  Owner decision 2026-12-17: "ADD GlitchTip". Roadmap item P4.1 (`professional-lab-management-roadmap.md`).
- Date: 2026-12-17.

## 1. Problem

Unexpected errors are visible only as log lines in Loki. The same crash appears hundreds of times with no
grouping, nobody is alerted when a new kind of error starts, and errors in users' browsers never reach the
server at all. `config/settings/production.py` had a `TODO (infra-sentry)` for this.

## 2. Decision

Run one self-hosted **GlitchTip** for the company, and report errors to it from every department backend and
from the frontend with the **Sentry SDKs**, which GlitchTip accepts unchanged.

| Option | Why not chosen |
| --- | --- |
| Loki and Grafana only (already running) | No grouping into issues, no browser errors, no "new issue" alert. Kept for logs. |
| Sentry cloud, free plan | One user and about 5,000 errors a month; error data leaves the company network. |
| Sentry self-hosted | About 50 containers including Kafka and ClickHouse, 16 GB RAM minimum; "fair source" licence. |
| Grafana Faro (browser errors into Loki) | Covers the frontend only, with no issue grouping. Not evaluated in depth. |

GlitchTip is MIT-licensed, runs as one process plus PostgreSQL and Valkey (about 1 GB RAM), and keeps data
on the company's own server. Because the apps use the standard Sentry SDKs, moving to Sentry later means
changing the DSN only.

## 3. New dependencies (AGENTS.md rule 7)

| Package | Where | Purpose | Licence | Alternative considered | Maintenance owner |
| --- | --- | --- | --- | --- | --- |
| `sentry-sdk[django,celery]` `>=2.40,<3` (2.78.0 locked) | lab-mango | Report Django, Celery and logged errors | MIT | Custom logging handler posting to GlitchTip's API: re-implements grouping data, scrubbing and retries | Platform / Operations (**to confirm by the owner**) |
| `@sentry/react` `^11.27.0` | beauty | Report browser errors and errors caught by `ErrorBoundary` | MIT | Extend the existing `VITE_TELEMETRY_ENDPOINT` beacon: no receiver exists and no grouping | Frontend team (**to confirm by the owner**) |
| `glitchtip/glitchtip:7.0.1` image | server | The error tracking service | MIT | See section 2 | Platform / Operations (**to confirm**) |

## 4. Design

### Backend (`config/settings/error_tracking.py`)

- `production.py` calls `init_error_tracking(env)`. Without `SENTRY_DSN` nothing starts, so local, test and
  unconfigured departments behave exactly as before.
- Reported: unhandled errors in Django and Celery, and every `logger.error` / `logger.exception` record. The
  API's exception handler answers unexpected errors itself and logs them with `logger.exception`
  (`core/common/api/exceptions.py`), so API errors arrive through the logging integration.
- Not reported: `django.security.DisallowedHost` (host-header scanners). Performance tracing is off
  (`SENTRY_TRACES_SAMPLE_RATE=0`); Grafana covers metrics.
- Context: `environment` (`SENTRY_ENVIRONMENT`), `release` (the deployed git commit, set by
  `scripts/deploy/backend.sh` through `LABMANGO_RELEASE` → `SENTRY_RELEASE` in `docker-compose.prod.yml`), and
  the tag `backend_id` per department, so all departments share one GlitchTip project.

### Frontend (beauty `src/shared/lib/errorTracking.ts`)

- `main.tsx` calls `initErrorTracking()` first. Without `VITE_SENTRY_DSN` (build time) nothing starts.
- The SDK's global handlers report window errors and unhandled promise rejections. `ErrorBoundary` reports
  the errors it catches through `captureBoundaryError` (React does not rethrow them), tagged with the
  boundary's `source`. The existing client telemetry beacon is unchanged.
- The `Console` (console breadcrumbs) and `BrowserSession` (a ping on every page load) integrations are
  dropped. No session replay and no tracing.
- CSP: the frontend nginx adds `ERROR_TRACKING_ORIGIN` to `connect-src` through the `$error_tracking_origin`
  map in the templates; empty leaves the policy as it was.

### Server (`scripts/deploy/glitchtip/`)

Compose file based on upstream v7.0.1, with secrets that must be set (`SECRET_KEY`, `POSTGRES_PASSWORD`),
`ALLOWED_HOSTS` restricted to the public host plus `localhost` for the health check, self-registration off
after the first administrator, organization creation off, and 90-day retention. Bound to `127.0.0.1`, behind
the company TLS proxy. Operations: the folder's `README.md`.

## 5. Data rules (AGENTS.md rule 9)

| Data | Backend | Frontend |
| --- | --- | --- |
| User identity (id, e-mail, IP) | off (`user_info: False`) | off (`userInfo: false`) |
| Cookies | off | off |
| Request headers | allowlist: user-agent, content-type, content-length, accept, x-request-id; sensitive names `[Filtered]` | off |
| Request and response bodies | off (`http_bodies: []`) | off (`httpBodies: []`) |
| URL query parameters | kept, sensitive keys (`token`, `key`, `session`, ...) `[Filtered]` | kept; the SDK filters sensitive keys the same way (not exercised in the browser check) |
| SQL parameters, task arguments | off | not applicable |
| Local variables in stack frames | off | not applicable |
| Source lines around each frame | kept (5 lines; code, not data) | kept (minified unless source maps are uploaded) |
| Console output | not applicable | off |

## 6. Verification

| Check | Result |
| --- | --- |
| `uv run pytest tests/unit/test_error_tracking.py` | 6 passed: off without DSN; strict options; through the ASGI path, a failing request carrying a password body, session cookie, bearer token, query token and a personal local variable is reported with none of them; successful requests and DisallowedHost send nothing |
| Mutation checks | Turning on frame variables or request bodies fails the leak test. A cookie allowlist still passes, because the SDK always filters `session` / `sid` names. |
| `npm test` (beauty, includes `errorTracking.test.ts`) | passed: off without a valid DSN (also rejects `javascript:`), strict options, dropped integrations, single init |
| GlitchTip v7.0.1 from `scripts/deploy/glitchtip/compose.yml` (local Docker) | started healthy; rejects a foreign `Host` (400) |
| Backend → GlitchTip, real HTTP transport | issue "RuntimeError: unexpected failure in view" with release, environment and `backend_id`; none of the five secrets stored; a repeat grouped into the same issue |
| Browser → GlitchTip (production nginx config and CSP, headless Chromium) | issue "Error: frontend e2e boom" with release and environment; cookie, query token and localStorage value not stored; no CSP violation |
| nginx CSP rendering | with `ERROR_TRACKING_ORIGIN` set the origin is in `connect-src`; empty leaves the previous policy |

## 7. Open points

- Maintenance owners in section 3 are assumptions until the owner confirms them.
- Frontend source maps are not uploaded, so browser stack traces show minified code. Uploading them needs the
  GlitchTip CLI or `@sentry/vite-plugin` in the build: a separate change.
- `VITE_SENTRY_RELEASE` is not set automatically by the frontend build; the backend release is.
- During a Redis outage every request logs "Cache backend unavailable" at ERROR, so GlitchTip receives many
  events, grouped into one issue. Acceptable for now; revisit if it becomes noisy.
- Celery task failures go through the SDK's Celery integration; this was not exercised with a live worker.
- Alerts to Teams through GlitchTip webhooks: not verified.
