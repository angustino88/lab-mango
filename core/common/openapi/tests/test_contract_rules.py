"""Contract gate (response standard GEN-8, DOC-6).

The first test is the CI gate: the committed schema (kept equal to the code by the parity check) may contain
only violations listed in the baseline, and every listed violation must still exist, so the list only shrinks.
"""

import json
from pathlib import Path

import pytest

from core.common.openapi.contract_rules import (
    BASELINE_PATH,
    EMBEDDED_RESOURCE_EXTENSION,
    PROTOCOL_EXTENSION,
    find_violations,
    load_baseline,
)

SCHEMA_PATH = Path(__file__).resolve().parents[4] / "openapi" / "openapi-full.json"


def test_generated_schema_has_no_new_contract_violations():
    violations = find_violations(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))
    baseline = load_baseline()
    new = sorted(f"{v.key}: {v.message}" for v in violations if v.key not in baseline)
    fixed = sorted(baseline - {v.key for v in violations})
    assert not new, "New API contract violations (fix the code, never extend the baseline):\n" + "\n".join(new)
    assert not fixed, (
        f"Fixed violations are still listed in {BASELINE_PATH.name}; remove them so the baseline only shrinks:\n"
        + "\n".join(fixed)
    )


PROBLEM = {"content": {"application/json": {"schema": {"type": "object"}}}}
DOCUMENTED_PROBLEMS = {status: PROBLEM for status in ("400", "401", "403", "415", "422", "429")}
"""The error statuses DOC-2 requires of an authenticated JSON write on a collection."""


def _document(components, response_ref="Thing", request_ref=None):
    operation = {
        "responses": {
            "200": {"content": {"application/json": {"schema": {"$ref": f"#/components/schemas/{response_ref}"}}}},
            **DOCUMENTED_PROBLEMS,
        }
    }
    if request_ref:
        operation["requestBody"] = {
            "content": {"application/json": {"schema": {"$ref": f"#/components/schemas/{request_ref}"}}}
        }
    return {"paths": {"/api/things": {"post": operation}}, "components": {"schemas": components}}


def _ref(name):
    return {"$ref": f"#/components/schemas/{name}"}


def _rules(document):
    return {(v.rule, v.location) for v in find_violations(document)}


def test_compliant_resource_passes():
    components = {
        "Envelope": {"type": "object", "properties": {"data": _ref("Thing")}},
        "Thing": {
            "type": "object",
            "properties": {
                "id": {"type": "integer", "readOnly": True},
                "uid": {"type": "string", "format": "uuid"},
                "owner": _ref("Ref"),
                "kind": _ref("Choice"),
                "is_active": {"type": "boolean"},
                "created_at": {"type": "string", "format": "date-time"},
                "start_date": {"type": "string", "format": "date"},
                "blocked_by": _ref("PolyRef"),
                "owner_id": {"type": "integer", "writeOnly": True},
            },
        },
        "Ref": {"type": "object", "properties": {"id": {"type": "integer"}, "name": {"type": "string"}}},
        "PolyRef": {
            "type": "object",
            "properties": {"id": {"type": "integer"}, "name": {"type": "string"}, "type": {"enum": ["bench", "room"]}},
        },
        "Choice": {"type": "object", "properties": {"value": {"enum": ["a", "b"]}, "label": {"type": "string"}}},
    }
    assert _rules(_document(components, response_ref="Envelope")) == set()


@pytest.mark.parametrize(
    ("properties", "expected"),
    [
        ({"name": {"type": "string"}, "id": {"type": "integer"}}, ("REL-1", "Thing")),
        ({"id": {"type": "integer"}, "name": {"type": "string"}, "uid": {"type": "string"}}, ("REL-2", "Thing")),
        (
            {"id": {"type": "integer"}, "room_id": {"type": "integer"}, "room": {"$ref": "#/components/schemas/Ref"}},
            ("REL-6", "Thing.room_id"),
        ),
        ({"id": {"type": "integer"}, "active": {"type": "boolean"}}, ("NAM-2", "Thing.active")),
        (
            {"id": {"type": "integer"}, "created": {"type": "string", "format": "date-time"}},
            ("NAM-3", "Thing.created"),
        ),
        ({"id": {"type": "integer"}, "paid_at": {"type": "string", "format": "date"}}, ("NAM-3", "Thing.paid_at")),
        ({"id": {"type": "integer"}, "state": {"type": "string", "enum": ["open"]}}, ("ENU-1", "Thing.state")),
    ],
)
def test_response_rule_violations(properties, expected):
    ref = {"type": "object", "properties": {"id": {"type": "integer"}, "name": {"type": "string"}}}
    components = {"Thing": {"type": "object", "properties": properties}, "Ref": ref}
    assert expected in _rules(_document(components))


