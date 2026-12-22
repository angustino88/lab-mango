# API Mechanisms and Standards Gates

Owner of: which shared implementation each rule of the API standards uses, the gates that check them, and the
preflight an agent completes before writing endpoint code. The rules themselves are owned by
[`response-standard.md`](response-standard.md) (cited as *resp*) and [`request-standard.md`](request-standard.md)
(cited as *req*); this document never restates them, it cites rule IDs.

## Why this exists
The endpoint audits (#136 and #138 to #143) found that the standards were followed per endpoint, by memory, so the
same rule was implemented differently in each feature: idempotency in at least eight places, problem responses
documented by two different helpers, relation-existence checks written twice, conflict mapping written twice. Every
copy had its own gaps, and every audit re-found them. Three layers stop that:

1. **One mechanism per rule** (the registry below). A feature uses the shared mechanism. When the registry says
   *missing*, nobody builds a feature-local one: the shared one is built first, in its own change.
2. **Preflight before code** (below). The brief maps every applicable rule ID to its mechanism before
   implementation starts, so the decision is made once, by the Lead or API Designer, and reviewed.
3. **Gates in CI** (below). A new endpoint is probed and checked the moment it is in the schema. Known drift is
   kept in shrink-only baselines; a new violation fails, and so does a baseline that grows.

## Registry
Status: **exists** = use it; **opt-in** = exists but a view must choose it (the default is non-compliant, so the
gates watch for the default); **missing** = do not implement locally, escalate (`docs/ai-team/team.md` "Stop and
return") so the shared one is built first.

| Concern | Rules | Mechanism | Status | Gate |
|---|---|---|---|---|
| Error envelope, all failure paths | resp ERR-1 to ERR-9, CCH-1 | raise a domain or DRF exception; `core/common/api/exceptions.py` renders it; `core/common/api/error_views.py` for routes outside DRF | exists | runtime ERR-8, HTTP-3, CCH-1; MECH-ERROR; Spectral `lm-error-*` |
| Request id | resp OBS-1, ERR-4; req TRC | `core/common/api/correlation.py` (first middleware) | exists | runtime OBS-1 |
| JSON body parsing | req SAF-3, SAF-4, BDY-2 to BDY-5 | `core/common/api/strict_json.py` `StandardJSONParser`, the project default (`REST_FRAMEWORK["DEFAULT_PARSER_CLASSES"]`, 1 MiB, `413` `payload_too_large` past it); an upload view sets `parser_classes = [MultiPartParser]` only (req UPL), and a view that needs another limit subclasses the parser | **exists** | schema SAF-3, SAF-4; runtime SAF-3, SAF-4, BDY-2 to BDY-4; MECH-PARSER |
| Unknown and read-only body keys | req BDY-6, BDY-7; resp RW-3 | `AppAPIView` strict input (`_strict_input_errors` in `core/common/api/api_views.py`): unknown keys and fields declared `read_only=True` on the write serializer are refused | exists | runtime BDY-6; schema BDY-7 |
| Query parameters | req QRY-1 to QRY-4, QRY-12; resp COL-4 | the operation's `query_serializer` read through `AppAPIView.validate_query` (an operation with no query contract calls it too, and every key is then unknown); field types in `core/common/api/filtering.py` | opt-in | runtime QRY-1; MECH-QUERY |
| Date and time ranges | req QRY-4, QRY-5 | `core/common/api/temporal_query.py` (`TemporalBoundField`, `TemporalRangeQueryMixin`) | exists | schema QRY-5 |
| Search | req QRY-7; resp OPT-9 | `core/common/api/search.py` `SearchQueryMixin` | exists | schema QRY-7 |
| Page-number pagination | resp COL-2; req QRY-8 | `core/common/api/pagination.py` (`ResultsSetPagination`, `with_page_query`) | exists | DOC-4 |
| Cursor pagination | resp COL-9; req QRY-8 | none shared | **missing** | none yet |
| Selector options | resp OPT-1 to OPT-13 | `core/common/api/options.py` `OptionsAPIView` | exists | `tests/architecture/test_options_contract.py` |
| Enums | resp ENU-1; req TYP-6 | `core/common/api/summary_serializers.py` `choice_field` | exists | schema ENU-1 |
| Relations | resp REL-1 to REL-16; req TYP-10 | `RelationSerializer`, `UserReferenceSerializer` in `summary_serializers.py` | exists | schema REL-*, TYP-10 |
| Money | resp FMT-2, FMT-7; req TYP-3, TYP-4 | `core/common/api/money.py` `MoneyField` | exists | schema FMT-2 |
| `Location` on create | resp HTTP-4 | `AppAPIView` sets it on `201`; override `created_location_path` when the resource lives elsewhere, and also set `created_location_without_id = True` when the created payload has no `id` | exists | schema HTTP-4 |
| Read caching, `ETag`, `304` | resp CCH-1, CCH-2, CCH-5 | `core/common/api/middleware.py` `ApiCacheHeadersMiddleware` | exists | runtime CCH-1; MECH-ETAG |
| Version `ETag`, `If-Match`, `412`/`428` | resp RW-5, STR-9; req WRT-9, WRT-12 | none shared | **missing** | MECH-ETAG (no new local copies) |
| `Idempotency-Key` on creates and actions | resp RW-6; req WRT-8, CHK-1 steps 3 and 4; write-safety section 3 | declare it with `operation(..., idempotency="optional" | "required")` and run the write through `AppAPIView.idempotent(handler, authorize=...)`. `authorize` is the object-level check; it runs before the lookup, also on replay. HTTP half `core/common/api/idempotency.py` (key check, credential scope, fingerprint of method, path with query and body; one key is one request per caller, so the same key on another path is `422`), database half `core/common/db/idempotency.py` (`try_claim_operation` lock → `409 request_in_progress`, savepoint, stored replay with `Idempotency-Replayed`), table `IdempotencyRecord`. Stores every outcome below `500` except `401` and `429`; kept `IDEMPOTENCY_KEY_RETENTION_HOURS` (24), purged hourly by `common.purge_expired_idempotency_records`. The handler runs inside the transaction, so external effects use `transaction.on_commit`. Not for responses that carry a one-time secret (bodies are stored in clear text). A principal that is not a user declares `idempotency_credential` | **exists**; the copies in the baseline move to it one feature at a time | MECH-IDEMPOTENCY (no new local copies); `tests/architecture/test_idempotency_contracts.py` (a declared header must be handled) |
| Relation ids in bodies that match nothing | resp REL-10, REL-11; req VAL-6 | none shared | **missing** | none yet |
| Uniqueness and state conflicts → `409` | req VAL-7; resp ERR-3 | `core/common/db/transactions.py` `atomic_command` (`conflict`); field-level `already_exists` is not shared | **missing** (field mapping) | none yet |
| Documenting problem responses | resp DOC-2, SEC-1, SEC-10, SEC-16 | `core/common/openapi/problem_responses.py` `reachable_problem_statuses`, applied to every operation by `config/schema.py` `ProjectAutoSchema`; it adds only the statuses the view can reach, an operation declares one of these itself only to give it a specific description or schema. A permission class that only checks identity sets `identity_only = True`; a view whose handler bypasses a shared step lists the statuses it cannot return in `openapi_unreachable_problems` (applies to every method of the view) | **exists** | schema DOC-2; runtime DOC-2 |
| Authentication and authorization | resp SEC-1, SEC-2; req SAF-1, SAF-2 | `core.users.public` permissions, `core/common/api/permissions.py` | exists | runtime SEC-1; `tests/architecture/test_access_control.py` |
| Security headers | resp SEC-9 | `core/common/api/middleware.py` `ApiSecurityHeadersMiddleware` (CSP, `Referrer-Policy`); Django `SecurityMiddleware` (HSTS, `nosniff`) | exists | runtime SEC-9 |
| Rate limits | resp SEC-10 | `core/common/api/throttling.py` | exists | schema DOC-2 (`429`) |

Open pull requests that add a local version of a *missing* mechanism (#141 `IdempotentCreateMixin` and
`DocumentedProblemsMixin`, #142 `CreateRequestReceipt` and `location_atomic_command`, #138
`require_existing_references`, #143 `ensure_target(field=)`, #140 `unique_conflicts`) are candidates for the
shared one: pick one design per row, move it to `core/common`, and have the others use it.

## Preflight (before any endpoint code)
Required in the brief (`docs/ai-team/templates/task-template.md` "Standards preflight") for every task that adds or
changes an endpoint, serializer, view or query parameter. The API Designer or the Lead fills it; the implementer does
not start without it.

1. List the operations touched (`METHOD /path`).
2. For each, the rule table of resp section 25 and req section 19: `Rule ID | applies | pass / violation | fix`.
   Cover at least: CHK-1 order, SAF-3/SAF-4, BDY-2 to BDY-7, QRY-1 to QRY-5, ERR-1/ERR-3, HTTP-4, DOC-2, SEC-1,
   RW-5/RW-6 when the operation writes.
3. The mechanism table: `Rule ID | mechanism from the registry | status`. Any row that is **missing** stops the
   task: either the shared mechanism is built first (its own change, T2 when it is a new cross-feature dependency),
   or the rule is recorded as a known gap with owner approval. Never a feature-local implementation.
4. Breaking or not (resp VER-2). Breaking needs a written plan and owner approval (AGENTS.md rule 6).

## Gates
All run in CI; commands in [`quality-gates.md`](../ai-team/quality-gates.md).

| Gate | What it sees | Where |
|---|---|---|
| Contract gate | the generated schema: shapes (REL, NAM, ENU, FMT, BDY-7, TYP-10, QRY-7, ACT-1) and operation declarations (DOC-2 required problem statuses, HTTP-4, SAF-3, SAF-4, QRY-5) | `core/common/openapi/contract_rules.py`, baseline `contract_baseline.json` |
| Spectral | the bundled schema (ENV, ERR, FMT, NAM, SEC-1, DOC-2) | `.spectral.yaml` |
| Response contract (DOC-4) | every JSON response a test receives, against the schema | `core/common/openapi/response_contract.py` |
| Runtime probes | every `/api/` operation, called without credentials, with an unknown query key and with form, text, XML, bare-array, malformed, duplicate-key and unknown-field bodies | `core/common/openapi/runtime_probes.py`, `tests/architecture/test_runtime_conformance.py`, baseline `runtime_baseline.json` |
| Mechanism gate | production code that hand-builds what a mechanism owns (MECH-PARSER, MECH-ERROR, MECH-QUERY, MECH-IDEMPOTENCY, MECH-ETAG) | `tests/architecture/test_api_mechanisms.py`, baseline `api_mechanism_baseline.json` |
| Baseline guard | a pull request that adds a baseline entry or raises a count | `scripts/openapi/check_baselines_shrink.py`, `.github/workflows/api-lint.yml` |

Limits of the runtime probes (report, do not assume):
- Path ids match nothing. On item routes the probes see authentication (req CHK-1 step 2). req CHK-1 lets content
  negotiation and parsing answer before or after the object lookup (step 3), so where the lookup answers first the
  body rules behind it (SAF-3, SAF-4, BDY-2 to BDY-4) are not observed there; BDY-6 and QRY-1 are never decided on
  item routes. Feature tests cover those, and the mechanism gate checks the code side.
- The success path is not exercised. Probes run as a superuser inside a savepoint that is always rolled back, with
  outbound network connections refused, so a write that gets through persists nothing and calls nothing outside.
- Rate limiting is reset between probes (SEC-10 is not probed). Only `/api/` is probed; `/agent/` and `/internal/`
  are not.

## Baselines
Each gate lists the drift that existed when it was introduced. A baseline only shrinks:
- a new violation fails the gate: fix the code with the registry's mechanism;
- a fixed violation still listed fails the gate: prune it in the same change
  (`contract_rules --prune-baseline`, `RUNTIME_PROBES_PRUNE=1`, `API_MECHANISMS_PRUNE=1`);
- a pull request that adds an entry fails the baseline guard. Growing a baseline is allowed only when the standard
  changed first (resp GEN-8) or a gate gained a rule, with owner approval recorded as the pull request label
  `standards-baseline-approved`.

Rebasing a branch over a change that fixed drift: regenerate the schema, then prune; never write a baseline.
