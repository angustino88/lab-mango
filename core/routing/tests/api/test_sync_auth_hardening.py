"""Routing sync authentication hardening: signing keys (AUTH-14), claims (AUTH-12), failure budget (AUTH-9)."""

import hashlib
import logging
from types import SimpleNamespace
from unittest.mock import Mock, patch

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from django.core.management import call_command
from django.core.management.base import SystemCheckError
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from core.routing import checks
from core.routing.api import authentication
from core.routing.api.authentication import SigningKeyStore, jwks_refresh_suppressed

VALID_STATIC_TOKEN = "test-sync-token-256bits-long-valid-base64url"
TENANT = "0ae51e19-07c8-4e4b-bb6d-648ee58410f4"
AUDIENCE = "api://labmango-dept_a"


@pytest.fixture(scope="module")
def private_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _key(kid, private_key=None):
    public = private_key.public_key() if private_key else None
    return SimpleNamespace(key_id=kid, key=public)


def _token(private_key, *, kid="kid-1", **overrides):
    now = int(timezone.now().timestamp())
    payload = {
        "iss": f"https://login.microsoftonline.com/{TENANT}/v2.0",
        "aud": AUDIENCE,
        "exp": now + 3600,
        "nbf": now - 10,
        "idtyp": "app",
        "roles": ["Routing.Sync.Read"],
    }
    payload.update(overrides)
    payload = {k: v for k, v in payload.items() if v is not None}
    return jwt.encode(payload, private_key, algorithm="RS256", headers={"kid": kid})


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def _store(fetch):
    store = SigningKeyStore("https://login.microsoftonline.com/x/discovery/v2.0/keys")
    store._client = Mock(get_signing_keys=Mock(side_effect=fetch))
    store._clock = FakeClock()
    return store


# --- Signing-key store (AUTH-14, L2, M2) ---------------------------------------------------------------


def test_store_uses_a_short_fetch_timeout():
    store = SigningKeyStore("https://login.microsoftonline.com/x/discovery/v2.0/keys")
    assert store._client.timeout == authentication.JWKS_TIMEOUT_S <= 5


def test_known_key_is_served_from_memory_and_survives_an_outage(private_key):
    responses = [[_key("kid-1", private_key)], jwt.PyJWKClientConnectionError("down")]
    store = _store(responses)
    token = _token(private_key)

    assert store.get_signing_key_from_jwt(token).key_id == "kid-1"
    assert store.get_signing_key_from_jwt(token).key_id == "kid-1"
    assert store._client.get_signing_keys.call_count == 1

    # Past the maximum age the refresh fails; the cached key keeps working.
    store._clock.now += authentication.JWKS_MAX_AGE_S + 1
    assert store.get_signing_key_from_jwt(token).key_id == "kid-1"
    assert store._client.get_signing_keys.call_count == 2


def test_withdrawn_key_is_dropped_on_refresh(private_key):
    store = _store([[_key("kid-1", private_key)], [_key("kid-2", private_key)]])
    store.get_signing_key_from_jwt(_token(private_key))

    store._clock.now += authentication.JWKS_MAX_AGE_S + 1
    with pytest.raises(jwt.PyJWKClientError):
        store.get_signing_key_from_jwt(_token(private_key))
    assert store.get_signing_key_from_jwt(_token(private_key, kid="kid-2")).key_id == "kid-2"


def test_unknown_kid_refreshes_at_most_once_a_minute(private_key):
    store = _store(lambda: [_key("kid-1", private_key)])
    store.get_signing_key_from_jwt(_token(private_key))
    store._clock.now += authentication.JWKS_UNKNOWN_KID_REFRESH_S

    for index in range(5):
        with pytest.raises(jwt.PyJWKClientError):
            store.get_signing_key_from_jwt(_token(private_key, kid=f"random-{index}"))
    assert store._client.get_signing_keys.call_count == 2

    store._clock.now += authentication.JWKS_UNKNOWN_KID_REFRESH_S
    with pytest.raises(jwt.PyJWKClientError):
        store.get_signing_key_from_jwt(_token(private_key, kid="random-again"))
    assert store._client.get_signing_keys.call_count == 3


