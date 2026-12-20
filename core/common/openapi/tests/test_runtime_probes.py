"""Probe logic of the runtime conformance gate, against a fake server (no database).

The gate itself runs every probe against the real URL configuration: tests/architecture/test_runtime_conformance.py.
"""

import json
from types import SimpleNamespace

import pytest

from core.common.openapi.runtime_probes import UNKNOWN_QUERY_KEY, operations, run

ENVELOPE = json.dumps({"error": {"code": "x", "message": "x", "details": [], "request_id": "0" * 32}}).encode()
HEADERS = {
    "X-Request-ID": "0" * 32,
    "Cache-Control": "private, no-store",
    "WWW-Authenticate": "Bearer",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
}
DOCUMENTED = {status: {} for status in ("200", "400", "401", "403", "404", "415", "422")}


def _document(method="post", path="/api/things", **operation):
    operation.setdefault("responses", DOCUMENTED)
    return {"paths": {path: {method: operation}}}


def _answer(status, body=ENVELOPE, headers=None):
    return SimpleNamespace(status_code=status, headers=HEADERS if headers is None else headers, content=body)


def _compliant(method, path, *, authenticated, query=None, body=None, content_type=None):
    if not authenticated:
        return _answer(401)
    if query:
        return _answer(400)
    if body is None:
        return _answer(200, b"{}")
    if content_type != "application/json":
        return _answer(415)
    try:
        parsed = json.loads(body, object_pairs_hook=_no_duplicates)
    except ValueError:
        return _answer(400)
    if not isinstance(parsed, dict):
        return _answer(400)
    details = [{"field": key, "code": "unknown_field"} for key in parsed]
    return _answer(
        422, json.dumps({"error": {"code": "v", "message": "v", "details": details, "request_id": "0"}}).encode()
    )


def _no_duplicates(pairs):
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate")
    return dict(pairs)


def _rules(document, send):
    return {(v.rule, v.location) for v in run(document, send).violations}


def test_compliant_write_passes_every_probe():
    document = _document(requestBody={"content": {"application/json": {}}})
    assert _rules(document, _compliant) == set()


def test_form_body_that_is_parsed_is_reported():
    def send(method, path, **kwargs):
        if kwargs.get("content_type") == "application/x-www-form-urlencoded":
            return _answer(422)
        return _compliant(method, path, **kwargs)

    document = _document(requestBody={"content": {"application/json": {}}})
    assert ("SAF-3", "POST /api/things") in _rules(document, send)


@pytest.mark.parametrize("status", [403, 404, 405, 409, 412, 413, 428, 429])
def test_answer_from_a_step_before_validation_leaves_the_body_rule_undecided(status):
    # req CHK-1: content negotiation and parsing may run before or after authorization, lookup, idempotency and
    # preconditions, so their answer is allowed and the body rule behind it is not observed.
    def send(method, path, **kwargs):
        if kwargs.get("content_type") == "text/plain":
            return _answer(status)
        return _compliant(method, path, **kwargs)

    responses = {**DOCUMENTED, str(status): {}}
    document = _document(
        path="/api/things/{id}", requestBody={"content": {"application/json": {}}}, responses=responses
    )
    assert _rules(document, send) == set()


@pytest.mark.parametrize("status", [403, 404, 405, 409, 412, 413, 428, 429])
def test_answer_from_a_step_before_validation_leaves_bdy6_undecided(status):
    def send(method, path, **kwargs):
        if (
            kwargs.get("content_type") == "application/json"
            and kwargs.get("body") == json.dumps({UNKNOWN_QUERY_KEY: 1}).encode()
        ):
            return _answer(status)
        return _compliant(method, path, **kwargs)

    responses = {**DOCUMENTED, str(status): {}}
    document = _document(
        path="/api/things/{id}", requestBody={"content": {"application/json": {}}}, responses=responses
    )
    assert _rules(document, send) == set()


def test_unknown_field_accepted_is_reported_as_bdy6():
    def send(method, path, **kwargs):
        if (
            kwargs.get("content_type") == "application/json"
            and kwargs.get("body") == json.dumps({UNKNOWN_QUERY_KEY: 1}).encode()
        ):
            return _answer(200, b"{}")
        return _compliant(method, path, **kwargs)

    document = _document(requestBody={"content": {"application/json": {}}})
    assert ("BDY-6", "POST /api/things") in _rules(document, send)


