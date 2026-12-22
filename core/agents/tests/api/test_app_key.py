"""PUT /agent/app-key: the desktop app's own key reports, but never touches commands."""

from __future__ import annotations

import json
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.db import IntegrityError, transaction
from rest_framework.test import APIClient

from core.agents.application import issue_grant_for_agent
from core.agents.models import AgentIdentity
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
    issue_grant_for_agent(identity.pk, 10, actor=actor)
    assert send("POST", "/agent/heartbeat", app_key, identity.agent_uid, {}).status_code == 401
    identity.refresh_from_db()
    identity.activate(public_key="p", public_key_sha256="d", key_storage="software", agent_version="1")
    assert (identity.app_public_key, identity.app_public_key_sha256) == ("", "")
