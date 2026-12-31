"""Fixtures: a configured repository, a filled catalog, and an agent that is ready to install."""

from __future__ import annotations

import pytest
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_api_key.models import APIKey

from core.agents.features.commands.tests.conftest import (  # noqa: F401 - shared fixtures
    _clear_cache,
    agent,
    bench,
    booking_in_progress,
    operator,
    operator_client,
    signing_key,
)
from core.agents.features.software.application import sync_catalog
from core.agents.models import AgentIdentity, AgentSoftware

from .feed import FEED_URL, entry

SERVER_TOKEN = "server-token-only-for-tests"
COMPUTER_TOKEN = "computer-token-only-for-tests"


@pytest.fixture
def repository(settings):
    settings.SOFTWARE_ARTIFACTORY_URL = FEED_URL
    settings.SOFTWARE_ARTIFACTORY_TOKEN = SERVER_TOKEN
    settings.SOFTWARE_ARTIFACTORY_USER = ""
    settings.SOFTWARE_ARTIFACTORY_COMPUTER_TOKEN = COMPUTER_TOKEN
    settings.SOFTWARE_ARTIFACTORY_COMPUTER_USER = ""


@pytest.fixture
def catalog(db, repository):
    result = sync_catalog(
        read_entries=lambda: [
            entry("7zip", "9.0.0"),
            entry("7zip", "23.1.0"),
            entry("7zip", "24.0.0-beta1"),
            entry("scope", "2.0", dependencies=[("driver", "[1.0,2.0)"), ("chocolatey", "1.0")]),
            entry("driver", "1.0.0"),
            entry("driver", "1.10.0"),
            entry("driver", "1.9.0"),
            entry("driver", "2.0.0"),
            entry("labmango", "2.8.0"),
        ]
    )
    assert result.error_code == ""


@pytest.fixture
def api_key_client(settings, db):
    """An API key with every right a key can have."""
    settings.API_KEY_ACCESS_ENABLED = True
    settings.API_KEY_WRITE_ACCESS_ENABLED = True
    _, key = APIKey.objects.create_key(name="software test")
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Api-Key {key}")
    return client


def set_software(identity, packages=(), *, not_ready_reason=""):
    """The agent has just been seen and reported this."""
    AgentIdentity.objects.filter(pk=identity.pk).update(
        last_seen_at=timezone.now(), service_last_seen_at=timezone.now()
    )
    AgentSoftware.objects.update_or_create(
        agent=identity,
        defaults={
            "packages": [{"name": name, "version": version} for name, version in packages],
            "chocolatey_version": "2.5.1",
            "not_ready_reason": not_ready_reason,
            "reported_at": timezone.now(),
        },
    )


@pytest.fixture
def ready_agent(agent):  # noqa: F811
    set_software(agent[0], [("chocolatey", "2.5.1")])
    return agent