def test_id_form_reference_alone_is_allowed():
    """REL-16: `<relation>_id` is a valid reference form when it is the only form of that relation."""
    components = {
        "Thing": {"type": "object", "properties": {"id": {"type": "integer"}, "room_id": {"type": "integer"}}}
    }
    assert _rules(_document(components)) == set()


def test_relation_with_extra_keys_is_rejected_unless_embedded():
    owner = {"type": "object", "properties": {"id": {"type": "integer"}, "username": {"type": "string"}}}
    components = {
        "Thing": {"type": "object", "properties": {"id": {"type": "integer"}, "owner": _ref("Owner")}},
        "Owner": owner,
    }
    assert ("REL-3", "Thing.owner") in _rules(_document(components))

    components["Owner"] = {**owner, EMBEDDED_RESOURCE_EXTENSION: True}
    assert ("REL-3", "Thing.owner") not in _rules(_document(components))


def test_relation_arrays_are_checked():
    components = {
        "Thing": {
            "type": "object",
            "properties": {"id": {"type": "integer"}, "tags": {"type": "array", "items": _ref("Tag")}},
        },
        "Tag": {
            "type": "object",
            "properties": {"id": {"type": "integer"}, "name": {"type": "string"}, "code": {"type": "string"}},
        },
    }
    assert ("REL-3", "Thing.tags") in _rules(_document(components))


def test_protocol_components_follow_their_own_spec():
    components = {
        "Thing": {"type": "object", PROTOCOL_EXTENSION: "docs/x.md", "properties": {"backend_id": {"type": "string"}}},
    }
    assert _rules(_document(components)) == set()


def test_request_rules():
    components = {
        "Thing": {"type": "object", "properties": {"id": {"type": "integer", "readOnly": True}}},
        "ThingRequest": {
            "type": "object",
            "properties": {
                "id": {"type": "integer"},
                "owner": _ref("Ref"),
                "name": {"type": "string"},
            },
        },
        "Ref": {"type": "object", "properties": {"id": {"type": "integer"}, "name": {"type": "string"}}},
    }
    rules = _rules(_document(components, request_ref="ThingRequest"))
    assert ("BDY-7", "ThingRequest.id") in rules
    assert ("TYP-10", "ThingRequest.owner") in rules


# --- operation contract: DOC-2, HTTP-4, SAF-3, SAF-4 ---------------------------------------------------------


def _operation_rules(path, method, operation, security=None):
    document = {"paths": {path: {method: operation}}, "components": {"schemas": {}}}
    if security is not None:
        document["security"] = security
    return {(v.rule, v.location) for v in find_violations(document)}


def test_documented_json_write_passes():
    operation = {
        "requestBody": {"content": {"application/json": {"schema": {"type": "object"}}}},
        "responses": {"200": PROBLEM, **DOCUMENTED_PROBLEMS},
    }
    assert _operation_rules("/api/things", "post", operation) == set()


def test_missing_problem_statuses_are_reported_one_by_one():
    operation = {
        "requestBody": {"content": {"application/json": {"schema": {"type": "object"}}}},
        "responses": {"200": PROBLEM, "400": PROBLEM},
    }
    found = _operation_rules("/api/things/{id}", "patch", operation)
    assert {location for rule, location in found if rule == "DOC-2"} == {
        f"PATCH /api/things/{{id}} -> {status}" for status in ("401", "403", "404", "415", "422", "429")
    }


def test_public_operation_needs_no_auth_problems():
    operation = {"security": [], "responses": {"200": PROBLEM, "400": PROBLEM, "429": PROBLEM}}
    assert _operation_rules("/api/health", "get", operation) == set()


