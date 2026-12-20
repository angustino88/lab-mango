"""Production HTTPS redirect: everything is redirected except the routing sync API (/internal/)."""

import os
import runpy
from pathlib import Path
from unittest.mock import patch

import pytest
from django.http import HttpResponse
from django.middleware.security import SecurityMiddleware
from django.test import RequestFactory, override_settings

from config.settings import base

REQUIRED_ENVIRONMENT = {
    "DJANGO_READ_DOT_ENV_FILE": "False",
    "DJANGO_SECRET_KEY": "synthetic-production-settings-test-key",
    "DATABASE_URL": "postgres://localhost/synthetic_ssl_redirect_tests",
    "PROD_DATABASE_URL": "postgres://localhost/synthetic_ssl_redirect_tests",
    "CELERY_BROKER_URL": "memory://",
    "REDIS_URL": "redis://localhost:6379/1",
}


def _production_settings() -> dict:
    production = Path(base.__file__).with_name("production.py")
    with patch.dict(os.environ, REQUIRED_ENVIRONMENT, clear=True):
        return runpy.run_path(str(production), run_name="config.settings._ssl_redirect_test")


@pytest.mark.parametrize(
    ("path", "forwarded_proto", "redirected"),
    [
        ("/internal/info", None, False),  # router sync call over http, no X-Forwarded-Proto
        ("/internal/changes", "http", False),
        ("/api/csrf-token", None, True),
        ("/api/csrf-token", "https", False),
        ("/internalx/", None, True),  # only the internal/ prefix is exempt
        ("/admin/internal/", None, True),
    ],
)
def test_production_redirects_http_except_the_routing_sync_api(path, forwarded_proto, redirected):
    configured = _production_settings()
    assert configured["SECURE_SSL_REDIRECT"] is True
    assert "SECURE_REDIRECT_EXEMPT" in configured, "production must exempt the routing sync API from the redirect"

    headers = {"HTTP_HOST": "host.docker.internal:9001"}
    if forwarded_proto:
        headers["HTTP_X_FORWARDED_PROTO"] = forwarded_proto
    with override_settings(
        SECURE_SSL_REDIRECT=configured["SECURE_SSL_REDIRECT"],
        SECURE_REDIRECT_EXEMPT=configured["SECURE_REDIRECT_EXEMPT"],
        SECURE_PROXY_SSL_HEADER=configured["SECURE_PROXY_SSL_HEADER"],
        ALLOWED_HOSTS=["host.docker.internal"],
    ):
        request = RequestFactory().get(path, **headers)
        response = SecurityMiddleware(lambda r: HttpResponse("ok"))(request)

    if redirected:
        assert response.status_code == 301
        assert response["Location"] == f"https://host.docker.internal:9001{path}"
    else:
        assert response.status_code == 200
