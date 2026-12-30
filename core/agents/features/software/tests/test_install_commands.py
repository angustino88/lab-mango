"""Installing and removing software as signed agent commands."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from core.agents.features.commands import signing
from core.agents.features.commands.application import reconcile_commands, sign_command
from core.agents.features.commands.tests.conftest import client_for, make_agent, make_user
from core.agents.features.commands.tests.test_restart_commands import (
    CLAIM,
    agent_post,
    create,
    error_code,
    queue_signed,
    report,
)
from core.agents.features.software.application import resolve_install, sync_catalog
from core.agents.models import AgentCommand, AgentCommandStatus, SoftwarePackage, SoftwareRelease
from core.common.domain.errors import ValidationFailed

from .conftest import COMPUTER_TOKEN, SERVER_TOKEN, set_software
from .feed import FEED_URL, entry, sha512_of

S = AgentCommandStatus
RESULT = {"exit_code": 0, "output": "Chocolatey installed 1/1 packages.", "is_reboot_required": False}
pytestmark = pytest.mark.django_db


def install(name="7zip", version="23.1.0", **extra):
    return {"action": "install_software", "params": {"package_name": name, "version": version}, **extra}


REMOVE = {"action": "remove_software", "params": {"package_name": "7zip"}}


def access_path(command):
    return f"/agent/commands/{command.pk}/actions/authorize-download"


@pytest.fixture
def acked(signing_key, catalog, operator_client, ready_agent, django_capture_on_commit_callbacks):
    identity, key = ready_agent
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks, install("scope", "2.0"))
    agent_post(identity, key, CLAIM)
    assert report(identity, key, command, "acked").status_code == 200
    return command


# --- Request -----------------------------------------------------------------------------------------------------


def test_the_signed_command_names_every_file_with_its_hash(
    signing_key, catalog, operator_client, ready_agent, django_capture_on_commit_callbacks
):
    identity, _ = ready_agent
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks, install("SCOPE", "2.0"))
    assert command.envelope is not None
    assert command.envelope["params"] == {
        "package_name": "scope",
        "version": "2.0",
        "files": [
            {"name": "scope", "version": "2.0", "sha512": sha512_of("scope", "2.0")},
            # 1.10 is above 1.9; 2.0 is outside the range; Chocolatey itself is never a file.
            {"name": "driver", "version": "1.10.0", "sha512": sha512_of("driver", "1.10.0")},
        ],
    }


def test_the_answer_shows_what_was_asked_not_the_files(signing_key, catalog, operator_client, ready_agent):
    data = create(operator_client, ready_agent[0], install()).json()["data"]
    assert data["params"] == {"package_name": "7zip", "version": "23.1.0"}


@pytest.mark.parametrize(
    ("body", "field"),
    [
        (install("nothere"), "package_name"),
        (install(version="99.0"), "version"),
        (install("--source=x"), "package_name"),
        (install(version="1.0 --force"), "version"),
        (install("labmango", "2.8.0"), "package_name"),
        (install("Chocolatey", "2.0"), "package_name"),
        ({"action": "install_software", "params": {"package_name": "7zip"}}, "version"),
        ({"action": "install_software"}, "package_name"),
        ({"action": "install_software", "params": {"package_name": "7zip", "version": "1.0", "files": []}}, "files"),
        ({"action": "remove_software", "params": {"package_name": "labmango"}}, "package_name"),
        ({"action": "remove_software", "params": {"package_name": "7zip", "version": "1.0"}}, "version"),
        ({"action": "restart", "params": {"package_name": "7zip"}}, "package_name"),
    ],
)
def test_what_cannot_be_installed_is_refused(signing_key, catalog, operator_client, ready_agent, body, field):
    response = create(operator_client, ready_agent[0], body)
    assert response.status_code == 422, response.json()
    assert field in str(response.json()["error"]["details"])
    assert not AgentCommand.objects.exists()


def test_a_missing_dependency_is_refused_unless_the_computer_has_it(
    signing_key, catalog, operator_client, ready_agent
):
    identity, _ = ready_agent
    SoftwareRelease.objects.filter(package__name="driver").update(is_listed=False)
    refused = create(operator_client, identity, install("scope", "2.0"))
    assert refused.status_code == 422 and "driver" in str(refused.json()["error"]["details"])
    set_software(identity, [("driver", "2.0.0")])  # outside [1.0,2.0)
    assert create(operator_client, identity, install("scope", "2.0")).status_code == 422
    set_software(identity, [("Driver", "1.5.0")])
    assert create(operator_client, identity, install("scope", "2.0")).status_code == 201
    assert [item["name"] for item in AgentCommand.objects.get().params["files"]] == ["scope"]


def test_a_dependency_without_a_hash_gives_way_to_an_older_version(signing_key, catalog, operator_client, ready_agent):
    SoftwareRelease.objects.filter(package__name="driver", version="1.10.0").update(sha512="")
    assert create(operator_client, ready_agent[0], install("scope", "2.0")).status_code == 201
    assert AgentCommand.objects.get().params["files"][1]["version"] == "1.9.0"


def test_a_newer_dependency_on_the_computer_is_kept(signing_key, catalog, operator_client, ready_agent):
    set_software(ready_agent[0], [("driver", "1.11.0")])
    assert create(operator_client, ready_agent[0], install("scope", "2.0")).status_code == 201
    assert [item["name"] for item in AgentCommand.objects.get().params["files"]] == ["scope"]


def _chosen(identity, *entries):
    assert sync_catalog(read_entries=lambda: list(entries)).error_code == ""
    return [(item.name, item.version) for item in resolve_install(agent_id=identity.pk, name="root", version="1.0")]


@pytest.mark.parametrize(
    ("entries", "expected"),
    [
        pytest.param(
            [
                entry("root", "1.0", dependencies=[("a", ""), ("b", "")]),
                entry("a", "2.0", dependencies=[("gone", "")]),
                entry("a", "1.0"),
                entry("b", "1.0", dependencies=[("a", "[1.0]")]),
            ],
            [("root", "1.0"), ("a", "1.0"), ("b", "1.0")],
            id="a version that gives way needs nothing",
        ),
        pytest.param(
            [
                entry("root", "1.0", dependencies=[("a", ""), ("b", "")]),
                entry("a", "1.0", dependencies=[("lib", "[1.0,3.0)")]),
                entry("b", "1.0", dependencies=[("lib", "[2.0,4.0)")]),
                *(entry("lib", version) for version in ("1.0", "2.5", "3.5")),
            ],
            [("root", "1.0"), ("a", "1.0"), ("b", "1.0"), ("lib", "2.5")],
            id="every range counts",
        ),
        pytest.param(
            [entry("root", "1.0", dependencies=[("a", "")]), entry("a", "1.0"), entry("a", "2.0-rc1")],
            [("root", "1.0"), ("a", "1.0")],
            id="a stable version comes first",
        ),
        pytest.param(
            [
                entry("root", "1.0", dependencies=[("a", "")]),
                entry("a", "1.0", dependencies=[("b", "")]),
                entry("b", "1.0", dependencies=[("a", ""), ("root", "")]),
            ],
            [("root", "1.0"), ("a", "1.0"), ("b", "1.0")],
            id="a circle ends",
        ),
    ],
)
def test_choice_of_dependencies(repository, ready_agent, entries, expected):
    assert _chosen(ready_agent[0], *entries) == expected


def test_a_dependency_package_that_left_the_repository_does_not_count(repository, ready_agent):
    root = entry("root", "1.0", dependencies=[("a", "")])
    assert len(_chosen(ready_agent[0], root, entry("a", "1.0"))) == 2
    SoftwarePackage.objects.filter(name="a").update(is_listed=False)
    with pytest.raises(ValidationFailed):
        resolve_install(agent_id=ready_agent[0].pk, name="root", version="1.0")


def test_fifty_files_at_most(repository, ready_agent):
    def entries(count):
        names = [f"d{number}" for number in range(count - 1)]
        return [
            entry("root", "1.0", dependencies=[(name, "") for name in names]),
            *(entry(name, "1.0") for name in names),
        ]

    assert len(_chosen(ready_agent[0], *entries(50))) == 50
    with pytest.raises(ValidationFailed):
        _chosen(ready_agent[0], *entries(51))


def test_dependencies_that_contradict_each_other_are_refused(signing_key, catalog, operator_client, ready_agent):
    SoftwareRelease.objects.filter(package__name="driver").update(dependencies=[{"name": "scope", "range": "3.0"}])
    assert create(operator_client, ready_agent[0], install("scope", "2.0")).status_code == 422


def test_a_version_without_a_hash_is_refused(signing_key, catalog, operator_client, ready_agent):
    SoftwareRelease.objects.filter(version="23.1.0").update(sha512="")
    response = create(operator_client, ready_agent[0], install())
    assert response.status_code == 422 and "SHA-512" in str(response.json()["error"]["details"])


def test_a_package_that_left_the_repository_can_only_be_removed(signing_key, catalog, operator_client, ready_agent):
    SoftwarePackage.objects.filter(name="7zip").update(is_listed=False)
    assert create(operator_client, ready_agent[0], install()).status_code == 422
    removal = {"action": "remove_software", "params": {"package_name": "7zip"}}
    assert create(operator_client, ready_agent[0], removal).status_code == 201


@pytest.mark.parametrize("action", [install(), {"action": "remove_software", "params": {"package_name": "7zip"}}])
def test_a_computer_that_is_not_ready_gets_no_command(signing_key, catalog, operator_client, agent, action):
    identity, _ = agent
    silent = create(operator_client, identity, action)
    assert (silent.status_code, error_code(silent)) == (409, "software_not_ready")
    set_software(identity, not_ready_reason="chocolatey_missing")
    broken = create(operator_client, identity, action)
    assert broken.status_code == 409 and "Chocolatey" in broken.json()["error"]["message"]


def test_without_a_repository_installing_is_off_and_removing_works(signing_key, operator_client, ready_agent):
    off = create(operator_client, ready_agent[0], install())
    assert (off.status_code, error_code(off)) == (503, "feature_unavailable")
    removal = {"action": "remove_software", "params": {"package_name": "7zip"}}
    assert create(operator_client, ready_agent[0], removal).status_code == 201


@pytest.mark.parametrize("body", [install(), REMOVE])
def test_a_booking_in_progress_stops_the_work(
    signing_key, catalog, operator_client, ready_agent, booking_in_progress, body
):
    refused = create(operator_client, ready_agent[0], body)
    assert (refused.status_code, error_code(refused)) == (409, "booking_in_progress")
    override = {"is_booking_override": True, "reason": "Agreed with the user"}
    forced = create(operator_client, ready_agent[0], {**body, **override})
    assert forced.status_code == 201


def test_only_one_job_at_a_time_on_one_computer(signing_key, catalog, operator_client, ready_agent):
    assert create(operator_client, ready_agent[0], install()).status_code == 201
    second = create(operator_client, ready_agent[0], install("driver", "1.0.0"))
    assert (second.status_code, error_code(second)) == (409, "command_already_open")


def test_members_cannot_install(signing_key, catalog, ready_agent):
    client = client_for(make_user("sw-install-member", "member"))
    assert create(client, ready_agent[0], install()).status_code == 403


def test_files_changed_in_the_database_are_not_signed(signing_key, catalog, operator_client, ready_agent):
    create(operator_client, ready_agent[0], install())
    command = AgentCommand.objects.get()
    command.params["files"][0]["sha512"] = "0" * 128
    command.envelope = None
    command.save()
    assert sign_command(command.pk) is False


@pytest.mark.parametrize(
    "files",
    [
        None,
        "x",
        [],
        [{"name": "other", "version": "23.1.0", "sha512": "0" * 128}],
        [{"name": "7zip", "version": "23.1.0", "sha512": "short"}],
        [{"name": "7zip", "version": "23.1.0", "sha512": "0" * 128, "url": "https://elsewhere.test"}],
        [{"name": "7zip", "version": "23.1.0", "sha512": "0" * 128}] * 2,
        [
            {"name": "7zip", "version": "23.1.0", "sha512": "0" * 128},
            {"name": "labmango", "version": "1.0", "sha512": "0" * 128},
        ],
    ],
)
def test_the_signer_checks_the_files_again(signing_key, catalog, operator_client, ready_agent, files):
    create(operator_client, ready_agent[0], install())
    command = AgentCommand.objects.get()
    command.params["files"] = files
    command.request_mac = signing.request_mac(command)
    command.save()
    assert sign_command(command.pk) is False
    command.refresh_from_db()
    assert command.envelope is None and command.status == S.CANCELLED


# --- Download access ---------------------------------------------------------------------------------------------


def test_an_acknowledged_installation_gets_addresses_and_the_computers_token(acked, ready_agent):
    response = agent_post(*ready_agent, access_path(acked))
    assert response.status_code == 200
    assert response["Cache-Control"] == "no-store"
    assert response.json()["data"] == {
        "feed_url": FEED_URL,
        "authorization": f"Bearer {COMPUTER_TOKEN}",
        "files": [
            {"name": "scope", "version": "2.0", "url": f"{FEED_URL}/Download/scope/2.0"},
            {"name": "driver", "version": "1.10.0", "url": f"{FEED_URL}/Download/driver/1.10.0"},
        ],
    }


def test_without_a_token_of_their_own_computers_get_the_servers(acked, ready_agent, settings):
    settings.SOFTWARE_ARTIFACTORY_COMPUTER_TOKEN = ""
    data = agent_post(*ready_agent, access_path(acked)).json()["data"]
    assert data["authorization"] == f"Bearer {SERVER_TOKEN}"


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example.test/scope.nupkg",
        "http://artifactory.example.test/artifactory/api/nuget/tools/scope",
        "https://artifactory.example.test/artifactory/api/nuget/other/scope",
        f"{FEED_URL}/../other/scope",
        f"{FEED_URL}/%2e%2e/other/scope",
    ],
)
def test_an_address_changed_in_the_database_is_not_handed_out(acked, ready_agent, url):
    SoftwareRelease.objects.filter(package__name="scope").update(download_url=url)
    files = agent_post(*ready_agent, access_path(acked)).json()["data"]["files"]
    assert [item["url"] for item in files] == ["", f"{FEED_URL}/Download/driver/1.10.0"]


def test_a_file_that_left_the_repository_has_no_address(acked, ready_agent):
    SoftwareRelease.objects.filter(package__name="scope").update(is_listed=False)
    SoftwarePackage.objects.filter(name="driver").update(is_listed=False)
    files = agent_post(*ready_agent, access_path(acked)).json()["data"]["files"]
    assert [item["url"] for item in files] == ["", ""]


@pytest.mark.parametrize("status", [S.DISPATCHED, S.SUCCEEDED, S.FAILED, S.TIMED_OUT])
def test_no_token_before_or_after_the_installation(acked, ready_agent, status):
    done = None if status == S.DISPATCHED else timezone.now()
    AgentCommand.objects.filter(pk=acked.pk).update(status=status, completed_at=done)
    response = agent_post(*ready_agent, access_path(acked))
    assert response.status_code == 409 and COMPUTER_TOKEN not in response.content.decode()


def test_no_token_for_another_computers_command(acked):
    assert agent_post(*make_agent(), access_path(acked)).status_code == 404


def test_no_token_for_a_removal(
    signing_key, catalog, operator_client, ready_agent, django_capture_on_commit_callbacks
):
    body = {"action": "remove_software", "params": {"package_name": "7zip"}}
    command = queue_signed(operator_client, ready_agent[0], django_capture_on_commit_callbacks, body)
    agent_post(*ready_agent, CLAIM)
    report(*ready_agent, command, "acked")
    assert agent_post(*ready_agent, access_path(command)).status_code == 404


def test_the_token_is_not_in_what_is_stored_logged_or_shown(acked, ready_agent, operator_client, caplog):
    caplog.set_level("DEBUG")
    agent_post(*ready_agent, access_path(acked))
    acked.refresh_from_db()
    shown = operator_client.get(f"/api/agents/{ready_agent[0].pk}/commands/{acked.pk}").content.decode()
    stored = f"{acked.params}{acked.envelope}{acked.result}{acked.result_detail}"
    logged = " ".join(f"{record.getMessage()} {record.__dict__}" for record in caplog.records)
    for token in (COMPUTER_TOKEN, SERVER_TOKEN):
        assert token not in shown and token not in stored and token not in logged


# --- Outcome -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["succeeded", "failed"])
def test_the_output_is_kept_for_success_and_failure(acked, ready_agent, operator_client, status):
    result = {**RESULT, "is_reboot_required": True}
    assert report(*ready_agent, acked, status, result=result, result_code="reboot_required").status_code == 200
    detail = operator_client.get(f"/api/agents/{ready_agent[0].pk}/commands/{acked.pk}").json()["data"]
    assert detail["status"]["value"] == status
    assert detail["result"] == result


def test_an_installation_may_fail_before_the_installer_started(acked, ready_agent):
    assert report(*ready_agent, acked, "failed", result_code="download_failed").status_code == 200


@pytest.mark.parametrize("action", ["install_software", "remove_software"])
def test_a_software_command_has_an_hour_before_it_counts_as_lost(acked, action):
    AgentCommand.objects.filter(pk=acked.pk).update(action=action)
    acked.refresh_from_db()
    assert reconcile_commands(now=acked.acked_at + timedelta(minutes=59))["timed_out"] == 0
    assert reconcile_commands(now=acked.acked_at + timedelta(minutes=61))["timed_out"] == 1


# --- List over all computers -------------------------------------------------------------------------------------


def test_software_jobs_of_all_computers(
    signing_key, catalog, operator_client, ready_agent, django_assert_max_num_queries
):
    other, _ = make_agent()
    set_software(other)
    create(operator_client, ready_agent[0], install())
    create(operator_client, other, install("driver", "1.0.0"))
    third, _ = make_agent()
    create(operator_client, third, {"action": "restart"})

    with django_assert_max_num_queries(8):
        response = operator_client.get("/api/agent-commands", {"action": "install_software,remove_software"})
    rows = response.json()["data"]
    assert [row["agent_id"] for row in rows] == [other.pk, ready_agent[0].pk]
    assert rows[0]["equipment"] == {"id": other.equipment_id, "name": other.equipment.name}
    assert "result" not in rows[0] and "files" not in rows[0]["params"]

    def ids(**query):
        return [row["agent_id"] for row in operator_client.get("/api/agent-commands", query).json()["data"]]

    assert ids(agent_id=third.pk) == [third.pk]
    assert ids(status="succeeded,failed") == []
    assert operator_client.get("/api/agent-commands", {"action": "format_disk"}).status_code == 400


def test_the_list_over_all_computers_takes_the_same_queries_for_any_length(
    signing_key, catalog, operator_client, ready_agent, django_assert_max_num_queries
):
    create(operator_client, ready_agent[0], install())
    operator_client.get("/api/agent-commands")
    with django_assert_max_num_queries(8) as queries:
        operator_client.get("/api/agent-commands")
        budget = len(queries)
    for _ in range(4):
        other, _ = make_agent()
        set_software(other)
        create(operator_client, other, install())
    with django_assert_max_num_queries(budget):
        assert len(operator_client.get("/api/agent-commands").json()["data"]) == 5


def test_the_list_over_all_computers_is_for_lab_operators():
    assert client_for(make_user("sw-list-member", "member")).get("/api/agent-commands").status_code == 403
