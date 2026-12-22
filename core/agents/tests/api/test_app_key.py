"""PUT /agent/app-key: the desktop app's own key reports, but never touches commands."""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from core.agents.api import authentication
from core.agents.api.authentication import AgentPrincipal
from core.agents.application import (
    ENROLLMENT_CONTEXT,
    EnrollAgentInput,
    enroll_agent,
    issue_grant_for_agent,
    record_agent_heartbeat,
)
from core.agents.exceptions import AgentRequestUnauthenticated
from core.agents.models import AgentIdentity
from core.agents.tests.api.test_device_observations import payload as device_payload
from core.agents.tests.api.test_device_observations import send as send_devices
from core.agents.tests.signing import b64url, signed_headers

APP_KEY = "/agent/app-key"


def public_text(key: Ed25519PrivateKey) -> str:
    der = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return b64url(der)


def send(method: str, path: str, key, agent_uid, payload: dict | None = None):
    body = b"" if payload is None else json.dumps(payload).encode()
    headers = signed_headers(key, agent_uid, body, method=method, path=path)
    client: Any = APIClient()
    return client.generic(method, path, body, content_type="application/json", **headers)


@pytest.fixture
def app_key(enrolled):
    identity, key, _ = enrolled
    app = Ed25519PrivateKey.generate()
    response = send("PUT", APP_KEY, key, identity.agent_uid, {"public_key": public_text(app)})
    assert response.status_code == 200, response.content
    return app


def test_the_app_key_reports_and_the_enrolled_key_keeps_working(enrolled, app_key):
    identity, key, _ = enrolled
    for signer in (key, app_key):
        assert send("POST", "/agent/heartbeat", signer, identity.agent_uid, {}).status_code == 200


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("POST", "/agent/commands/actions/claim", None),
        ("POST", "/agent/commands/00000000-0000-4000-8000-000000000000/actions/report", {"status": "acked"}),
        ("GET", "/agent/command-keys", None),
        ("PUT", APP_KEY, {"public_key": "x"}),
    ],
)
def test_the_app_key_is_refused_on_command_routes(enrolled, app_key, method, path, payload):
    identity, key, _ = enrolled
    assert send(method, path, app_key, identity.agent_uid, payload).status_code == 403
    assert send(method, path, key, identity.agent_uid, payload).status_code != 403


def test_a_new_app_key_replaces_the_old_one(enrolled, app_key):
    identity, key, _ = enrolled
    newer = Ed25519PrivateKey.generate()
    for _ in range(2):  # repeating it changes nothing
        assert send("PUT", APP_KEY, key, identity.agent_uid, {"public_key": public_text(newer)}).status_code == 200
    assert send("POST", "/agent/heartbeat", app_key, identity.agent_uid, {}).status_code == 401
    assert send("POST", "/agent/heartbeat", newer, identity.agent_uid, {}).status_code == 200


def test_the_enrolled_key_cannot_be_the_app_key(enrolled):
    identity, key, _ = enrolled
    for value in (public_text(key), "not-a-key"):
        assert send("PUT", APP_KEY, key, identity.agent_uid, {"public_key": value}).status_code == 422
    with pytest.raises(IntegrityError), transaction.atomic():
        AgentIdentity.objects.filter(pk=identity.pk).update(app_public_key_sha256=identity.public_key_sha256)


def test_a_new_enrollment_grant_stops_the_app_key_and_enrolling_clears_it(enrolled, app_key):
    identity, _, actor = enrolled
    assert send("POST", "/agent/heartbeat", enrolled[1], identity.agent_uid, {}).status_code == 200
    issued = issue_grant_for_agent(identity.pk, 10, actor=actor)
    assert send("POST", "/agent/heartbeat", app_key, identity.agent_uid, {}).status_code == 401
    enroll_again(identity, issued.grant)
    assert send("POST", "/agent/heartbeat", app_key, identity.agent_uid, {}).status_code == 401
    identity.refresh_from_db()
    assert (identity.state, identity.app_public_key, identity.app_public_key_sha256) == ("active", "", "")
    assert identity.service_last_seen_at is None


