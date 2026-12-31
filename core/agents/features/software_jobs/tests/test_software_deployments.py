"""Requests as the Deployments page shows them: the list, the computers of one, and asking again for what failed."""

from __future__ import annotations

import uuid
from datetime import datetime

import pytest
from django.utils import timezone

from core.agents.features.commands.tests.conftest import make_agent
from core.agents.features.software_jobs import application
from core.agents.models import AgentCommand, AgentIdentity, SoftwareBatch, SoftwareJob, SoftwarePackage
from core.labs.models import Equipment

from .conftest import BATCHES, install, post_batch, remove, set_software
from .test_software_jobs import counts, finish, run  # noqa: F401 - run is a fixture

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("signing_key", "catalog")]


def get(client, path=""):
    response = client.get(BATCHES + path)
    assert response.status_code == 200, response.json()
    return response.json()["data"]


def retry(client, batch_id, key=None):
    return client.post(f"{BATCHES}/{batch_id}/actions/retry", HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()))


@pytest.fixture
def failed(run, operator_client, ready_agent, other_agent):  # noqa: F811
    """7zip failed on the first computer and removing "old" on the second one; the rest worked."""
    data = run(post_batch, operator_client, [ready_agent[0], other_agent[0]], [install(), remove("old")]).json()
    finish(run, ready_agent, "failed")
    finish(run, ready_agent)
    finish(run, other_agent)
    finish(run, other_agent, "failed")
    return data["data"]["id"]


def test_a_request_says_what_for_whom_and_how_it_goes(run, operator, operator_client, ready_agent, other_agent):  # noqa: F811
    SoftwarePackage.objects.filter(name="7zip").update(title="7-Zip")
    run(post_batch, operator_client, [ready_agent[0], other_agent[0]], [install(), remove("old")])
    batch = get(operator_client)[0]
    assert batch["state"] == {"value": "running", "label": "In progress"}
    assert [(item["action"]["value"], item["title"], item["version"]) for item in batch["changes"]] == [
        ("install_software", "7-Zip", "23.1.0"),
        ("remove_software", "", ""),
    ]
    assert (batch["computer_count"], batch["equipment"], batch["rule_id"]) == (2, None, None)
    assert batch["created_by"]["id"] == operator.pk and batch["can_retry"] is False
    for _ in range(2):
        finish(run, ready_agent)
        finish(run, other_agent)
    batch = get(operator_client)[0]
    assert (batch["state"]["value"], counts(batch)) == ("succeeded", {"succeeded": 2})


def test_a_request_for_one_computer_names_it(operator_client, ready_agent):
    post_batch(operator_client, [ready_agent[0]], [install()])
    batch = get(operator_client)[0]
    assert batch["equipment"]["id"] == ready_agent[0].equipment_id
    assert (batch["state"]["value"], counts(batch)) == ("waiting", {"waiting": 1})


def test_the_list_can_be_narrowed(run, operator, operator_client, ready_agent, failed):  # noqa: F811
    Equipment.objects.filter(pk=ready_agent[0].equipment_id).update(name="Microscope PC")
    waiting = post_batch(operator_client, [make_agent()[0]], [install("scope", "2.0")]).json()["data"]["id"]
    cancelled = post_batch(operator_client, [ready_agent[0]], [install("driver", "1.0.0")]).json()["data"]["id"]
    operator_client.post(f"{BATCHES}/{cancelled}/actions/cancel")

    def ids(query):
        return [item["id"] for item in get(operator_client, f"?{query}")]

    assert ids("") == [cancelled, waiting, failed]
    assert ids("states=failed") == [failed]
    assert ids("states=running,waiting") == [waiting]
    assert ids("states=cancelled") == [cancelled]
    assert ids("states=succeeded") == []
    assert ids("q=7ZIP") == [failed]
    assert ids("q=microscope") == [cancelled, failed]
    assert ids("origin=rule") == [] and len(ids("origin=operator")) == 3
    for query in ("states=nothing", "states=failed,failed", "origin=x", "state=failed"):
        assert operator_client.get(f"{BATCHES}?{query}").status_code == 400, query


def test_the_list_does_not_grow_with_the_rows(operator_client, django_assert_num_queries):
    from core.agents.features.software_jobs.queries import BatchPages, list_software_batches

    for _ in range(3):
        identities = [make_agent()[0] for _ in range(3)]
        post_batch(operator_client, identities, [install(), remove("old")])
        post_batch(operator_client, identities[:1], [install("driver", "1.0.0")])
    with django_assert_num_queries(5):
        assert len(BatchPages(list_software_batches(states=["waiting"]))[:50]) == 6


