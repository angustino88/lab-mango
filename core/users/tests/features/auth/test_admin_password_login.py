"""Opt-in admin password sign-in in production (``ADMIN_PASSWORD_LOGIN``)."""

import importlib
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.test import Client
from django.urls import get_resolver, reverse

from core.common.api.throttling import AtomicRateThrottle
from core.users.checks import check_entra_configuration
from core.users.models import User

ENTRA_BACKEND = "core.users.backends.EntraSessionBackend"
MODEL_BACKEND = "django.contrib.auth.backends.ModelBackend"
ENTRA_JWT = ("core.users.features.auth.authentication.EntraJWTAuthentication",)
PASSWORD = "synthetic-admin-password"


@pytest.fixture(autouse=True)
def urls_loaded_before_settings_change():
    """Load the URLconf with non-production settings first: auth routes are chosen once, at import."""
    get_resolver().url_patterns


@pytest.fixture(autouse=True)
def reset_throttles():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def production_auth(settings):
    """Production authentication settings, with the admin password sign-in turned on."""
    settings.ENTRA_SSO_ONLY = True
    settings.ADMIN_PASSWORD_LOGIN = True
    settings.AUTHENTICATION_BACKENDS = [ENTRA_BACKEND, MODEL_BACKEND]
    settings.ENTRA_FRONTEND_LOGIN_URL = "/"
    return settings


def post_login(username, password):
    client = Client()
    response = client.post(reverse("admin-login"), {"username": username, "password": password})
    return client, response


@pytest.mark.parametrize(
    "flag,backends,valid",
    [
        (False, [ENTRA_BACKEND], True),
        (False, [ENTRA_BACKEND, MODEL_BACKEND], False),
        (True, [ENTRA_BACKEND, MODEL_BACKEND], True),
        (True, [ENTRA_BACKEND], False),
        (True, [MODEL_BACKEND], False),
        (True, [ENTRA_BACKEND, MODEL_BACKEND, "allauth.account.auth_backends.AuthenticationBackend"], False),
    ],
)
def test_e005_allows_model_backend_only_with_the_flag(settings, flag, backends, valid):
    settings.ENTRA_SSO_ONLY = True
    settings.ADMIN_PASSWORD_LOGIN = flag
    settings.AUTHENTICATION_BACKENDS = backends
    settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK, "DEFAULT_AUTHENTICATION_CLASSES": ENTRA_JWT}

    ids = {error.id for error in check_entra_configuration(None)}

    assert ("users.E005" not in ids) is valid


def test_base_settings_keep_the_flag_off():
    from config.settings import base

    assert base.ADMIN_PASSWORD_LOGIN is False


@pytest.mark.parametrize(
    "value,flag,backends",
    [
        (None, False, [ENTRA_BACKEND]),
        ("false", False, [ENTRA_BACKEND]),
        ("true", True, [ENTRA_BACKEND, MODEL_BACKEND]),
    ],
)
def test_production_settings_read_the_flag_from_the_environment(monkeypatch, value, flag, backends):
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/1")
    if value is None:
        monkeypatch.delenv("ADMIN_PASSWORD_LOGIN", raising=False)
    else:
        monkeypatch.setenv("ADMIN_PASSWORD_LOGIN", value)

    production = importlib.reload(importlib.import_module("config.settings.production"))

    assert production.ADMIN_PASSWORD_LOGIN is flag
    assert production.AUTHENTICATION_BACKENDS == backends


def test_production_redirects_to_entra_while_the_flag_is_off(settings):
    settings.ENTRA_SSO_ONLY = True
    settings.ADMIN_PASSWORD_LOGIN = False
    settings.ENTRA_FRONTEND_LOGIN_URL = "/sign-in"

    response = Client().get(reverse("admin-login"))

    assert response.status_code == 302
    assert response["Location"] == "/sign-in"


@pytest.mark.django_db
def test_flag_on_shows_the_form(production_auth):
    response = Client().get(reverse("admin-login"))

    assert response.status_code == 200


@pytest.mark.django_db
def test_staff_signs_in_with_the_database_password_and_ldap_is_not_used(production_auth):
    user = User.objects.create_user(username="synthetic-staff", password=PASSWORD, is_staff=True)

    with patch("core.users.features.auth.admin_login.api.ldap_auth") as ldap:
        client, response = post_login("synthetic-staff", PASSWORD)

    ldap.assert_not_called()
    assert response.status_code == 302
    assert response["Location"] == reverse("admin:index")
    assert client.session["_auth_user_id"] == str(user.pk)
    assert client.session["_auth_user_backend"] == MODEL_BACKEND


@pytest.mark.django_db
@pytest.mark.parametrize(
    "username,password,is_staff,is_active",
    [
        ("synthetic-staff", "wrong-password", True, True),
        ("synthetic-staff", PASSWORD, False, True),
        ("synthetic-staff", PASSWORD, True, False),
        ("someone-else", PASSWORD, True, True),
    ],
)
def test_wrong_password_non_staff_inactive_or_unknown_user_is_refused(
    production_auth, username, password, is_staff, is_active
):
    User.objects.create_user(username="synthetic-staff", password=PASSWORD, is_staff=is_staff, is_active=is_active)

    client, response = post_login(username, password)

    assert response.status_code == 200
    assert "Incorrect username or password." in response.content.decode()
    assert "_auth_user_id" not in client.session


@pytest.mark.django_db
def test_unusable_password_is_refused(production_auth):
    User.objects.create_user(username="synthetic-staff", password=None, is_staff=True)

    client, response = post_login("synthetic-staff", "")

    assert response.status_code == 200
    assert "_auth_user_id" not in client.session


@pytest.mark.django_db
def test_password_tries_are_throttled_per_username(production_auth, monkeypatch):
    monkeypatch.setitem(AtomicRateThrottle.THROTTLE_RATES, "auth_login", "2/min")
    User.objects.create_user(username="synthetic-staff", password=PASSWORD, is_staff=True)

    for _ in range(2):
        post_login("synthetic-staff", "wrong-password")
    client, response = post_login("synthetic-staff", PASSWORD)

    assert response.status_code == 429
    assert "Too many sign-in attempts." in response.content.decode()
    assert "_auth_user_id" not in client.session


@pytest.mark.django_db
def test_non_production_still_uses_ldap(settings):
    settings.ENTRA_SSO_ONLY = False
    user = User.objects.create_user(username="synthetic-staff", password=PASSWORD, is_staff=True)

    with patch("core.users.features.auth.admin_login.api.ldap_auth", return_value=user) as ldap:
        _, response = post_login("Synthetic-Staff", "any")

    ldap.assert_called_once_with(username="synthetic-staff", password="any")
    assert response.status_code == 302
