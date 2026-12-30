"""The agent's software report, and what an operator sees of it."""

import json

import pytest
from rest_framework.test import APIClient

from core.agents.features.commands.tests.conftest import client_for, make_agent, make_user
from core.agents.features.commands.tests.test_restart_commands import CLAIM, agent_post, queue_signed, report
from core.agents.models import AgentCommand, AgentIdentity, AgentSoftware, SoftwarePackage
from core.agents.tests.signing import signed_headers

from .conftest import set_software

PATH = "/agent/software"
pytestmark = pytest.mark.django_db


def put(identity, device_key, body):
    data = json.dumps(body).encode()
    headers = signed_headers(device_key, identity.agent_uid, data, method="PUT", path=PATH)
    return APIClient().put(PATH, data=data, content_type="application/json", **headers)


def software_url(identity):
    return f"/api/agents/{identity.pk}/software"


def test_each_report_replaces_the_one_before(agent):
    identity, key = agent
    first = {"packages": [{"name": "git", "version": "2.0"}, {"name": "7zip", "version": "9.0.0"}]}
    assert put(identity, key, first).status_code == 200
    second = {"packages": [{"name": "7zip", "version": "23.1.0"}], "chocolatey_version": "2.5.1"}
    assert put(identity, key, second).status_code == 200
    assert put(identity, key, second).status_code == 200

    software = AgentSoftware.objects.get(agent=identity)
    assert software.packages == [{"name": "7zip", "version": "23.1.0"}]
    assert software.chocolatey_version == "2.5.1"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"packages": [{"name": "a"}]},
        {"packages": [], "not_ready_reason": "because"},
        {"packages": [], "extra": 1},
        {"packages": [{"name": "a", "version": "1.0"}] * 2001},
    ],
)
def test_malformed_reports_are_refused(agent, body):
    identity, key = agent
    assert put(identity, key, body).status_code == 422
    assert not AgentSoftware.objects.exists()


def test_a_report_of_a_revoked_agent_or_without_a_signature_is_refused(agent):
    identity, key = agent
    assert APIClient().put(PATH, {"packages": []}, format="json").status_code == 401
    AgentIdentity.objects.filter(pk=identity.pk).update(state=AgentIdentity.State.REVOKED)
    assert put(identity, key, {"packages": []}).status_code == 401


@pytest.fixture
def app_key(agent):
    """The key of the desktop app, which every user of the computer can use."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from core.agents.tests.signing import b64url

    identity, _ = agent
    app_key = Ed25519PrivateKey.generate()
    der = app_key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    AgentIdentity.objects.filter(pk=identity.pk).update(app_public_key=b64url(der), app_public_key_sha256="1" * 64)
    return app_key


def test_the_desktop_apps_key_cannot_report_software(agent, app_key):
    assert put(agent[0], app_key, {"packages": []}).status_code == 403


def test_the_desktop_apps_key_gets_no_repository_token(
    signing_key, catalog, operator_client, agent, app_key, django_capture_on_commit_callbacks
):
    identity, key = agent
    set_software(identity)
    body = {"action": "install_software", "params": {"package_name": "7zip", "version": "23.1.0"}}
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks, body)
    agent_post(identity, key, CLAIM)
    assert report(identity, key, command, "acked").status_code == 200
    path = f"/agent/commands/{command.pk}/actions/authorize-download"
    assert agent_post(identity, app_key, path).status_code == 403
    assert agent_post(identity, key, path).status_code == 200


def test_an_api_key_opens_nothing_here(catalog, agent, api_key_client):
    identity, _ = agent
    package = SoftwarePackage.objects.get(name="7zip")
    paths = (software_url(identity), "/api/software-packages", f"/api/software-packages/{package.pk}")
    for path in (*paths, "/api/agent-commands"):
        assert api_key_client.get(path).status_code == 401, path
    install = {"action": "install_software", "params": {"package_name": "7zip", "version": "23.1.0"}}
    queued = api_key_client.post(f"/api/agents/{identity.pk}/commands", install, format="json")
    assert queued.status_code == 401 and not AgentCommand.objects.exists()
    assert api_key_client.put("/agent/software", {"packages": []}, format="json").status_code == 401


def test_overview_compares_with_the_repository(catalog, agent, operator_client, django_assert_max_num_queries):
    identity, _ = agent
    set_software(
        identity,
        [("7zip", "9.0.0"), ("chocolatey", "2.5.1"), ("driver", "2.0"), ("internal-tool", "odd version")],
    )
    with django_assert_max_num_queries(8):
        data = operator_client.get(software_url(identity)).json()["data"]
    rows = {row["name"]: (row["latest_version"], row["has_update"], row["is_protected"]) for row in data["packages"]}
    assert rows == {
        "7zip": ("23.1.0", True, False),
        "chocolatey": (None, False, True),
        "driver": ("2.0.0", False, False),
        "internal-tool": (None, False, False),
    }
    # The id opens the package's versions, so only a package that can be changed has one.
    assert {row["name"] for row in data["packages"] if row["package_id"]} == {"7zip", "driver"}
    offered = next(row for row in data["packages"] if row["name"] == "7zip")
    detail = operator_client.get(f"/api/software-packages/{offered['package_id']}").json()["data"]
    assert detail["name"] == "7zip"
    assert data["not_ready_reason"] is None
    assert data["catalog"]["is_configured"] is True and data["catalog"]["synced_at"]


def test_overview_before_the_first_report(agent, operator_client):
    data = operator_client.get(software_url(agent[0])).json()["data"]
    assert data["reported_at"] is None and data["packages"] == []
    assert data["catalog"]["is_configured"] is False


def test_overview_says_why_a_computer_is_not_ready(agent, operator_client):
    set_software(agent[0], not_ready_reason="chocolatey_missing")
    data = operator_client.get(software_url(agent[0])).json()["data"]
    assert data["not_ready_reason"]["value"] == "chocolatey_missing"


def test_overview_is_for_lab_operators_and_real_agents_only(agent, operator_client):
    make_agent()
    assert client_for(make_user("sw-member", "member")).get(software_url(agent[0])).status_code == 403
    assert APIClient().get(software_url(agent[0])).status_code == 401
    assert operator_client.get("/api/agents/999999/software").status_code == 404