def test_the_computers_of_a_request(run, operator_client, bench, ready_agent, other_agent, request):  # noqa: F811
    offline = make_agent()[0]
    AgentIdentity.objects.filter(pk=offline.pk).update(service_last_seen_at=None, last_seen_at=None)
    booking = request.getfixturevalue("booking_in_progress")
    agents = [ready_agent[0], other_agent[0], offline]
    batch = run(post_batch, operator_client, agents, [install(), remove("old")]).json()["data"]["id"]
    finish(run, other_agent, "failed")
    finish(run, other_agent)
    rows = {row["agent_id"]: row for row in get(operator_client, f"/{batch}/computers")}
    in_use, done, away = (rows[item.pk] for item in agents)
    assert (in_use["state"]["value"], in_use["waits_for"]["value"]) == ("waiting", "computer_in_use")
    assert datetime.fromisoformat(in_use["booking_ends_at"]) == booking.ends_at
    assert (away["state"]["value"], away["waits_for"]["value"]) == ("waiting", "computer_offline")
    assert done["state"]["value"] == "failed" and done["waits_for"] is None and done["completed_at"]
    assert [job["package_name"] for job in done["jobs"]] == ["7zip", "old"]
    assert done["jobs"][0]["command"]["status"]["value"] == "failed"
    assert [row["agent_id"] for row in get(operator_client, f"/{batch}/computers?state=failed")] == [other_agent[0].pk]
    assert operator_client.get(f"{BATCHES}/{uuid.uuid4()}/computers").status_code == 404
    assert operator_client.get(f"{BATCHES}/{batch}/computers?q=x").status_code == 400


# --- Asking again -------------------------------------------------------------------------------------------------


def test_retry_asks_only_for_what_failed(run, operator_client, ready_agent, other_agent, failed):  # noqa: F811
    assert get(operator_client, f"/{failed}")["can_retry"] is True
    response = run(retry, operator_client, failed)
    assert response.status_code == 200, response.json()
    batch = response.json()["data"]
    assert batch["id"] != failed and batch["is_booking_override"] is False
    jobs = SoftwareJob.objects.filter(batch_id=batch["id"])
    assert set(jobs.values_list("agent_id", "action", "package_name", "version")) == {
        (ready_agent[0].pk, "install_software", "7zip", "23.1.0"),
        (other_agent[0].pk, "remove_software", "old", ""),
    }
    assert jobs.filter(status="started").count() == 2
    assert get(operator_client, f"/{failed}")["can_retry"] is False
    second = retry(operator_client, failed)
    assert (second.status_code, second.json()["error"]["code"]) == (409, "nothing_to_retry")


def test_the_same_key_retries_once(operator_client, failed):
    key = str(uuid.uuid4())
    first, again = (retry(operator_client, failed, key=key) for _ in range(2))
    assert first.json()["data"]["id"] == again.json()["data"]["id"]
    assert SoftwareBatch.objects.count() == 2
    assert operator_client.post(f"{BATCHES}/{failed}/actions/retry").status_code == 400  # needs a key


def test_a_retry_that_was_cancelled_leaves_the_failure_open(operator_client, failed):
    batch = retry(operator_client, failed).json()["data"]["id"]
    operator_client.post(f"{BATCHES}/{batch}/actions/cancel")
    assert get(operator_client, f"/{failed}")["can_retry"] is True


def test_what_was_cancelled_is_not_retried(operator_client, ready_agent):
    batch = post_batch(operator_client, [ready_agent[0]], [install()]).json()["data"]["id"]
    operator_client.post(f"{BATCHES}/{batch}/actions/cancel")
    assert get(operator_client, f"/{batch}")["can_retry"] is False
    assert retry(operator_client, batch).status_code == 409
    assert retry(operator_client, uuid.uuid4()).status_code == 404


def test_a_retry_carries_no_override(run, operator_client, ready_agent, booking_in_progress):  # noqa: F811
    batch = run(
        post_batch, operator_client, [ready_agent[0]], [install()], is_booking_override=True, reason="Agreed"
    ).json()["data"]["id"]
    finish(run, ready_agent, "failed")
    again = run(retry, operator_client, batch).json()["data"]
    assert again["is_booking_override"] is False and again["state"]["value"] == "waiting"
    assert application.start_waiting_jobs() == 0


def test_a_command_the_signer_refused_counts_as_failed(operator_client, ready_agent):
    batch = post_batch(operator_client, [ready_agent[0]], [install()]).json()["data"]["id"]
    assert application.start_waiting_jobs() == 1
    AgentCommand.objects.update(status="cancelled", completed_at=timezone.now(), result_code="refused_at_signing")
    assert get(operator_client, f"/{batch}")["state"]["value"] == "failed"


def test_two_failures_of_one_package_are_one_until_it_works(run, operator_client, ready_agent, failed):  # noqa: F811
    from core.agents.features.software_jobs.queries import failed_jobs

    run(post_batch, operator_client, [ready_agent[0]], [install()])
    finish(run, ready_agent, "failed")
    mine = failed_jobs().filter(agent=ready_agent[0])
    assert mine.count() == 1
    set_software(ready_agent[0], [("chocolatey", "2.5.1")])
    run(post_batch, operator_client, [ready_agent[0]], [install("7ZIP")])
    finish(run, ready_agent)
    assert mine.count() == 0