def enroll_again(identity, grant):
    key = Ed25519PrivateKey.generate()
    der = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    message = b"\0".join(
        (
            ENROLLMENT_CONTEXT,
            settings.BACKEND_ID.encode(),
            str(identity.agent_uid).encode(),
            hashlib.sha256(grant.encode()).hexdigest().encode(),
            der,
        )
    )
    enroll_agent(
        EnrollAgentInput(
            grant=grant,
            public_key=b64url(der),
            proof=b64url(key.sign(message)),
            key_storage="software",
            agent_version="1",
            fingerprint="",
        )
    )


def test_spending_the_app_keys_rate_limit_does_not_lock_out_the_service(enrolled):
    identity, _, _ = enrolled
    assert AgentPrincipal(identity, is_app=True).pk != AgentPrincipal(identity).pk


PROFILE = "/agent/equipment/computing-profile"


def test_the_app_reports_the_computer_only_where_no_service_does(enrolled, app_key):
    identity, key, _ = enrolled
    body = {"os_name": "Windows 11"}
    send("POST", "/agent/heartbeat", app_key, identity.agent_uid, {})  # the app's heartbeat is not the service's
    assert send("PATCH", PROFILE, app_key, identity.agent_uid, body).status_code == 200

    send("POST", "/agent/heartbeat", key, identity.agent_uid, {})
    refused = send("PATCH", PROFILE, app_key, identity.agent_uid, body)
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "reported_by_service"
    assert send("PATCH", PROFILE, key, identity.agent_uid, body).status_code == 200

    AgentIdentity.objects.filter(pk=identity.pk).update(service_last_seen_at=timezone.now() - timedelta(hours=25))
    assert send("PATCH", PROFILE, app_key, identity.agent_uid, body).status_code == 200


@pytest.mark.parametrize(("collector", "status"), [("pnp", 403), ("pnp2", 403), ("discovery", 200)])
def test_the_app_cannot_replace_the_services_device_reports(enrolled, app_key, collector, status):
    identity, key, _ = enrolled
    send("POST", "/agent/heartbeat", key, identity.agent_uid, {})
    identity.refresh_from_db()
    report = device_payload(identity, collector_key=collector)
    assert send_devices(identity, app_key, report).status_code == status
    assert send_devices(identity, key, {**report, "sequence": 2}).status_code == 200


def test_a_device_report_cannot_make_all_later_ones_stale(enrolled):
    identity, key, _ = enrolled
    now_ms = int(timezone.now().timestamp() * 1000)
    assert send_devices(identity, key, device_payload(identity, sequence=2**53 - 1)).status_code == 422
    assert send_devices(identity, key, device_payload(identity, sequence=now_ms)).status_code == 200


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/agent/telemetry/config"),
        ("POST", "/agent/telemetry/discoveries"),
        ("POST", "/agent/telemetry/samples/bulk"),
    ],
)
def test_the_app_key_is_refused_on_telemetry_routes(enrolled, app_key, method, path):
    identity, key, _ = enrolled
    payload: dict | None = None if method == "GET" else {}
    refused = send(method, path, app_key, identity.agent_uid, payload)
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "permission_denied"
    allowed = send(method, path, key, identity.agent_uid, payload)
    assert allowed.status_code != 401 and allowed.json()["error"]["code"] != "permission_denied"


def test_a_heartbeat_of_the_old_key_does_nothing_after_enrolling_again(enrolled):
    identity, _, _ = enrolled  # as the authentication loaded it, before the key changed
    AgentIdentity.objects.filter(pk=identity.pk).update(public_key_sha256="0" * 64, service_last_seen_at=None)
    with pytest.raises(AgentRequestUnauthenticated):
        record_agent_heartbeat(identity)
    assert AgentIdentity.objects.get(pk=identity.pk).service_last_seen_at is None


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("PATCH", "/agent/equipment/activity", {"status": "free"}),
        ("POST", "/agent/bookings/actions/check-in", {"booking_code": "BK-1"}),
    ],
)
def test_other_writes_of_a_replaced_key_are_refused(enrolled, monkeypatch, method, path, body):
    """The key is replaced after the signature was checked."""
    identity, key, _ = enrolled
    authenticate = authentication.authenticate_agent_request

    def then_replaced(*args, **kwargs):
        caller = authenticate(*args, **kwargs)
        AgentIdentity.objects.filter(pk=identity.pk).update(public_key_sha256="0" * 64)
        return caller

    monkeypatch.setattr(authentication, "authenticate_agent_request", then_replaced)
    response = send(method, path, key, identity.agent_uid, body)
    assert response.status_code == 401, response.content
