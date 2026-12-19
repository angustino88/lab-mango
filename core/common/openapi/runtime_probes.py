"""Black-box probes of every documented operation against the runtime rules of the API standards.

Owner documents: ``docs/api/response-standard.md`` and ``docs/api/request-standard.md``. The schema gate
(``contract_rules``) reads only the documented shapes, and DOC-4 (``response_contract``) checks the bodies of the
responses a test happens to receive. Neither sees what a view does with a request nobody wrote a test for. This
module sends the same small set of hostile-but-harmless requests to **every** operation in the committed schema and
reports the answers that break a rule. A new endpoint is covered the moment it is in the schema; nobody has to
remember to write the test.

Probes. Every check cites a rule of the request standard (``req``) or the response standard (``resp``); a probe that
cannot decide reports nothing. A ``403``/``404`` from the object lookup is not "undecided" for the body probes: req CHK-1
puts content negotiation and parsing (steps 6, 7) before authorization and lookup (step 8), so it is reported as CHK-1,
and the body rule behind it is then not observed for that operation:

* ``anonymous``: no credentials on a non-public operation answers ``401`` with ``WWW-Authenticate`` (resp SEC-1),
  never a ``2xx`` and never ``403``.
* ``unknown_query``: an unknown query key is refused with ``400`` on every method (req QRY-1, resp COL-4).
* write operations with a JSON body (``POST``/``PUT``/``PATCH``):
  ``form_body`` and ``text_body`` are refused with ``415`` (req SAF-3), ``xml_body`` too (req SAF-4);
  ``bare_array`` is ``400`` (req BDY-2); ``malformed_json`` is ``400`` (req BDY-3); ``duplicate_key`` is ``400``
  (req BDY-4); ``unknown_field`` is never ignored, and a ``422`` names it with ``unknown_field`` (req BDY-6, VAL-3).
* every probe answer: never ``5xx`` (resp HTTP-3, req TST-4); every ``4xx`` is the JSON error envelope
  (resp ERR-1, ERR-8), states ``Cache-Control: no-store`` (resp CCH-1) and is documented for the operation
  (resp DOC-2); every answer carries ``X-Request-ID`` (resp OBS-1, ERR-4) and the security headers
  ``Referrer-Policy: no-referrer`` and ``Content-Security-Policy: default-src 'none'`` (resp SEC-9).

Path parameters are filled with values that match nothing, so authenticated probes reach validation and lookup but
never change an existing row. Technical module: it reads the schema file and imports no business app.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.common.openapi.contract_rules import Violation

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "openapi" / "openapi-full.json"
BASELINE_PATH = Path(__file__).with_name("runtime_baseline.json")

WRITE_METHODS = ("post", "put", "patch")
METHODS = ("get", "post", "put", "patch", "delete")
UNKNOWN_QUERY_KEY = "zz_conformance_probe"
MISSING_INTEGER = 2_147_000_123
MISSING_UUID = "00000000-0000-4000-8000-00000000c0de"
MISSING_STRING = "zz-conformance-missing"

_PARAMETER = re.compile(r"\{([^}]+)\}")

Send = Callable[..., Any]
"""``send(method, path, *, authenticated, query=None, body=None, content_type=None) -> response`` with ``status_code``,
``headers`` (case-insensitive mapping) and ``content`` (bytes)."""


@dataclass(frozen=True)
class Operation:
    method: str
    template: str
    parameters: dict[str, Any]
    responses: frozenset[str]
    is_public: bool
    has_body: bool

    @property
    def where(self) -> str:
        return f"{self.method.upper()} {self.template}"

    def concrete_path(self) -> str:
        return _PARAMETER.sub(lambda match: _missing_value(self.parameters.get(match.group(1), {})), self.template)


def _missing_value(schema: dict[str, Any]) -> str:
    if schema.get("type") == "integer":
        return str(MISSING_INTEGER)
    if schema.get("format") == "uuid":
        return MISSING_UUID
    return MISSING_STRING


def operations(document: dict[str, Any], prefixes: Iterable[str] = ("/api/",)) -> Iterator[Operation]:
    """Every operation of the schema under ``prefixes``, in schema order."""
    default_security = document.get("security")
    prefixes = tuple(prefixes)
    for template, path_item in document.get("paths", {}).items():
        if not template.startswith(prefixes):
            continue
        shared = path_item.get("parameters", [])
        for method in METHODS:
            operation = path_item.get(method)
            if not isinstance(operation, dict):
                continue
            parameters = {
                parameter["name"]: parameter.get("schema", {})
                for parameter in [*shared, *operation.get("parameters", [])]
                if isinstance(parameter, dict) and parameter.get("in") == "path"
            }
            security = operation.get("security", default_security)
            yield Operation(
                method=method,
                template=template,
                parameters=parameters,
                responses=frozenset(operation.get("responses", {})),
                is_public=security is not None and (security == [] or {} in security),
                has_body=bool(operation.get("requestBody")),
            )


@dataclass
class _Answer:
    probe: str
    status: int
    headers: Any
    content: bytes

    def body(self) -> Any:
        try:
            return json.loads(self.content or b"null")
        except ValueError:
            return None


@dataclass
class ProbeReport:
    violations: set[Violation] = field(default_factory=set)
    errors: list[str] = field(default_factory=list)
    statuses: Counter[tuple[str, int]] = field(default_factory=Counter)
    """How often each probe got each status: shows how much each probe could decide."""


BEFORE_NEGOTIATION_ONLY = frozenset({405, 413, 429})
"""Steps 1, 2 and 5 of req CHK-1 (method, size, rate limit) may answer before content negotiation and parsing."""
LATER_STEPS = frozenset({403, 404, 409, 412, 428})
"""Authorization, object lookup, idempotency and preconditions: req CHK-1 steps 8 to 10, after steps 6 and 7."""

UNKNOWN_FIELD_UNDECIDED = BEFORE_NEGOTIATION_ONLY | LATER_STEPS
"""Answers from steps before validation (req CHK-1 steps 1 to 10): BDY-6 cannot be observed behind them."""

# (probe, content type, raw body, rule, the status the rule requires)
BODY_PROBES: tuple[tuple[str, str, bytes, str, str], ...] = (
    ("form_body", "application/x-www-form-urlencoded", f"{UNKNOWN_QUERY_KEY}=1".encode(), "SAF-3", "415"),
    ("text_body", "text/plain", b"zz", "SAF-3", "415"),
    ("xml_body", "application/xml", b"<zz/>", "SAF-4", "415"),
    ("bare_array", "application/json", b"[]", "BDY-2", "400"),
    ("malformed_json", "application/json", b'{"zz":', "BDY-3", "400"),
    (
        "duplicate_key",
        "application/json",
        f'{{"{UNKNOWN_QUERY_KEY}":1,"{UNKNOWN_QUERY_KEY}":2}}'.encode(),
        "BDY-4",
        "400",
    ),
)


def _is_error_envelope(body: Any) -> bool:
    error = body.get("error") if isinstance(body, dict) else None
    return (
        isinstance(body, dict)
        and set(body) == {"error"}
        and isinstance(error, dict)
        and {"code", "message", "details", "request_id"} <= set(error)
    )


def _documented(status: int, responses: frozenset[str]) -> bool:
    return str(status) in responses or f"{str(status)[0]}XX" in responses or "default" in responses


def _names_unknown_field(body: Any) -> bool:
    details = (body or {}).get("error", {}).get("details", []) if isinstance(body, dict) else []
    return any(
        isinstance(item, dict) and item.get("field") == UNKNOWN_QUERY_KEY and item.get("code") == "unknown_field"
        for item in details
    )


def check_answer(operation: Operation, answer: _Answer, found: set[Violation]) -> None:
    """Rules every probe answer follows, whatever the probe."""
    where = operation.where
    if answer.status >= 500:
        found.add(Violation("HTTP-3", f"{where} [{answer.probe}]", f"caused a {answer.status}; bad input is a 4xx"))
        return
    if answer.status >= 400:
        if not _is_error_envelope(answer.body()):
            found.add(Violation("ERR-8", f"{where} -> {answer.status}", "error is not the JSON error envelope"))
        if "no-store" not in (answer.headers.get("Cache-Control") or ""):
            found.add(
                Violation("CCH-1", f"{where} -> {answer.status}", "error responses are `Cache-Control: no-store`")
            )
        if not _documented(answer.status, operation.responses):
            found.add(
                Violation(
                    "DOC-2", f"{where} -> {answer.status}", f"returned (probe `{answer.probe}`) but not documented"
                )
            )
    if not answer.headers.get("X-Request-ID"):
        found.add(Violation("OBS-1", where, "response has no `X-Request-ID`"))
    if (answer.headers.get("Referrer-Policy") or "") != "no-referrer" or "default-src 'none'" not in (
        answer.headers.get("Content-Security-Policy") or ""
    ):
        found.add(
            Violation("SEC-9", where, "API responses set `Referrer-Policy: no-referrer` and CSP `default-src 'none'`")
        )


def probe_operation(
    operation: Operation, send: Send, statuses: Counter[tuple[str, int]] | None = None
) -> set[Violation]:
    found: set[Violation] = set()
    path = operation.concrete_path()
    where = operation.where

    def ask(probe: str, **kwargs: Any) -> _Answer:
        response = send(operation.method, path, **kwargs)
        answer = _Answer(probe, response.status_code, response.headers, response.content)
        if statuses is not None:
            statuses[(probe, answer.status)] += 1
        check_answer(operation, answer, found)
        return answer

    if not operation.is_public:
        answer = ask("anonymous", authenticated=False)
        if 200 <= answer.status < 300:
            found.add(Violation("SEC-1", where, f"answers {answer.status} without credentials"))
        elif answer.status == 403:
            found.add(Violation("SEC-1", where, "missing credentials give 403, not 401"))
        elif answer.status == 401 and not answer.headers.get("WWW-Authenticate"):
            found.add(Violation("SEC-1", where, "401 carries `WWW-Authenticate`"))
        elif answer.status in {404, 409, 412, 422, 428}:
            found.add(
                Violation("CHK-1", f"{where} [anonymous]", f"answered {answer.status} before authentication (401)")
            )

    answer = ask("unknown_query", authenticated=True, query={UNKNOWN_QUERY_KEY: "1"})
    if answer.status < 400 or answer.status == 422:
        found.add(
            Violation("QRY-1", where, f"unknown query key answered {answer.status}; it is a 400 `invalid_query`")
        )

    if operation.method in WRITE_METHODS and operation.has_body:
        for probe, content_type, raw, rule, expected in BODY_PROBES:
            answer = ask(probe, authenticated=True, body=raw, content_type=content_type)
            if str(answer.status) == expected or answer.status in BEFORE_NEGOTIATION_ONLY:
                continue
            if answer.status in LATER_STEPS:
                found.add(
                    Violation(
                        "CHK-1",
                        f"{where} [{probe}]",
                        f"answered {answer.status} before content negotiation and parsing ({expected})",
                    )
                )
            else:
                found.add(Violation(rule, where, f"{probe} answered {answer.status}; the rule requires {expected}"))
        answer = ask(
            "unknown_field",
            authenticated=True,
            body=json.dumps({UNKNOWN_QUERY_KEY: 1}).encode(),
            content_type="application/json",
        )
        if answer.status not in UNKNOWN_FIELD_UNDECIDED and not (
            answer.status == 422 and _names_unknown_field(answer.body())
        ):
            found.add(
                Violation("BDY-6", where, f"unknown body key not reported as 422 `unknown_field` ({answer.status})")
            )
    return found


def run(document: dict[str, Any], send: Send, prefixes: Iterable[str] = ("/api/",)) -> ProbeReport:
    report = ProbeReport()
    for operation in operations(document, prefixes):
        try:
            report.violations |= probe_operation(operation, send, report.statuses)
        except Exception as exc:  # a probe that raises past the handler is an HTTP-3 / req TST-4 failure
            report.violations.add(Violation("HTTP-3", operation.where, f"probe raised {type(exc).__name__}"))
            report.errors.append(f"{operation.where}: {type(exc).__name__}: {exc}")
    return report


# --- baseline (same contract as contract_baseline.json: it only shrinks) -----------------------------------


def load_baseline(path: Path = BASELINE_PATH) -> set[str]:
    if not path.exists():
        return set()
    return set(json.loads(path.read_text(encoding="utf-8")).get("violations", []))


def write_baseline(keys: Iterable[str], path: Path = BASELINE_PATH) -> None:
    payload = {
        "description": (
            "Known runtime drift found by core/common/openapi/runtime_probes.py, shrinking to empty. Never add an "
            "entry by hand: fix the endpoint. See docs/api/mechanisms.md."
        ),
        "violations": sorted(set(keys)),
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