def test_validation_before_content_negotiation_is_reported_as_the_body_rule():
    def send(method, path, **kwargs):
        if kwargs.get("content_type") == "text/plain":
            return _answer(422)
        return _compliant(method, path, **kwargs)

    document = _document(path="/api/things/{id}", requestBody={"content": {"application/json": {}}})
    assert ("SAF-3", "POST /api/things/{id}") in _rules(document, send)


def test_ignored_query_key_and_undocumented_status_are_reported():
    def send(method, path, **kwargs):
        if kwargs.get("query") == {UNKNOWN_QUERY_KEY: "1"}:
            return _answer(200, b"{}")
        return _answer(418) if not kwargs["authenticated"] else _compliant(method, path, **kwargs)

    found = _rules(_document(method="get"), send)
    assert ("QRY-1", "GET /api/things") in found
    assert ("DOC-2", "GET /api/things -> 418") in found


def test_server_error_html_error_and_missing_headers_are_reported():
    def send(method, path, **kwargs):
        if not kwargs["authenticated"]:
            return _answer(401, b"<html>", headers={})
        return _answer(500)

    found = _rules(_document(method="get"), send)
    assert ("HTTP-3", "GET /api/things [unknown_query]") in found
    assert ("ERR-8", "GET /api/things -> 401") in found
    assert ("CCH-1", "GET /api/things -> 401") in found
    assert ("OBS-1", "GET /api/things") in found
    assert ("SEC-9", "GET /api/things") in found


def test_public_operations_skip_the_anonymous_probe():
    document = _document(method="get", security=[])
    (operation,) = operations(document)
    assert operation.is_public
    calls = []

    def send(method, path, **kwargs):
        calls.append(kwargs["authenticated"])
        return _compliant(method, path, **kwargs)

    run(document, send)
    assert calls == [True]


def test_path_parameters_match_nothing():
    document = _document(
        method="get",
        path="/api/things/{id}/parts/{uid}/{slug}",
        parameters=[
            {"in": "path", "name": "id", "schema": {"type": "integer"}},
            {"in": "path", "name": "uid", "schema": {"type": "string", "format": "uuid"}},
            {"in": "path", "name": "slug", "schema": {"type": "string"}},
        ],
    )
    (operation,) = operations(document)
    assert operation.concrete_path() == (
        "/api/things/2147000123/parts/00000000-0000-4000-8000-00000000c0de/zz-conformance-missing"
    )


def _with(status_for, base=_compliant):
    def send(method, path, **kwargs):
        override = status_for(kwargs)
        return base(method, path, **kwargs) if override is None else override

    return send


def test_anonymous_lookup_before_authentication_breaks_check_order():
    send = _with(lambda kw: _answer(404) if not kw["authenticated"] else None)
    found = _rules(_document(method="get", path="/api/things/{id}"), send)
    assert ("CHK-1", "GET /api/things/{id} [anonymous]") in found


def test_anonymous_403_instead_of_401_is_reported():
    send = _with(lambda kw: _answer(403) if not kw["authenticated"] else None)
    assert ("SEC-1", "GET /api/things") in _rules(_document(method="get"), send)


def test_unknown_field_must_be_a_422_that_names_it():
    unknown_field_body = json.dumps({UNKNOWN_QUERY_KEY: 1}).encode()

    def answering(status, details):
        body = json.dumps({"error": {"code": "v", "message": "v", "details": details, "request_id": "0"}}).encode()
        return _with(lambda kw: _answer(status, body) if kw.get("body") == unknown_field_body else None)

    document = _document(requestBody={"content": {"application/json": {}}})
    assert ("BDY-6", "POST /api/things") in _rules(document, answering(400, []))
    assert ("BDY-6", "POST /api/things") in _rules(document, answering(422, [{"field": "name", "code": "required"}]))
    assert ("BDY-6", "POST /api/things") not in _rules(document, answering(404, []))


def test_a_probe_that_raises_is_reported():
    def send(method, path, **kwargs):
        raise RuntimeError("boom")

    report = run(_document(method="get"), send)
    assert {(v.rule, v.location) for v in report.violations} == {("HTTP-3", "GET /api/things")}
    assert report.errors == ["GET /api/things: RuntimeError: boom"]
