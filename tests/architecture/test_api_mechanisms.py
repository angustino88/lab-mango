"""One mechanism per API rule: features use the shared implementation, they never build a second one.

Registry (concern → rule IDs → the one shared mechanism → this gate): ``docs/api/mechanisms.md``.

The API audits found the same rule implemented differently in each feature (idempotency, parsers, ETags, query
validation), each with its own gaps. This gate scans production code under ``core/`` (tests and migrations
excluded) and counts, per file, the places that do by hand what a shared mechanism owns:

* MECH-PARSER (req SAF-3, BDY-2 to BDY-4): request parser classes are defined only in ``core/common/api``.
* MECH-ERROR (resp ERR-1, ERR-8): no view builds an error body by hand (``Response({"error": ...})`` or
  ``{"detail": ...}``); errors are exceptions rendered by ``core.common.api.exceptions``.
* MECH-QUERY (req QRY-1, resp COL-4): query parameters are read through the operation's query serializer
  (``AppAPIView.validate_query``), never from ``request.query_params`` / ``request.GET`` directly.
* MECH-IDEMPOTENCY (resp RW-6, req WRT-8): the ``Idempotency-Key`` / ``Idempotency-Replayed`` headers are read and
  written only in ``core/common``.
* MECH-ETAG (resp CCH-2, RW-5, STR-9): ``ETag`` headers are set only in ``core/common``.

Known drift is in ``tests/architecture/api_mechanism_baseline.json`` as ``{rule: {file: count}}``. It may only
shrink: a count above the baseline (or a new file) fails, and a count below it fails until the baseline is lowered,
so a fix is locked in. Lower it after a fix with ``API_MECHANISMS_PRUNE=1 uv run pytest
tests/architecture/test_api_mechanisms.py``; it never raises a count.
"""

from __future__ import annotations

import ast
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CORE_ROOT = PROJECT_ROOT / "core"
SHARED_ROOTS = ("core/common/",)
BASELINE_PATH = Path(__file__).with_name("api_mechanism_baseline.json")

IDEMPOTENCY_LITERALS = frozenset({"idempotency-key", "idempotency-replayed", "http_idempotency_key"})
"""Compared case-insensitively: header names are case-insensitive (req HDR-2)."""
ERROR_BODY_KEYS = frozenset({"error", "detail"})
RESPONSE_CALLS = frozenset({"Response", "JsonResponse"})


def _production_files():
    for path in sorted(CORE_ROOT.rglob("*.py")):
        parts = path.relative_to(CORE_ROOT).parts
        if {"tests", "migrations", "__pycache__"} & set(parts[:-1]) or parts[-1].startswith("test_"):
            continue
        yield path


def _name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _dict_keys(node: ast.AST | None) -> set[str]:
    if isinstance(node, ast.Dict):
        return {key.value for key in node.keys if isinstance(key, ast.Constant) and isinstance(key.value, str)}
    return set()


def _findings(tree: ast.AST) -> Counter[str]:
    found: Counter[str] = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and any((_name(base) or "").endswith("Parser") for base in node.bases):
            found["MECH-PARSER"] += 1
        elif isinstance(node, ast.Call) and _name(node.func) in RESPONSE_CALLS:
            body = node.args[0] if node.args else next((kw.value for kw in node.keywords if kw.arg == "data"), None)
            if _dict_keys(body) & ERROR_BODY_KEYS:
                found["MECH-ERROR"] += 1
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
            if node.attr == "query_params" or (node.attr == "GET" and (_name(node.value) or "").endswith("request")):
                found["MECH-QUERY"] += 1
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value.lower() in IDEMPOTENCY_LITERALS
        ):
            found["MECH-IDEMPOTENCY"] += 1
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store):
            if isinstance(node.slice, ast.Constant) and str(node.slice.value).lower() == "etag":
                found["MECH-ETAG"] += 1
        elif isinstance(node, ast.Dict) and "etag" in {key.lower() for key in _dict_keys(node)}:
            found["MECH-ETAG"] += 1
        elif (
            isinstance(node, ast.Call)
            and _name(node.func) == "setdefault"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and str(node.args[0].value).lower() == "etag"
        ):
            found["MECH-ETAG"] += 1
    return found


def scan() -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = defaultdict(dict)
    for path in _production_files():
        relative = path.relative_to(PROJECT_ROOT).as_posix()
        if relative.startswith(SHARED_ROOTS):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=relative)
        for rule, count in _findings(tree).items():
            result[rule][relative] = count
    return {rule: dict(sorted(files.items())) for rule, files in sorted(result.items())}


def _load_baseline() -> dict[str, dict[str, int]]:
    if not BASELINE_PATH.exists():
        return {}
    return json.loads(BASELINE_PATH.read_text(encoding="utf-8"))["drift"]


def _write_baseline(drift: dict[str, dict[str, int]]) -> None:
    payload = {
        "description": (
            "Known places that hand-build what a shared API mechanism owns (docs/api/mechanisms.md). Counts only "
            "go down. Never raise one by hand: use the shared mechanism."
        ),
        "drift": {rule: files for rule, files in sorted(drift.items()) if files},
    }
    BASELINE_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def test_features_use_the_shared_api_mechanisms():
    current = scan()
    if os.environ.get("API_MECHANISMS_WRITE_BASELINE"):
        _write_baseline(current)
    baseline = _load_baseline()
    if os.environ.get("API_MECHANISMS_PRUNE"):
        _write_baseline(
            {
                rule: {
                    f: min(n, current.get(rule, {}).get(f, 0))
                    for f, n in files.items()
                    if current.get(rule, {}).get(f)
                }
                for rule, files in baseline.items()
            }
        )
        baseline = _load_baseline()

    grown, shrunk = [], []
    for rule in sorted(set(current) | set(baseline)):
        for path in sorted(set(current.get(rule, {})) | set(baseline.get(rule, {}))):
            now, known = current.get(rule, {}).get(path, 0), baseline.get(rule, {}).get(path, 0)
            if now > known:
                grown.append(f"{rule} {path}: {now} (baseline {known})")
            elif now < known:
                shrunk.append(f"{rule} {path}: {now} (baseline {known})")
    assert not grown, (
        "Code builds by hand what a shared API mechanism owns. Use the mechanism named in docs/api/mechanisms.md "
        "(if it does not exist yet, stop and escalate; never add a feature-local one):\n" + "\n".join(grown)
    )
    assert not shrunk, (
        f"Drift was fixed; lower {BASELINE_PATH.name} so it stays fixed (API_MECHANISMS_PRUNE=1):\n"
        + "\n".join(shrunk)
    )


def test_scanner_finds_each_hand_built_mechanism():
    source = """
class LocalParser(JSONParser): ...
def view(request):
    request.query_params.get("x")
    response = Response({"error": {"code": "x"}}, status=400)
    response["ETag"] = '"1"'
    response.setdefault("etag", '"2"')
    key = request.headers.get("Idempotency-Key")
    replayed = {"idempotency-replayed": "true"}
"""
    assert _findings(ast.parse(source)) == Counter(
        {"MECH-PARSER": 1, "MECH-QUERY": 1, "MECH-ERROR": 1, "MECH-ETAG": 2, "MECH-IDEMPOTENCY": 2}
    )
