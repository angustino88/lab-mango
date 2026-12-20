"""Security headers on API responses (response standard SEC-9)."""

from django.http import HttpResponse, JsonResponse
from django.test import RequestFactory, override_settings

from core.common.api.middleware import (
    API_CONTENT_SECURITY_POLICY,
    API_REFERRER_POLICY,
    ApiSecurityHeadersMiddleware,
)

factory = RequestFactory()


def _run(path, response):
    return ApiSecurityHeadersMiddleware(lambda request: response)(factory.get(path))


def test_api_json_response_gets_csp_and_referrer_policy():
    response = _run("/api/labs/equipment/1", JsonResponse({"data": {"id": 1}}))
    assert response["Content-Security-Policy"] == API_CONTENT_SECURITY_POLICY
    assert response["Referrer-Policy"] == API_REFERRER_POLICY


def test_api_error_response_gets_the_headers_too():
    response = _run("/agent/heartbeat", JsonResponse({"error": {}}, status=401))
    assert response["Content-Security-Policy"] == API_CONTENT_SECURITY_POLICY
    assert response["Referrer-Policy"] == API_REFERRER_POLICY


def test_html_page_on_an_api_path_keeps_working():
    response = _run("/api/schema/swagger-ui", HttpResponse("<html></html>", content_type="text/html; charset=utf-8"))
    assert "Content-Security-Policy" not in response
    assert response["Referrer-Policy"] == API_REFERRER_POLICY


def test_a_view_that_sets_its_own_policy_keeps_it():
    own = JsonResponse({"data": {}}, headers={"Content-Security-Policy": "default-src 'self'"})
    response = _run("/api/labs/rooms", own)
    assert response["Content-Security-Policy"] == "default-src 'self'"


def test_non_api_paths_are_untouched():
    response = _run("/admin/", HttpResponse("ok"))
    assert "Content-Security-Policy" not in response
    assert "Referrer-Policy" not in response


@override_settings(SECURE_REFERRER_POLICY="same-origin")
def test_api_value_wins_over_djangos_default_referrer_policy(client):
    response = client.get("/api/zz-no-such-route")
    assert response["Referrer-Policy"] == API_REFERRER_POLICY
    assert response["Content-Security-Policy"] == API_CONTENT_SECURITY_POLICY
