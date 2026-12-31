"""What the overview says about the whole lab."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.agents.features.commands.tests.conftest import make_agent
from core.agents.features.software.tests.conftest import set_software
from core.agents.features.software_jobs import application
from core.agents.features.software_jobs.tests.conftest import install, post_batch
from core.agents.features.software_overview.queries import get_software_overview
from core.agents.features.software_rules.tests.conftest import computer, end_command, post_rule
from core.agents.models import AgentCommand, AgentIdentity, SoftwareJob, SoftwarePackage, SoftwareRelease

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("catalog", "signing_key")]


def overview(client):
    response = client.get("/api/software-overview")
    assert response.status_code == 200, response.json()
    return response.json()["data"]


def test_an_empty_lab(operator_client):
    data = overview(operator_client)
    assert data["packages"] == {"total": 3, "installed": 0, "outdated": 0}
    assert data["installations"] == {"total": 0, "outdated": 0}
    assert data["computers"] == {"ready": 0, "offline": 0, "not_ready": 0}
    assert data["attention_count"] == 0 and data["failures"] == data["outdated_packages"] == []


def test_the_numbers_of_the_lab(operator_client):
    for version in ("9.0.0", "9.0.0", "23.1.0"):
        computer(version)
    set_software(make_agent()[0], [("7zip", "9.0.0"), ("driver", "1.0.0")])
    away = computer("23.1.0")
    AgentIdentity.objects.filter(pk=away.pk).update(service_last_seen_at=None)
    broken, silent = make_agent()[0], make_agent()[0]
    set_software(broken, not_ready_reason="chocolatey_missing")
    data = overview(operator_client)
    assert data["packages"] == {"total": 3, "installed": 2, "outdated": 2}
    assert data["installations"] == {"total": 6, "outdated": 4}
    assert data["outdated_computer_count"] == 3
    assert data["computers"] == {"ready": 4, "offline": 1, "not_ready": 2}
    assert [(item["name"], item["outdated_count"]) for item in data["outdated_packages"]] == [
        ("7zip", 3),
        ("driver", 1),
    ]
    reasons = {item["agent_id"]: item["reason"] and item["reason"]["value"] for item in data["not_ready_computers"]}
    assert reasons == {broken.pk: "chocolatey_missing", silent.pk: None}
    assert data["attention_count"] == 2


def test_failures_until_they_are_asked_for_again_or_are_old(operator_client):
    first, second = computer("9.0.0"), computer("9.0.0")
    batch = post_batch(operator_client, [first, second], [install()]).json()["data"]["id"]
    application.start_waiting_jobs()
    for identity in (first, second):
        end_command(identity.pk, "failed", detail="Exit code 1603")
    data = overview(operator_client)
    (failure,) = data["failures"]
    assert (failure["package_name"], failure["version"], failure["computer_count"]) == ("7zip", "23.1.0", 2)
    assert (failure["detail"], failure["batch_id"]) == ("Exit code 1603", batch)
    assert (data["failed_computer_count"], data["attention_count"]) == (2, 1)

    post_batch(operator_client, [first], [install()])
    assert overview(operator_client)["failed_computer_count"] == 1
    AgentCommand.objects.update(completed_at=timezone.now() - timedelta(days=8))
    assert overview(operator_client)["failures"] == []


def test_it_shows_five_of_each_kind_and_counts_all(operator_client, monkeypatch):
    """Failures here are jobs the server gave up: they never had a command."""
    names = [f"package{number}" for number in range(6)]
    for name in names:
        package = SoftwarePackage.objects.create(name=name, latest_version="1.0")
        SoftwareRelease.objects.create(
            package=package, version="1.0", sha512="0" * 128, download_url="https://x.test/x"
        )
    broken = [make_agent()[0] for _ in names]
    for identity in broken:
        set_software(identity, not_ready_reason="chocolatey_missing")
    post_batch(operator_client, broken[:1], [install(name, "1.0") for name in names])
    application.start_waiting_jobs()
    data = overview(operator_client)
    assert (len(data["failures"]), len(data["not_ready_computers"])) == (5, 5)
    assert (data["computers"]["not_ready"], data["failed_computer_count"], data["attention_count"]) == (6, 1, 12)
    monkeypatch.setattr("core.agents.features.software_jobs.queries.MAX_FAILURES", 2)
    assert len(overview(operator_client)["failures"]) == 2


def test_a_rule_with_a_problem_needs_attention(operator_client):
    computer("9.0.0")
    rule = post_rule(operator_client, version="9.0.0").json()["data"]
    assert overview(operator_client)["problem_rules"] == []
    SoftwareRelease.objects.filter(version="9.0.0").update(is_listed=False)
    data = overview(operator_client)
    assert [(item["id"], item["problem"]["value"]) for item in data["problem_rules"]] == [
        (rule["id"], "version_not_offered")
    ]
    assert data["attention_count"] == 1
    operator_client.post(f"/api/software-rules/{rule['id']}/actions/pause")
    assert overview(operator_client)["problem_rules"] == []


def test_it_takes_no_query_and_does_not_grow(operator_client, django_assert_num_queries):
    assert operator_client.get("/api/software-overview?x=1").status_code == 400

    def add(name, version):
        identity = computer("0.1", name=name)
        make_agent()
        post_rule(operator_client, package_name=name)
        batch = post_batch(operator_client, [identity], [install(name, version)])
        assert batch.status_code == 201
        SoftwareJob.objects.filter(agent=identity).update(
            status="not_started", completed_at=timezone.now(), result_code="software_not_ready"
        )

    add("7zip", "23.1.0")
    with CaptureQueriesContext(connection) as one:
        get_software_overview()
    before = len(one)  # now: a request empties the log
    add("driver", "1.0.0")
    add("scope", "2.0")
    with django_assert_num_queries(before):
        get_software_overview()
