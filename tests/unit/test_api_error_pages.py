"""Errors that never reach a DRF view still use the API envelope (ERR-1, ERR-8) and carry X-Request-ID (OBS-1)."""

import json
import re

import pytest
from django.test import RequestFactory, override_settings

from core.common.api import error_views

REQUEST_ID = "0123456789abcdef0123456789abcdef"
HEX_32 = re.compile(r"^[0-9a-f]{32}$")


def _assert_envelope(response, status_code: int, code: str) -> None:
    assert response.status_code == status_code
    assert response["Content-Type"].startswith("application/json")
    body = json.loads(response.content)
    assert set(body) == {"error"}
    assert body["error"]["code"] == code
    assert body["error"]["details"] == []
    assert body["error"]["request_id"] == response["X-Request-ID"]
    assert HEX_32.fullmatch(response["X-Request-ID"])


@pytest.mark.parametrize(
    "path",
    [
        "/api/labs/no-such-route",
        "/api/labs/equipment/not-a-number",  # the <int:pk> converter rejects it before any view runs
        "/api/labs/equipment/12/actions/no-such-action",
    ],
)
def test_unknown_api_route_answers_with_the_error_envelope(client, path):
    response = client.get(path, headers={"X-Request-ID": REQUEST_ID})

    _assert_envelope(response, 404, "not_found")
    assert response["X-Request-ID"] == REQUEST_ID


def test_unknown_agent_route_answers_with_the_error_envelope(client):
    _assert_envelope(client.get("/agent/no-such-route"), 404, "not_found")


def test_non_api_route_keeps_the_html_page(client):
    response = client.get("/no-such-page")

    assert response.status_code == 404
    assert response["Content-Type"].startswith("text/html")
    assert HEX_32.fullmatch(response["X-Request-ID"])  # the middleware still tags every response


@pytest.mark.django_db
def test_successful_api_response_carries_a_request_id(client):
    response = client.get("/health/live")

    assert response.status_code == 200
    assert HEX_32.fullmatch(response["X-Request-ID"])


def test_client_request_id_is_honored_on_success(client):
    response = client.get("/health/live", headers={"X-Request-ID": REQUEST_ID})

    assert response["X-Request-ID"] == REQUEST_ID


@pytest.mark.parametrize(
    ("handler", "status_code", "code"),
    [
        (error_views.bad_request, 400, "malformed_request"),
        (error_views.permission_denied, 403, "permission_denied"),
        (error_views.page_not_found, 404, "not_found"),
    ],
)
def test_api_handlers_render_the_envelope(handler, status_code, code):
    request = RequestFactory().get("/api/labs/equipment", HTTP_X_REQUEST_ID=REQUEST_ID)

    response = handler(request, exception=Exception("detail that must not leak"))

    _assert_envelope(response, status_code, code)
    assert b"must not leak" not in response.content


def test_server_error_handler_renders_the_envelope_without_detail():
    request = RequestFactory().get("/api/labs/equipment", HTTP_X_REQUEST_ID=REQUEST_ID)

    response = error_views.server_error(request)

    _assert_envelope(response, 500, "internal_error")
    assert response["Cache-Control"] == "no-store"


@override_settings(DEBUG_PROPAGATE_EXCEPTIONS=False)
def test_server_error_handler_keeps_html_outside_the_api():
    request = RequestFactory().get("/users/somebody")

    response = error_views.server_error(request)

    assert response.status_code == 500
    assert response["Content-Type"].startswith("text/html")


def test_cors_exposes_the_request_id_header(settings):
    assert "X-Request-ID" in settings.CORS_EXPOSE_HEADERS
