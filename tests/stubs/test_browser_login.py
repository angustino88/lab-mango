"""Browser persona login on the stub JWKS server: loopback origins only, and its tokens log in for real."""

import json
import threading
import urllib.error
import urllib.request

import pytest
from rest_framework.test import APIClient

from core.users.models import User
from core.users.public import LabsPermission, has_permission
from tools.stubs import identities
from tools.stubs.entra import is_loopback_origin, make_server

pytestmark = pytest.mark.django_db


@pytest.fixture()
def browser_server(stub_issuer):
    servers = []

    def start(*, browser_login=True):
        server = make_server(stub_issuer, port=0, browser_login=browser_login)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def _request(url, *, method="GET", body=None, origin=None, host=None):
    headers = {"Content-Type": "application/json"}
    if origin:
        headers["Origin"] = origin
    if host:
        headers["Host"] = host
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # loopback: never through a proxy
    try:
        with opener.open(request, timeout=5) as response:
            return response.status, dict(response.headers), json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        raw = error.read()
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = None
        return error.code, dict(error.headers), payload


@pytest.mark.parametrize(
    ("origin", "allowed"),
    [
        ("http://localhost:3000", True),
        ("http://olivia.localhost:3000", True),
        ("http://127.0.0.1:5173", True),
        ("https://evil.example.com", False),
        ("http://localhost.evil.example.com", False),
        ("null", False),
        ("", False),
    ],
)
def test_only_loopback_origins_are_accepted(origin, allowed):
    assert is_loopback_origin(origin) is allowed


def test_browser_endpoints_are_off_unless_asked_for(browser_server):
    base = browser_server(browser_login=False)
    assert _request(f"{base}/browser/personas", origin="http://localhost:3000")[0] == 404
    assert _request(f"{base}/browser/id-token", method="POST", body={"persona": "alice"})[0] == 404
    assert _request(f"{base}/keys")[0] == 200  # the JWKS is unaffected


def test_foreign_origin_and_rebound_host_are_refused(browser_server):
    base = browser_server()
    status, headers, _ = _request(
        f"{base}/browser/id-token", method="POST", body={"persona": "alice"}, origin="https://evil.example.com"
    )
    assert status == 403 and "Access-Control-Allow-Origin" not in headers
    status, _, _ = _request(f"{base}/browser/personas", host="attacker.example.com")
    assert status == 403


def test_personas_list_includes_the_procurement_roles(browser_server):
    base = browser_server()
    status, headers, payload = _request(f"{base}/browser/personas", origin="http://olivia.localhost:3000")

    assert status == 200
    assert headers["Access-Control-Allow-Origin"] == "http://olivia.localhost:3000"
    roles = {p["key"]: p["labs_role"] for p in payload["personas"]}
    assert roles["olivia"] == "coord" and roles["eddie"] == "coord"
    assert roles["paul"] == "admin" and roles["priya"] == "admin" and roles["sam"] == "coord"
    extras = {p["key"]: p["extra_labs_roles"] for p in payload["personas"]}
    assert extras["sam"] == ["storekeeper"] and extras["fiona"] == ["finance"] and extras["olivia"] == []


def test_unknown_persona_is_a_bad_request(browser_server):
    base = browser_server()
    assert _request(f"{base}/browser/id-token", method="POST", body={"persona": "mallory"})[0] == 400


def test_browser_token_logs_in_through_the_unchanged_aad_login(stub_env, browser_server):
    identities.seed()
    base = browser_server()
    status, _, minted = _request(
        f"{base}/browser/id-token", method="POST", body={"persona": "sam"}, origin="http://sam.localhost:3000"
    )
    assert status == 200

    response = APIClient().post(
        "/api/aad-login", {"id_token": minted["id_token"], "nonce_secret": minted["nonce_secret"]}, format="json"
    )

    assert response.status_code == 200, response.content
    assert response.json()["data"]["username"] == "stub.sam"
    sam = User.objects.get(username="stub.sam")
    assert has_permission(sam, LabsPermission.PROCUREMENT_RECEIVE)
    assert not has_permission(sam, LabsPermission.FINANCE_MANAGE)
    assert has_permission(User.objects.get(username="stub.fiona"), LabsPermission.FINANCE_MANAGE)


def test_seeded_approvers_hold_requisition_approve(stub_env):
    identities.seed()
    for username in ("stub.paul", "stub.priya"):
        assert has_permission(User.objects.get(username=username), LabsPermission.REQUISITION_APPROVE)
    for username in ("stub.olivia", "stub.eddie", "stub.ella"):
        user = User.objects.get(username=username)
        assert has_permission(user, LabsPermission.PROCUREMENT_REQUEST)
        assert not has_permission(user, LabsPermission.REQUISITION_APPROVE)