def test_cold_store_with_entra_down_is_unavailable_and_retries_slowly(private_key):
    store = _store(jwt.PyJWKClientConnectionError("down"))
    for _ in range(3):
        with pytest.raises(jwt.PyJWKClientConnectionError):
            store.get_signing_key_from_jwt(_token(private_key))
    assert store._client.get_signing_keys.call_count == 1

    store._clock.now += authentication.JWKS_COLD_RETRY_S
    with pytest.raises(jwt.PyJWKClientConnectionError):
        store.get_signing_key_from_jwt(_token(private_key))
    assert store._client.get_signing_keys.call_count == 2


@pytest.mark.parametrize("kid", [None, "", "x" * 129, "bad kid", "kid<script>"])
def test_unusable_kid_is_rejected_without_a_fetch(private_key, kid):
    store = _store(lambda: [_key("kid-1", private_key)])
    headers = {} if kid is None else {"kid": kid}
    token = jwt.encode({"a": 1}, private_key, algorithm="RS256", headers=headers)
    if kid is None:
        # PyJWT always writes "kid" only when given; make sure the header really has none.
        assert "kid" not in jwt.get_unverified_header(token)
    with pytest.raises(jwt.PyJWKClientError):
        store.get_signing_key_from_jwt(token)
    store._client.get_signing_keys.assert_not_called()


def test_suppressed_refresh_never_fetches_for_unknown_kid(private_key):
    store = _store(lambda: [_key("kid-1", private_key)])
    store.get_signing_key_from_jwt(_token(private_key))
    store._clock.now += 10 * authentication.JWKS_UNKNOWN_KID_REFRESH_S
    with jwks_refresh_suppressed():
        with pytest.raises(jwt.PyJWKClientError):
            store.get_signing_key_from_jwt(_token(private_key, kid="unknown"))
    assert store._client.get_signing_keys.call_count == 1


# --- Token claims (AUTH-12, L1) --------------------------------------------------------------------------


@pytest.fixture
def entra(private_key):
    client = Mock()
    client.get_signing_key_from_jwt.return_value = SimpleNamespace(key=private_key.public_key())
    with (
        override_settings(ROUTING_SYNC_AUDIENCE=AUDIENCE, ROUTING_SYNC_ENTRA_TENANT_IDS=[TENANT]),
        patch("core.routing.api.authentication._get_jwks_client", return_value=client),
    ):
        yield client


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({}, 200),
        ({"exp": None}, 401),
        ({"nbf": None}, 401),
        ({"roles": "xRouting.Sync.Readx"}, 403),
        ({"roles": "Routing.Sync.Read"}, 403),
        ({"idtyp": "user"}, 403),
    ],
    ids=["valid", "no-exp", "no-nbf", "roles-substring", "roles-string", "user-idtyp"],
)
def test_token_claims(entra, private_key, overrides, expected):
    resp = APIClient().get("/internal/info", HTTP_AUTHORIZATION=f"Bearer {_token(private_key, **overrides)}")
    assert resp.status_code == expected


@pytest.mark.django_db
def test_oversized_token_is_rejected_before_parsing(entra):
    resp = APIClient().get("/internal/info", HTTP_AUTHORIZATION="Bearer " + "a" * 20_000)
    assert resp.status_code == 401
    entra.get_signing_key_from_jwt.assert_not_called()


# --- Failure budget and audit (AUTH-9, M3) ---------------------------------------------------------------


@pytest.mark.django_db
def test_failures_are_logged_without_the_credential_and_then_rate_limited(caplog):
    client = APIClient()
    secret = "not-the-right-token-but-still-secret"
    with patch("core.routing.api.auth_failures._rate", return_value=(3, 60)), caplog.at_level(logging.WARNING):
        statuses = [client.get("/internal/info", HTTP_AUTHORIZATION=f"Bearer {secret}").status_code for _ in range(5)]
        limited = client.get("/internal/info", HTTP_AUTHORIZATION=f"Bearer {secret}")
        # A valid credential is never locked out, even from an address over its budget.
        ok = client.get("/internal/info", HTTP_AUTHORIZATION=f"Bearer {VALID_STATIC_TOKEN}")

    assert statuses == [401, 401, 401, 429, 429]
    assert limited.data["error"]["code"] == "rate_limited"
    assert 1 <= int(limited["Retry-After"]) <= 60
    assert ok.status_code == 200

    records = [r for r in caplog.records if r.getMessage() == "Routing sync authentication failed."]
    assert len(records) == 4  # three within the budget and the first one past it
    assert {r.reason for r in records} == {"invalid_token"}
    assert all(r.request_id and r.client_ip for r in records)
    assert secret not in caplog.text


