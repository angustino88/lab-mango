"""How an agent learns about commands: /agent/info, enrollment, and the scheduled reconciliation."""

import hashlib
import uuid

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.conf import settings
from rest_framework.test import APIClient

from config.celery_app import app
from core.agents.application import ENROLLMENT_CONTEXT, create_enrollment_grant
from core.agents.contracts import CreateEnrollmentGrantInput
from core.agents.features.commands import signing
from core.agents.tests.signing import b64url
from tests.factories import create_computing_equipment

from .conftest import make_user


def info():
    return APIClient().get("/agent/info").json()["data"]


@pytest.mark.django_db
def test_info_advertises_commands_only_when_configured(settings):
    assert "commands_v1" not in info()["capabilities"]
    assert "commands_claim" not in info()["endpoints"]


@pytest.mark.django_db
def test_info_lists_the_command_endpoints(signing_key):
    data = info()
    assert "commands_v1" in data["capabilities"]
    assert data["endpoints"]["commands_claim"] == "/agent/commands/actions/claim"
    assert data["endpoints"]["command_report"] == "/agent/commands/{command_id}/actions/report"
    assert data["endpoints"]["command_keys"] == "/agent/command-keys"


@pytest.mark.django_db
def test_enrollment_returns_the_command_verify_keys(signing_key):
    equipment = create_computing_equipment(sku=f"CMD-ENR-{uuid.uuid4().hex[:8]}", name="Enrolling host")
    issued = create_enrollment_grant(
        CreateEnrollmentGrantInput(equipment_uid=equipment.uid, ttl_minutes=10), actor=make_user("cmd-enroller")
    )
    device_key = Ed25519PrivateKey.generate()
    der = device_key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    proof = b"\0".join(
        (
            ENROLLMENT_CONTEXT,
            settings.BACKEND_ID.encode("ascii"),
            str(issued.agent_uid).encode("ascii"),
            hashlib.sha256(issued.grant.encode()).hexdigest().encode("ascii"),
            der,
        )
    )
    response = APIClient().post(
        "/agent/enrollments",
        {
            "grant": issued.grant,
            "public_key": b64url(der),
            "key_storage": "software",
            "fingerprint": "",
            "agent_version": "1.0.0",
            "proof": b64url(device_key.sign(proof)),
        },
        format="json",
    )

    assert response.status_code == 201
    assert response.json()["data"]["command_verify_keys"] == [
        {"key_id": "cmd-test-1", "public_key": signing.public_key_text(signing_key.public_key())}
    ]


def test_reconciliation_is_scheduled_every_minute_and_tasks_are_registered():
    assert settings.CELERY_BEAT_SCHEDULE["agent-command-reconciliation"] == {
        "task": "agents.commands.reconcile",
        "schedule": 60.0,
    }
    app.loader.import_default_modules()
    assert {"agents.commands.reconcile", "agents.commands.sign"} <= set(app.tasks)


def test_signing_runs_on_its_own_queue():
    assert settings.AGENT_COMMAND_SIGNER_QUEUE == "agent_command_signer"
