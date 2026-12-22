"""Fixtures for agent command tests: a configured signing key, an operator, an active agent on a bench."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from core.agents.features.commands import signing
from core.agents.models import AgentIdentity
from core.agents.tests.signing import b64url
from core.labs.models import BookingStatus, EquipmentAssignment
from tests.factories import BenchBookingFactory, BenchFactory, create_computing_equipment, grant_labs_role


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def signing_key(settings, tmp_path):
    """Turn the feature on with a fresh command key; returns the private key so tests can check signatures."""
    key = Ed25519PrivateKey.generate()
    path = tmp_path / "command-key.pem"
    path.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    settings.AGENT_COMMAND_KEY_ID = "cmd-test-1"
    settings.AGENT_COMMAND_VERIFY_KEYS = f"cmd-test-1={signing.public_key_text(key.public_key())}"
    settings.AGENT_COMMAND_SIGNING_KEY_PATH = str(path)
    settings.AGENT_COMMAND_IS_SIGNER = True  # eager Celery signs in the test process
    return key


def make_user(username: str, role: str | None = None):
    user = get_user_model().objects.create_user(username=username, password="unused", display_name=username.title())
    return grant_labs_role(user, role) if role else user


def client_for(user) -> APIClient:
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def operator(db):
    return make_user("cmd-operator", "coord")


@pytest.fixture
def operator_client(operator):
    return client_for(operator)


@pytest.fixture
def bench(db):
    return BenchFactory()


def make_agent(bench=None, state=AgentIdentity.State.ACTIVE):
    """An agent identity on a new computer (placed on ``bench`` when given) and its device private key."""
    equipment = create_computing_equipment(sku=f"CMD-PC-{uuid.uuid4().hex[:8]}", name="Command host")
    if bench is not None:
        EquipmentAssignment.objects.create(
            bench=bench, equipment=equipment, position=0, assigned_at=timezone.now() - timedelta(days=1)
        )
    device_key = Ed25519PrivateKey.generate()
    der = device_key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    identity = AgentIdentity.objects.create(
        equipment=equipment,
        state=state,
        public_key=b64url(der),
        public_key_sha256=uuid.uuid4().hex,
        key_algorithm=AgentIdentity.KeyAlgorithm.ED25519,
        enrolled_at=timezone.now(),
    )
    return identity, device_key


@pytest.fixture
def agent(bench):
    return make_agent(bench)


@pytest.fixture
def booking_in_progress(bench):
    holder = make_user("booking-holder")
    now = timezone.now()
    return BenchBookingFactory(
        bench=bench,
        starts_at=now - timedelta(hours=1),
        ends_at=now + timedelta(hours=1),
        status=BookingStatus.IN_PROGRESS,
        requester=holder,
    )
