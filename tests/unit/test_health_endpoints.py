"""Liveness and readiness probes: OBS-4 (docs/api/response-standard.md) and golden example Q."""

from contextlib import contextmanager
from unittest import mock

import pytest
from django.db import OperationalError

REQUEST_ID = "0123456789abcdef0123456789abcdef"


@contextmanager
def database_down():
    """Make the readiness query fail the way a refused connection or a pool timeout does."""
    failing = mock.MagicMock()
    failing.cursor.side_effect = OperationalError('connection to server at "db.internal" (10.0.0.5) failed')
    with mock.patch("config.features.health.views.connection", failing):
        yield


def test_live_answers_without_database_or_authentication(client):
    # No django_db mark: any database access here fails the test.
    response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"data": {"status": {"value": "live", "label": "Live"}}}
    assert "no-cache" in response["Cache-Control"]


def test_live_stays_up_while_database_is_down(client):
    with database_down():
        response = client.get("/health/live")

    assert response.status_code == 200


@pytest.mark.django_db
def test_ready_when_database_answers(client):
    response = client.get("/health/ready", headers={"X-Request-ID": REQUEST_ID})

    assert response.status_code == 200
    assert response.json() == {"data": {"status": {"value": "ready", "label": "Ready"}}}
    assert response["X-Request-ID"] == REQUEST_ID
    assert "no-cache" in response["Cache-Control"]


def test_ready_is_503_with_standard_envelope_and_no_internals_when_database_is_down(client):
    with database_down():
        response = client.get("/health/ready", headers={"X-Request-ID": REQUEST_ID})

    assert response.status_code == 503
    assert response["Retry-After"] == "60"
    assert response["X-Request-ID"] == REQUEST_ID
    assert response.json() == {
        "error": {
            "code": "service_unavailable",
            "message": "The service is temporarily unavailable.",
            "details": [],
            "request_id": REQUEST_ID,
        }
    }
    assert b"db.internal" not in response.content
    assert b"10.0.0.5" not in response.content


@pytest.mark.django_db
def test_ready_does_not_depend_on_cache():
    """Redis down must not take instances out of service: the API degrades instead (redis outage proposal)."""
    from django.test import Client

    with mock.patch("django.core.cache.cache.get", side_effect=ConnectionError("redis down")):
        response = Client().get("/health/ready")

    assert response.status_code == 200


@pytest.mark.parametrize("path", ["/health/live", "/health/ready"])
def test_probes_accept_only_safe_methods(client, path):
    assert client.post(path).status_code == 405


@pytest.mark.django_db
def test_head_is_allowed_for_probes(client):
    assert client.head("/health/ready").status_code == 200


@pytest.mark.django_db
def test_legacy_ready_keeps_plain_ok_body(client):
    response = client.get("/ready")

    assert response.status_code == 200
    assert response.content == b"OK"


def test_legacy_ready_is_503_when_database_is_down(client):
    with database_down():
        response = client.get("/ready")

    assert response.status_code == 503
    assert response["Retry-After"] == "60"
    assert b"db.internal" not in response.content


def test_healthz_is_unchanged_and_checks_no_dependency(client):
    with database_down():
        response = client.get("/healthz")

    assert response.status_code == 200
    assert response.content == b"OK"
