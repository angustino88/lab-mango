"""The HTTP side of software rules: who may use it, what it refuses, and what it shows."""

from __future__ import annotations

import threading
import time
import uuid

import pytest
from django.db import connection, connections
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from core.agents.features.commands.tests.conftest import client_for, make_agent, make_user
from core.agents.features.software_jobs import application as software_jobs
from core.agents.features.software_rules import application
from core.agents.features.software_rules.contracts import CreateSoftwareRuleInput
from core.agents.models import AgentCommand, AgentIdentity, SoftwareJob, SoftwareRule, SoftwareRuleComputer

from .conftest import NEWEST, RULES, computer, error_code, post_rule, report

pytestmark = pytest.mark.usefixtures("catalog", "signing_key")


def test_only_operators(api_key_client, operator_client):
    rule = post_rule(operator_client).json()["data"]
    for client, status in (
        (client_for(make_user("no-operator", "member")), 403),
        (api_key_client, 401),
        (APIClient(), 401),
    ):
        assert client.get(RULES).status_code == status
        assert post_rule(client).status_code == status
        assert client.get(f"{RULES}/{rule['id']}").status_code == status
        assert client.get(f"{RULES}/{rule['id']}/computers").status_code == status
        for action in ("pause", "resume", "end"):
            assert client.post(f"{RULES}/{rule['id']}/actions/{action}").status_code == status


def test_what_the_page_gets(operator, operator_client):
    old, current = computer("9.0.0"), computer(NEWEST)
    response = post_rule(operator_client, package_name="7ZIP", test_agent_ids=[old.pk])
    rule = response.json()["data"]
    assert response["Location"].endswith(f"{RULES}/{rule['id']}")
    assert (rule["package_name"], rule["version"], rule["target_version"]) == ("7zip", None, NEWEST)
    assert (rule["agent_ids"], rule["test_agent_ids"]) == ([], [old.pk])
    assert (rule["scope"]["value"], rule["is_paused"], rule["problem"]) == ("installed", False, None)
    assert rule["computer_counts"] == {"current": 1, "updating": 0, "waiting": 1, "failed": 0}
    assert rule["created_by"]["id"] == rule["updated_by"]["id"] == operator.pk
    listed = operator_client.get(RULES).json()["data"]
    assert [item["id"] for item in listed] == [rule["id"]] and "agent_ids" not in listed[0]
    rows = {row["agent_id"]: row for row in operator_client.get(f"{RULES}/{rule['id']}/computers").json()["data"]}
    assert set(rows) == {old.pk, current.pk}
    assert rows[old.pk]["is_test"] and rows[old.pk]["installed_version"] == "9.0.0"
    assert rows[old.pk]["equipment"]["id"] == old.equipment_id
    assert (rows[current.pk]["state"]["value"], rows[current.pk]["waits_for"]) == ("current", None)


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"package_name": "nothing"}, "package_name"),
        ({"package_name": "LabMango"}, "package_name"),
        ({"version": "1.2.3"}, "version"),
        ({"scope": "selected"}, "agent_ids"),
        ({"agent_ids": ["a"]}, "agent_ids"),
        ({"scope": "selected", "agent_ids": [987654]}, "agent_ids"),
        ({"test_agent_ids": [987654]}, "test_agent_ids"),
        ({"scope": "selected", "agent_ids": ["a"], "test_agent_ids": ["b"]}, "test_agent_ids"),
        ({"version": NEWEST, "test_agent_ids": ["a"]}, "test_agent_ids"),
    ],
)
def test_what_is_refused(operator_client, body, field):
    named = {"a": computer("9.0.0").pk, "b": computer("9.0.0").pk}
    body = {
        key: [named.get(item, item) for item in value] if isinstance(value, list) else value
        for key, value in body.items()
    }
    response = post_rule(operator_client, **body)
    assert response.status_code == 422, response.json()
    assert [item["field"] for item in response.json()["error"]["details"]] == [field]
    assert not SoftwareRule.objects.exists()


def test_a_revoked_agent_cannot_be_chosen(operator_client):
    revoked, _ = make_agent(state=AgentIdentity.State.REVOKED)
    response = post_rule(operator_client, scope="selected", agent_ids=[revoked.pk])
    assert response.status_code == 422


def test_two_rules_cannot_pull_one_computer_apart(operator_client):
    first, second = computer("9.0.0"), computer("9.0.0")
    assert post_rule(operator_client).status_code == 201
    response = post_rule(operator_client, version="9.0.0")
    assert (response.status_code, error_code(response)) == (409, "rule_overlap")
    assert post_rule(operator_client, scope="selected", agent_ids=[first.pk]).status_code == 201
    response = post_rule(operator_client, scope="selected", agent_ids=[second.pk, first.pk])
    assert (response.status_code, error_code(response)) == (409, "rule_overlap")
    assert SoftwareRule.objects.count() == 2


def test_saving_a_change_replaces_the_rule(operator_client):
    first, second = computer(NEWEST), computer(NEWEST)
    old = post_rule(operator_client, scope="selected", agent_ids=[first.pk, second.pk]).json()["data"]
    body = {"scope": "selected", "agent_ids": [first.pk], "version": "9.0.0", "replaces_id": old["id"]}
    new = post_rule(operator_client, **body)
    assert new.status_code == 201
    assert [item["id"] for item in operator_client.get(RULES).json()["data"]] == [new.json()["data"]["id"]]
    assert SoftwareRuleComputer.objects.filter(is_active=True).count() == 1
    # Whoever still has the old one open does not undo this.
    response = post_rule(operator_client, **body)
    assert (response.status_code, error_code(response)) == (409, "rule_ended")


