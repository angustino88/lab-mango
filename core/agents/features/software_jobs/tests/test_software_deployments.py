"""Requests as the Deployments page shows them: the list, the computers of one, and asking again for what failed."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest
from django.utils import timezone

from core.agents.features.commands.public import QueueCommandInput, queue_command
from core.agents.features.commands.tests.conftest import make_agent
from core.agents.features.software_jobs import application
from core.agents.features.software_jobs.queries import recent_failures
from core.agents.features.software_rules.application import apply_rules
from core.agents.models import (
    AgentCommand,
    AgentIdentity,
    SoftwareBatch,
    SoftwareJob,
    SoftwarePackage,
    SoftwareRelease,
)
from core.labs.models import BenchBooking, BookingStatus, Equipment
from tests.factories import BenchBookingFactory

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
    SoftwarePackage.objects.filter(name="scope").update(title="Oscilloscope tools")
    assert ids("q=oscillo") == [waiting]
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


JOBS_AS = {
    "waiting": {"status": "waiting"},
    "cancelled": {"status": "cancelled"},
    "rule_changed": {"status": "not_started", "result_code": "rule_changed"},
    "not_started": {"status": "not_started", "result_code": "software_not_ready"},
    "succeeded": {"command": "succeeded"},
    "running": {"command": "acked"},
    "failed": {"command": "failed"},
    "never_collected": {"command": "expired"},
}


@pytest.mark.parametrize(
    ("first", "second", "state"),
    [
        ("succeeded", "failed", "failed"),
        ("succeeded", "not_started", "failed"),
        ("failed", "waiting", "waiting"),
        ("failed", "never_collected", "waiting"),
        ("succeeded", "never_collected", "waiting"),
        ("waiting", "running", "running"),
        ("succeeded", "rule_changed", "cancelled"),
        ("cancelled", "failed", "failed"),
        ("succeeded", "succeeded", "succeeded"),
    ],
)
def test_the_worst_job_decides_everywhere(operator, operator_client, first, second, state):
    batch, identity, now = SoftwareBatch.objects.create(created_by=operator), make_agent()[0], timezone.now()
    for position, how in enumerate((first, second)):
        values = dict(JOBS_AS[how])
        if status := values.pop("command", None):
            is_open = status == "acked"
            values["status"] = "started"
            values["command"] = AgentCommand.objects.create(
                agent=identity,
                action="install_software",
                status=status,
                created_by=operator,
                expires_at=now + timedelta(minutes=5),
                dispatched_at=now,
                acked_at=now,
                completed_at=None if is_open else now,
            )
        elif values["status"] != "waiting":
            values["completed_at"] = now
        SoftwareJob.objects.create(
            batch=batch,
            agent=identity,
            position=position,
            action="remove_software",
            package_name=f"p{position}",
            created_at=now,
            **values,
        )
    assert get(operator_client, f"/{batch.pk}")["state"]["value"] == state
    assert [row["state"]["value"] for row in get(operator_client, f"/{batch.pk}/computers")] == [state]
    assert counts(get(operator_client)[0]) == {state: 1}
    for value in ("running", "waiting", "failed", "cancelled", "succeeded"):
        assert len(get(operator_client, f"?states={value}")) == (value == state), value


def test_nobody_reads_here_who_booked_a_computer(operator_client, booking_in_progress, ready_agent):
    batch = post_batch(operator_client, [ready_agent[0]], [install()]).json()["data"]["id"]
    application.start_waiting_jobs()
    package = SoftwarePackage.objects.get(name="7zip").pk
    for path in (
        BATCHES,
        f"{BATCHES}/{batch}",
        f"{BATCHES}/{batch}/computers",
        "/api/software-jobs",
        "/api/software-computers",
        "/api/software-packages",
        f"/api/software-packages/{package}",
        "/api/software-overview",
    ):
        response = operator_client.get(path)
        assert response.status_code == 200, path
        assert "booking-holder" not in response.content.decode(), path
        assert booking_in_progress.booking_code not in response.content.decode(), path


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


def open_failures(agent):
    found = recent_failures(since=timezone.now() - timedelta(days=1))
    return [(item.package_name, item.version) for item in found if agent.pk in item.agent_ids]


def test_two_failures_of_one_package_are_one_until_it_works(run, operator_client, ready_agent, failed):  # noqa: F811
    run(post_batch, operator_client, [ready_agent[0]], [install()])
    finish(run, ready_agent, "failed")
    assert open_failures(ready_agent[0]) == [("7zip", "23.1.0")]
    set_software(ready_agent[0], [("chocolatey", "2.5.1")])
    run(post_batch, operator_client, [ready_agent[0]], [install("7ZIP")])
    finish(run, ready_agent)
    assert open_failures(ready_agent[0]) == []


def test_another_package_does_not_solve_a_failure(operator_client, ready_agent, failed):
    post_batch(operator_client, [ready_agent[0]], [install("driver", "1.0.0")])
    assert open_failures(ready_agent[0]) == [("7zip", "23.1.0")]
    assert get(operator_client, f"/{failed}")["can_retry"] is True


def test_a_command_from_the_computers_own_panel_solves_a_failure(run, operator, operator_client, ready_agent):  # noqa: F811
    batch = run(post_batch, operator_client, [ready_agent[0]], [install("7zip", "9.0.0")]).json()["data"]["id"]
    finish(run, ready_agent, "failed")
    assert get(operator_client, f"/{batch}")["can_retry"] is True
    run(
        queue_command,
        QueueCommandInput(
            agent_id=ready_agent[0].pk, action="install_software", package_name="7zip", version="23.1.0"
        ),
        actor=operator,
    )
    finish(run, ready_agent)
    assert open_failures(ready_agent[0]) == []
    assert get(operator_client, f"/{batch}")["can_retry"] is False
    assert retry(operator_client, batch).status_code == 409  # it would bring the old version back


@pytest.mark.parametrize(("version", "is_open"), [("23.1", False), ("9.0.0", True)])
def test_a_report_with_the_wanted_version_solves_a_failure(operator_client, ready_agent, failed, version, is_open):
    set_software(ready_agent[0], [("chocolatey", "2.5.1"), ("7Zip", version)])
    assert bool(open_failures(ready_agent[0])) is is_open


def test_a_report_without_the_package_solves_a_failed_removal(operator_client, other_agent, failed):
    set_software(other_agent[0], [("chocolatey", "2.5.1"), ("old", "1.0")])
    assert open_failures(other_agent[0]) == [("old", "")]
    set_software(other_agent[0], [], not_ready_reason="chocolatey_missing")  # says nothing about what it has
    assert open_failures(other_agent[0]) == [("old", "")]
    set_software(other_agent[0], [("chocolatey", "2.5.1")])
    assert open_failures(other_agent[0]) == []


def test_an_older_request_that_ends_later_does_not_solve_a_failure(run, operator_client, ready_agent, bench):  # noqa: F811
    now = timezone.now()
    booking = BenchBookingFactory(
        bench=bench,
        starts_at=now - timedelta(hours=1),
        ends_at=now + timedelta(hours=1),
        status=BookingStatus.IN_PROGRESS,
    )
    run(post_batch, operator_client, [ready_agent[0]], [install("7zip", "9.0.0")])
    newer = run(
        post_batch, operator_client, [ready_agent[0]], [install()], is_booking_override=True, reason="Agreed"
    ).json()["data"]["id"]
    finish(run, ready_agent, "failed")
    BenchBooking.objects.filter(pk=booking.pk).update(status=BookingStatus.COMPLETED, completed_at=now)
    assert run(application.start_waiting_jobs) == 1
    finish(run, ready_agent)
    assert open_failures(ready_agent[0]) == [("7zip", "23.1.0")]
    assert get(operator_client, f"/{newer}")["can_retry"] is True


def test_the_failure_of_a_rule_that_was_replaced_is_not_retried(run, operator_client, ready_agent):  # noqa: F811
    def save(**body):
        body = {"package_name": "7zip", "scope": "installed", **body}
        key = str(uuid.uuid4())
        return operator_client.post("/api/software-rules", body, format="json", HTTP_IDEMPOTENCY_KEY=key).json()[
            "data"
        ]

    set_software(ready_agent[0], [("chocolatey", "2.5.1"), ("7zip", "9.0.0")])
    rule = save()
    run(apply_rules)
    finish(run, ready_agent, "failed")
    batch = get(operator_client, "?origin=rule")[0]
    assert batch["can_retry"] is True
    save(version="9.0.0", replaces_id=rule["id"])
    assert get(operator_client, f"/{batch['id']}")["can_retry"] is False
    assert open_failures(ready_agent[0]) == []
    assert retry(operator_client, batch["id"]).status_code == 409


def test_what_left_the_repository_does_not_block_the_rest(run, operator_client, ready_agent):  # noqa: F811
    batch = run(post_batch, operator_client, [ready_agent[0]], [install(), install("driver", "1.0.0")]).json()
    batch = batch["data"]["id"]
    finish(run, ready_agent, "failed")
    finish(run, ready_agent, "failed")
    SoftwareRelease.objects.filter(package__name="7zip").update(is_listed=False)
    again = retry(operator_client, batch)
    assert [item["package_name"] for item in again.json()["data"]["changes"]] == ["driver"]
    operator_client.post(f"{BATCHES}/{again.json()['data']['id']}/actions/cancel")
    SoftwareRelease.objects.update(is_listed=False)
    assert get(operator_client, f"/{batch}")["can_retry"] is False
    assert retry(operator_client, batch).status_code == 409


def test_a_computer_without_its_agent_is_not_retried(operator_client, ready_agent, other_agent, failed):
    AgentIdentity.objects.filter(pk=ready_agent[0].pk).update(state="revoked")
    batch = retry(operator_client, failed).json()["data"]
    assert (batch["computer_count"], batch["equipment"]["id"]) == (1, other_agent[0].equipment_id)
    operator_client.post(f"{BATCHES}/{batch['id']}/actions/cancel")
    AgentIdentity.objects.update(state="revoked")
    assert get(operator_client, f"/{failed}")["can_retry"] is False


def test_a_retry_takes_no_input(operator_client, failed):
    path = f"{BATCHES}/{failed}/actions/retry"
    for body in ({"is_booking_override": True}, {"agent_ids": [1]}):
        response = operator_client.post(path, body, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
        assert response.status_code == 422, response.json()
    assert SoftwareBatch.objects.count() == 1
    assert operator_client.post(path, {}, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4())).status_code == 200


# --- What somebody wrote into the database ------------------------------------------------------------------------


def assert_not_retried(client, batch_id):
    before = SoftwareJob.objects.count()
    assert get(client, f"/{batch_id}")["can_retry"] is False
    assert retry(client, batch_id).status_code == 409
    assert SoftwareJob.objects.count() == before


@pytest.mark.parametrize("code", ["", "waited_too_long"])
def test_a_job_nobody_asked_for_is_not_retried(operator_client, ready_agent, code):
    batch = post_batch(operator_client, [ready_agent[0]], [install()]).json()["data"]["id"]
    SoftwareJob.objects.update(package_name="driver", version="1.0.0", request_mac="f" * 64)
    assert application.start_waiting_jobs() == 0
    if code:  # as if the server had given up a genuine job
        SoftwareJob.objects.update(result_code=code, request_mac="f" * 64)
    assert get(operator_client, f"/{batch}")["state"]["value"] == "failed"
    assert_not_retried(operator_client, batch)


@pytest.mark.parametrize(
    "change",
    [
        {"action": "remove_software", "package_name": "notepad", "version": ""},
        {"package_name": "driver", "version": "1.0.0"},
        {"agent": True},
    ],
)
def test_a_failed_job_changed_afterwards_is_not_retried(run, operator_client, ready_agent, change):  # noqa: F811
    batch = run(post_batch, operator_client, [ready_agent[0]], [install()]).json()["data"]["id"]
    finish(run, ready_agent, "failed")
    change = {**change, "agent": make_agent()[0]} if "agent" in change else change
    SoftwareJob.objects.update(**change)
    assert_not_retried(operator_client, batch)


def test_a_job_that_was_given_up_is_retried_but_cannot_be_brought_back(operator_client, ready_agent):
    batch = post_batch(operator_client, [ready_agent[0]], [install()]).json()["data"]["id"]
    set_software(ready_agent[0], [], not_ready_reason="chocolatey_missing")
    assert application.start_waiting_jobs() == 0
    assert get(operator_client, f"/{batch}")["can_retry"] is True
    set_software(ready_agent[0], [("chocolatey", "2.5.1")])
    SoftwareJob.objects.update(status="waiting", completed_at=None)
    assert application.start_waiting_jobs() == 0
    assert SoftwareJob.objects.get().result_code == "not_requested_here"
    assert_not_retried(operator_client, batch)


def test_a_job_taken_away_from_its_rule_does_not_start(operator_client, ready_agent):
    """Or it would run although its rule is paused."""
    set_software(ready_agent[0], [("chocolatey", "2.5.1"), ("7zip", "9.0.0")])
    body = {"package_name": "7zip", "scope": "installed"}
    operator_client.post("/api/software-rules", body, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert apply_rules() == 1
    SoftwareBatch.objects.update(rule=None)
    assert application.start_waiting_jobs() == 0
    assert SoftwareJob.objects.get().result_code == "not_requested_here"


def test_a_cancelled_job_shown_as_failed_is_not_retried(operator_client, ready_agent):
    batch = post_batch(operator_client, [ready_agent[0]], [install()]).json()["data"]["id"]
    operator_client.post(f"{BATCHES}/{batch}/actions/cancel")
    SoftwareJob.objects.update(status="not_started", cancelled_by=None, result_code="waited_too_long")
    assert_not_retried(operator_client, batch)
