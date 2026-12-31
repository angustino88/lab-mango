"""The numbers of the whole lab in the package list and the computer list."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from core.agents.features.commands.tests.conftest import make_agent
from core.agents.models import AgentIdentity

from .conftest import set_software

PACKAGES = "/api/software-packages"
COMPUTERS = "/api/software-computers"
pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("catalog", "signing_key")]


@pytest.fixture
def lab(db):
    """An old 7zip on two computers, the newest one and a driver on the third, and a computer without a report."""
    first, second, third, silent = (make_agent()[0] for _ in range(4))
    for identity in (first, second):
        set_software(identity, [("7Zip", "9.0.0"), ("local-tool", "1.0"), ("labmango", "2.0")])
    set_software(third, [("7zip", "23.1.0"), ("driver", "2.0.0")])
    gone = make_agent(state=AgentIdentity.State.REVOKED)[0]
    set_software(gone, [("7zip", "9.0.0")])
    return first, second, third, silent


def rows(client, path, key):
    response = client.get(path)
    assert response.status_code == 200, response.json()
    return {row[key]: row for row in response.json()["data"]}


def numbers(client, name="7zip"):
    row = rows(client, PACKAGES, "name")[name]
    return row["installed_count"], row["outdated_count"]


def keep(client, agents=(), version=None, **extra):
    chosen = {"scope": "selected", "agent_ids": [item.pk for item in agents]} if agents else {"scope": "installed"}
    body = {"package_name": "7zip", "version": version, **chosen, **extra}
    response = client.post("/api/software-rules", body, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert response.status_code == 201, response.json()
    return response.json()["data"]


def test_a_package_says_on_how_many_computers_it_is(operator_client, lab):
    assert (numbers(operator_client), numbers(operator_client, "scope")) == ((3, 2), (0, 0))


@pytest.mark.parametrize(
    ("presence", "expected"),
    [("installed", ["7zip", "driver"]), ("not_installed", ["scope"]), ("update_available", ["7zip"])],
)
def test_packages_by_what_the_whole_lab_has(operator_client, lab, presence, expected):
    assert list(rows(operator_client, f"{PACKAGES}?presence={presence}", "name")) == expected


def test_a_version_that_a_rule_keeps_is_not_outdated(operator_client, lab):
    first, _, third, _ = lab
    rule = keep(operator_client, version="9.0.0")
    assert numbers(operator_client) == (3, 0)
    assert "7zip" not in rows(operator_client, f"{PACKAGES}?presence=update_available", "name")
    shown = rows(operator_client, PACKAGES, "name")["7zip"]["rules"]
    assert [(item["id"], item["version"], item["scope"]["value"], item["is_paused"]) for item in shown] == [
        (rule["id"], "9.0.0", "installed", False)
    ]
    keep(operator_client, [first])  # this computer follows the newest version instead
    assert numbers(operator_client) == (3, 1)
    assert [item["version"] for item in rows(operator_client, PACKAGES, "name")["7zip"]["rules"]] == ["9.0.0", None]
    operator_client.post(f"/api/software-rules/{rule['id']}/actions/end")
    assert numbers(operator_client) == (3, 2)


def test_a_computer_says_what_it_has_and_whether_it_can_be_changed(operator_client, lab, bench, booking_in_progress):
    first, second, third, silent = lab
    AgentIdentity.objects.filter(pk=second.pk).update(service_last_seen_at=timezone.now() - timedelta(days=1))
    in_use = make_agent(bench)[0]
    set_software(in_use, not_ready_reason="chocolatey_missing")
    found = rows(operator_client, COMPUTERS, "agent_id")
    assert [found[item.pk]["availability"]["value"] for item in (*lab, in_use)] == [
        "ready",
        "offline",
        "ready",
        "not_ready",
        "not_ready",
    ]
    assert [(found[item.pk]["installed_count"], found[item.pk]["outdated_count"]) for item in lab] == [
        (1, 1),
        (1, 1),
        (2, 0),
        (0, 0),
    ]
    assert found[first.pk]["booking_ends_at"] is None and found[in_use.pk]["booking_ends_at"]
    assert found[first.pk]["versions"] == []
    assert set(rows(operator_client, f"{COMPUTERS}?availability=not_ready", "agent_id")) == {silent.pk, in_use.pk}


def test_computers_compared_with_chosen_packages(operator_client, lab):
    first, second, third, silent = lab
    packages = rows(operator_client, PACKAGES, "name")
    seven, driver = packages["7zip"]["id"], packages["driver"]["id"]
    found = rows(operator_client, f"{COMPUTERS}?package_ids={seven},{driver}", "agent_id")
    assert found[first.pk]["versions"] == [{"package_id": seven, "version": "9.0.0"}]
    assert found[third.pk]["versions"] == [
        {"package_id": seven, "version": "23.1.0"},
        {"package_id": driver, "version": "2.0.0"},
    ]
    path = f"{COMPUTERS}?is_outdated="
    assert set(rows(operator_client, f"{path}true", "agent_id")) == {first.pk, second.pk}
    assert set(rows(operator_client, f"{path}false", "agent_id")) == {third.pk, silent.pk}
    assert set(rows(operator_client, f"{path}true&package_ids={driver}", "agent_id")) == {
        first.pk,
        second.pk,
        silent.pk,
    }
    assert set(rows(operator_client, f"{path}true&package_ids=999999", "agent_id")) == set()


def test_the_lists_do_not_grow_with_the_lab(operator_client, lab, django_assert_max_num_queries):
    from core.agents.features.software.queries import compare_software_computers, compare_software_packages

    for _ in range(4):
        set_software(make_agent()[0], [("7zip", "9.0.0"), ("driver", "1.0.0")])
    with django_assert_max_num_queries(5):
        compare_software_packages(presence="update_available")[0:50]
    with django_assert_max_num_queries(12):
        compare_software_computers(is_outdated=True)[0:50]
