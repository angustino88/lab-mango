"""What the Software page reads: packages compared with several computers, the computers, the catalog."""

from __future__ import annotations

import pytest

from core.agents.features.commands.tests.conftest import make_agent
from core.agents.models import AgentIdentity

from .conftest import set_software

PACKAGES = "/api/software-packages"
COMPUTERS = "/api/software-computers"
pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("catalog")]


@pytest.fixture
def two(ready_agent):
    """The first has an old 7zip, the second the newest one and a driver."""
    first, second = ready_agent[0], make_agent()[0]
    set_software(first, [("7Zip", "9.0.0"), ("local-tool", "1.0")])
    set_software(second, [("7zip", "23.1.0"), ("driver", "2.0.0")])
    return first, second


def names(client, query):
    response = client.get(f"{PACKAGES}?{query}")
    assert response.status_code == 200, response.json()
    return [item["name"] for item in response.json()["data"]]


def test_packages_say_which_computers_have_them(operator_client, two):
    first, second = two
    rows = {
        row["name"]: row for row in operator_client.get(f"{PACKAGES}?agent_ids={first.pk},{second.pk}").json()["data"]
    }
    assert rows["7zip"]["computers"] == [
        {"agent_id": first.pk, "version": "9.0.0", "has_update": True},
        {"agent_id": second.pk, "version": "23.1.0", "has_update": False},
    ]
    assert rows["scope"]["computers"] == []
    assert "labmango" not in rows
    assert all(row["computers"] == [] for row in operator_client.get(PACKAGES).json()["data"])


@pytest.mark.parametrize(
    ("who", "presence", "expected"),
    [
        ("both", "installed", ["7zip", "driver"]),
        ("both", "not_installed", ["driver", "scope"]),
        ("both", "update_available", ["7zip"]),
        ("second", "installed", ["7zip", "driver"]),
        ("second", "not_installed", ["scope"]),
        ("second", "update_available", []),
    ],
)
def test_packages_by_what_the_computers_have(operator_client, two, who, presence, expected):
    ids = ",".join(str(item.pk) for item in (two if who == "both" else two[1:]))
    assert names(operator_client, f"agent_ids={ids}&presence={presence}") == expected


def test_a_computer_without_a_report_has_nothing(operator_client, two):
    silent, _ = make_agent()
    query = f"agent_ids={two[0].pk},{silent.pk}&presence="
    assert names(operator_client, f"{query}not_installed") == ["7zip", "driver", "scope"]
    assert names(operator_client, f"{query}installed&q=zip") == ["7zip"]


@pytest.mark.parametrize("query", ["presence=x", "agent_ids=1&presence=x", "agent_ids=a", "agent_ids=1,1"])
def test_a_wrong_query_is_refused(operator_client, query):
    assert operator_client.get(f"{PACKAGES}?{query}").status_code == 400


def test_the_package_page_reads_every_report_once(operator_client, two, django_assert_max_num_queries):
    from core.agents.features.software.queries import compare_software_packages

    with django_assert_max_num_queries(6):  # with the reports and rules behind the numbers of the whole lab
        compare_software_packages(agent_ids=[item.pk for item in two], presence="update_available")[0:50]


def test_computers_say_whether_they_are_ready(operator_client, two):
    first, second = two
    set_software(second, not_ready_reason="chocolatey_missing")
    silent, _ = make_agent()
    make_agent(state=AgentIdentity.State.REVOKED)
    rows = {row["agent_id"]: row for row in operator_client.get(COMPUTERS).json()["data"]}
    assert set(rows) == {first.pk, second.pk, silent.pk}
    assert rows[first.pk]["not_ready_reason"] is None and rows[first.pk]["reported_at"]
    assert rows[second.pk]["not_ready_reason"]["value"] == "chocolatey_missing"
    assert rows[silent.pk]["reported_at"] is None
    assert rows[first.pk]["health"]["value"] == "online" and rows[silent.pk]["health"]["value"] == "offline"
    found = operator_client.get(f"{COMPUTERS}?q={first.equipment.sku.lower()}").json()["data"]
    assert [row["agent_id"] for row in found] == [first.pk]
    chosen = operator_client.get(f"{COMPUTERS}?agent_ids={silent.pk}").json()["data"]
    assert [row["agent_id"] for row in chosen] == [silent.pk]


def test_the_catalog_says_how_fresh_it_is(operator_client):
    data = operator_client.get("/api/software-catalog").json()["data"]
    assert data["is_configured"] is True and data["synced_at"] and data["error_code"] == ""