def test_form_and_text_request_bodies_are_rejected():
    json_body = {"schema": {"type": "object"}}
    operation = {
        "requestBody": {
            "content": {
                "application/json": json_body,
                "application/x-www-form-urlencoded": json_body,
                "multipart/form-data": json_body,
                "application/xml": json_body,
            }
        },
        "responses": {"200": PROBLEM, **DOCUMENTED_PROBLEMS},
    }
    assert _operation_rules("/api/things", "post", operation) == {
        ("SAF-3", "POST /api/things <- application/x-www-form-urlencoded"),
        ("SAF-3", "POST /api/things <- multipart/form-data"),
        ("SAF-4", "POST /api/things <- application/xml"),
    }


def test_multipart_upload_with_a_binary_part_is_allowed():
    upload = {"schema": {"type": "object", "properties": {"file": {"type": "string", "format": "binary"}}}}
    operation = {
        "requestBody": {"content": {"multipart/form-data": upload}},
        "responses": {"201": {"headers": {"Location": {"schema": {"type": "string"}}}}, **DOCUMENTED_PROBLEMS},
    }
    assert _operation_rules("/api/things/uploads", "post", operation) == set()


def test_created_response_documents_location():
    operation = {
        "requestBody": {"content": {"application/json": {"schema": {"type": "object"}}}},
        "responses": {"201": PROBLEM, **DOCUMENTED_PROBLEMS},
    }
    assert _operation_rules("/api/things", "post", operation) == {("HTTP-4", "POST /api/things -> 201")}


def test_range_filters_use_gte_lt_for_dates_and_min_max_for_numbers():
    operation = {
        "security": [],
        "parameters": [
            {"in": "query", "name": "from_date"},
            {"in": "query", "name": "date_to"},
            {"in": "query", "name": "since"},
            {"in": "query", "name": "occurred_at_after"},
            {"in": "query", "name": "occurred_at_before"},
            {"in": "query", "name": "occurred_at_lte"},
            {"in": "query", "name": "occurred_at_gte", "schema": {"type": "string", "format": "date-time"}},
            {"in": "query", "name": "occurred_at_lt", "schema": {"type": "string"}},
            {"in": "query", "name": "cost_max", "schema": {"type": "number"}},
            {"in": "query", "name": "cost_min"},
            {"in": "query", "name": "start_date_gte", "schema": {"type": "string", "format": "date"}},
            {"in": "query", "name": "end_month_lt"},
            {"in": "query", "name": "from_gte"},
            {"in": "query", "name": "date_from_gte"},
            {"in": "query", "name": "since_min"},
            {"in": "query", "name": "count_gte", "schema": {"type": "integer"}},
            {"in": "query", "name": "due_date_max", "schema": {"type": "string", "format": "date"}},
            {"in": "query", "name": "starts_at_after", "deprecated": True},  # no alias period: still reported
        ],
        "responses": {"200": PROBLEM, "400": PROBLEM, "429": PROBLEM},
    }
    assert _operation_rules("/api/events", "get", operation) == {
        ("QRY-5", "GET /api/events ?from_date"),
        ("QRY-5", "GET /api/events ?date_to"),
        ("QRY-5", "GET /api/events ?since"),
        ("QRY-5", "GET /api/events ?occurred_at_after"),
        ("QRY-5", "GET /api/events ?occurred_at_before"),
        ("QRY-5", "GET /api/events ?occurred_at_lte"),
        ("QRY-5", "GET /api/events ?count_gte"),
        ("QRY-5", "GET /api/events ?due_date_max"),
        ("QRY-5", "GET /api/events ?starts_at_after"),
        ("QRY-5", "GET /api/events ?from_gte"),
        ("QRY-5", "GET /api/events ?date_from_gte"),
        ("QRY-5", "GET /api/events ?since_min"),
    }


def test_bulk_operation_names_its_target_by_id():
    """ACB-4: `{action, id, data}` is the one request object that carries an `id`."""
    properties = {"action": {"type": "string"}, "id": {"type": "integer"}, "data": {"type": "object"}}
    components = {"OperationRequest": {"type": "object", "properties": properties}}
    rules = _rules(_document(components, request_ref="OperationRequest"))
    assert not {rule for rule in rules if rule[0] == "BDY-7"}
