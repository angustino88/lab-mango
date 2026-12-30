"""Fixtures of software jobs: a configured repository, an operator and ready computers."""

from __future__ import annotations

import uuid

import pytest

from core.agents.features.commands.tests.conftest import (  # noqa: F401 - shared fixtures
    _clear_cache,
    agent,
    bench,
    booking_in_progress,
    make_agent,
    operator,
    operator_client,
    signing_key,
)
from core.agents.features.software.tests.conftest import (  # noqa: F401 - shared fixtures
    api_key_client,
    catalog,
    ready_agent,
    repository,
    set_software,
)

BATCHES = "/api/software-batches"
JOBS = "/api/software-jobs"


@pytest.fixture
def other_agent(db):
    identity, key = make_agent()
    set_software(identity, [("chocolatey", "2.5.1"), ("7zip", "9.0.0")])
    return identity, key


def install(name="7zip", version="23.1.0"):
    return {"action": "install_software", "package_name": name, "version": version}


def remove(name="7zip"):
    return {"action": "remove_software", "package_name": name}


def post_batch(client, agents, changes, *, key=None, **extra):
    body = {"agent_ids": [item.pk for item in agents], "changes": changes, **extra}
    return client.post(BATCHES, body, format="json", HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()))