def test_who_paused_a_rule_is_shown(operator_client):
    rule = post_rule(operator_client).json()["data"]
    colleague = make_user("colleague", "coord")
    paused = client_for(colleague).post(f"{RULES}/{rule['id']}/actions/pause").json()["data"]
    assert (paused["updated_by"]["id"], paused["created_by"]) == (colleague.pk, rule["created_by"])
    assert paused["updated_at"] > rule["updated_at"]
    again = operator_client.post(f"{RULES}/{rule['id']}/actions/pause").json()["data"]
    assert (again["updated_by"], again["updated_at"]) == (paused["updated_by"], paused["updated_at"])


def test_replacing_a_rule_that_never_was(operator_client):
    response = post_rule(operator_client, replaces_id=str(uuid.uuid4()))
    assert response.status_code == 422
    assert [(item["field"], item["code"]) for item in response.json()["error"]["details"]] == [
        ("replaces_id", "does_not_exist")
    ]


def test_a_change_that_is_refused_leaves_the_rule_in_force(operator_client):
    identity = computer(NEWEST)
    post_rule(operator_client)
    mine = post_rule(operator_client, scope="selected", agent_ids=[identity.pk]).json()["data"]
    assert post_rule(operator_client, replaces_id=mine["id"]).status_code == 409  # there is one for all already
    assert SoftwareRule.objects.get(pk=mine["id"]).ended_at is None


def test_the_same_key_makes_one_rule(operator_client):
    key = str(uuid.uuid4())
    first, again = post_rule(operator_client, key=key), post_rule(operator_client, key=key)
    assert first.json()["data"]["id"] == again.json()["data"]["id"]
    assert SoftwareRule.objects.count() == 1


def test_a_rule_that_does_not_exist(operator_client):
    path = f"{RULES}/{uuid.uuid4()}"
    assert operator_client.get(path).status_code == operator_client.get(f"{path}/computers").status_code == 404
    assert operator_client.post(f"{path}/actions/end").status_code == 404


def test_the_number_of_queries_does_not_grow(operator_client, django_assert_num_queries):
    post_rule(operator_client, test_agent_ids=[computer("9.0.0").pk])
    application.apply_rules()
    with CaptureQueriesContext(connection) as captured:
        assert operator_client.get(RULES).status_code == 200
    before = len(captured)
    for name in ("driver", "scope"):
        post_rule(operator_client, package_name=name, scope="selected", agent_ids=[computer("1.0", name=name).pk])
    for _ in range(5):
        computer("9.0.0")
    application.apply_rules()
    with django_assert_num_queries(before):
        assert len(operator_client.get(RULES).json()["data"]) == 3


@pytest.mark.django_db(transaction=True)
def test_two_workers_start_one_job(operator_client):
    computer("9.0.0")
    rule_id = uuid.UUID(post_rule(operator_client).json()["data"]["id"])
    SoftwareJob.objects.all().delete()
    barrier, failures = threading.Barrier(2), []

    def work():
        try:
            barrier.wait(timeout=10)
            application.apply_rule(rule_id)
        except Exception as error:  # reported by the assertion below
            failures.append(error)
        finally:
            connections.close_all()

    workers = [threading.Thread(target=work) for _ in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=30)
    assert failures == []
    assert SoftwareJob.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_replacing_a_rule_while_its_job_starts(operator, operator_client, monkeypatch):
    """The start holds the computer and waits for the job; the change holds the job and must not want the computer."""
    identity = computer("9.0.0")
    old = post_rule(operator_client, scope="selected", agent_ids=[identity.pk]).json()["data"]
    SoftwareJob.objects.all().delete()
    application.apply_rule(uuid.UUID(old["id"]))
    AgentCommand.objects.all().delete()
    SoftwareJob.objects.update(status="waiting")
    cancelled, results = threading.Event(), {}
    end = application._end

    def end_and_wait(*args):
        end(*args)
        cancelled.set()
        time.sleep(1)  # the start runs into the locks

    monkeypatch.setattr(application, "_end", end_and_wait)
    command = CreateSoftwareRuleInput("7zip", "9.0.0", "selected", (identity.pk,), replaces_id=uuid.UUID(old["id"]))

    def work(name, function):
        try:
            results[name] = function()
        except Exception as error:  # reported by the assertion below
            results[name] = error
        finally:
            connections.close_all()

    def start():
        cancelled.wait(timeout=10)
        return software_jobs.start_next_job(identity.pk)

    workers = [
        threading.Thread(
            target=work, args=("change", lambda: application.create_software_rule(command, actor=operator))
        ),
        threading.Thread(target=work, args=("start", start)),
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=30)
    assert isinstance(results["change"], SoftwareRule) and results["start"] is False, results
    assert set(SoftwareJob.objects.values_list("status", flat=True)) == {"cancelled"}


@pytest.mark.parametrize("name", ["a.b", "a-b", "a_b"])
def test_reports_are_read_by_the_exact_name(name):
    from core.agents.features.software.public import software_reports

    identity = computer("1.0", name=name.upper())
    other = computer("2.0", name="axb")
    found = software_reports([name, "not a name"])
    assert found[identity.pk].versions == {name: "1.0"}
    assert found[other.pk].versions == {} and found[other.pk].is_ready
    report(other, "")
    assert software_reports([])[other.pk].versions == {}