@pytest.mark.django_db
def test_missing_credential_is_counted(caplog):
    with caplog.at_level(logging.WARNING):
        resp = APIClient().get("/internal/info")
    assert resp.status_code == 401
    assert resp["WWW-Authenticate"] == "Bearer"
    assert any(getattr(r, "reason", None) == "missing_credential" for r in caplog.records)


@pytest.mark.django_db
def test_over_budget_caller_cannot_trigger_a_key_fetch(entra, private_key):
    with patch("core.routing.api.authentication.sync_auth_failures.exceeded", return_value=True):
        with patch("core.routing.api.authentication.jwks_refresh_suppressed") as suppressed:
            APIClient().get("/internal/info", HTTP_AUTHORIZATION=f"Bearer {_token(private_key)}")
    suppressed.assert_called_once()


# --- Start-up checks (M4) ----------------------------------------------------------------------------------


def _ids(errors):
    return sorted(e.id for e in errors)


def test_static_hash_checks():
    good = hashlib.sha256(b"t").hexdigest()
    other = hashlib.sha256(b"u").hexdigest()
    with override_settings(ROUTING_SYNC_STATIC_TOKEN_HASHES=[good, other]):
        assert checks.check_routing_sync_static_tokens(None) == []
    with override_settings(ROUTING_SYNC_STATIC_TOKEN_HASHES=[good.upper()]):
        assert _ids(checks.check_routing_sync_static_tokens(None)) == ["routing.E001"]
    with override_settings(ROUTING_SYNC_STATIC_TOKEN_HASHES=["the-raw-token"]):
        assert _ids(checks.check_routing_sync_static_tokens(None)) == ["routing.E001"]
    third = hashlib.sha256(b"v").hexdigest()
    with override_settings(ROUTING_SYNC_STATIC_TOKEN_HASHES=[good, other, third]):
        assert _ids(checks.check_routing_sync_static_tokens(None)) == ["routing.E002"]
    with override_settings(ROUTING_SYNC_STATIC_TOKEN_HASHES=[good, good]):
        assert _ids(checks.check_routing_sync_static_tokens(None)) == ["routing.E003"]


def test_entra_checks_apply_only_with_sso_only():
    with override_settings(ENTRA_SSO_ONLY=False, ROUTING_SYNC_ENTRA_TENANT_IDS=["nope"]):
        assert checks.check_routing_sync_entra(None) == []


def test_entra_checks():
    good = {
        "ENTRA_SSO_ONLY": True,
        "BACKEND_ID": "dept_a",
        "ROUTING_SYNC_ENTRA_TENANT_IDS": [TENANT],
        "ROUTING_SYNC_JWKS_URL": f"https://login.microsoftonline.com/{TENANT}/discovery/v2.0/keys",
        "ROUTING_SYNC_AUDIENCE": AUDIENCE,
        "ROUTING_SYNC_REQUIRED_ROLE": "Routing.Sync.Read",
    }
    with override_settings(**good):
        assert checks.check_routing_sync_entra(None) == []
    cases = [
        ({"ROUTING_SYNC_ENTRA_TENANT_IDS": ["not-a-uuid"]}, ["routing.E004"]),
        ({"ROUTING_SYNC_ENTRA_TENANT_IDS": []}, ["routing.E004"]),
        ({"ROUTING_SYNC_JWKS_URL": "http://evil.example/keys"}, ["routing.E005"]),
        ({"ROUTING_SYNC_AUDIENCE": ""}, ["routing.E006"]),
        ({"ROUTING_SYNC_AUDIENCE": "api://labmango-dept_b"}, ["routing.W001"]),
        ({"ROUTING_SYNC_REQUIRED_ROLE": " "}, ["routing.E007"]),
    ]
    for overrides, expected in cases:
        with override_settings(**{**good, **overrides}):
            assert _ids(checks.check_routing_sync_entra(None)) == expected, overrides


def test_checks_are_registered():
    with override_settings(ROUTING_SYNC_STATIC_TOKEN_HASHES=["raw"]):
        with pytest.raises(SystemCheckError, match="routing.E001"):
            call_command("check", tags=["security"])
