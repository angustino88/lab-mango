"""Several packages on several computers: each computer works through its jobs one after the other."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.agents.features.commands.application import RATE_LIMIT_COUNT, reconcile_commands
from core.agents.features.commands.tests.conftest import client_for, make_agent, make_user
from core.agents.features.commands.tests.test_restart_commands import CLAIM, agent_post, create, error_code, report
from core.agents.features.software_jobs import application
from core.agents.features.software_jobs.contracts import MAX_WAIT_DAYS
from core.agents.features.software_jobs.queries import list_software_jobs
from core.agents.models import AgentCommand, AgentIdentity, SoftwareBatch, SoftwareJob, SoftwareRelease
from core.labs.models import BenchBooking, BookingStatus

from .conftest import BATCHES, JOBS, install, post_batch, remove, set_software

RESULT = {"exit_code": 0, "output": "done", "is_reboot_required": False}
pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("signing_key", "catalog")]


@pytest.fixture
def run(django_capture_on_commit_callbacks):
    """Call something and everything that follows its commit, the start of the next job included."""

    def call(function, *args, **kwargs):
        with django_capture_on_commit_callbacks(execute=True):
            return function(*args, **kwargs)

    return call


def states(agent, **filters):
    jobs = list_software_jobs(agent_id=agent.pk).filter(**filters)
    return [(job.package_name, job.state) for job in jobs]


def counts(batch):
    """How many computers of a batch are in each state, without the zeros."""
    return {state: number for state, number in batch["computer_counts"].items() if number}


def finish(run, agent_and_key, status="succeeded"):
    """The computer claims its command and finishes it."""
    identity, key = agent_and_key
    command = AgentCommand.objects.get(agent=identity, completed_at__isnull=True)
    run(agent_post, identity, key, CLAIM)
    if status == "rejected_by_agent":
        return run(report, identity, key, command, status)
    assert run(report, identity, key, command, "acked").status_code == 200
    response = run(report, identity, key, command, status, result=RESULT)
    assert response.status_code == 200, response.json()
    return response


# --- Order --------------------------------------------------------------------------------------------------------


def test_each_computer_works_through_its_packages_in_order(run, operator_client, ready_agent, other_agent):
    response = run(
        post_batch,
        operator_client,
        [ready_agent[0], other_agent[0]],
        [install("SCOPE", "2.0"), install(), remove("old")],
    )
    assert response.status_code == 201, response.json()
    batch = response.json()["data"]
    assert response["Location"].endswith(f"{BATCHES}/{batch['id']}")
    assert states(ready_agent[0]) == [("scope", "running"), ("7zip", "waiting"), ("old", "waiting")]
    first = AgentCommand.objects.get(agent=ready_agent[0])
    assert first.envelope is not None and first.params["files"][1]["name"] == "driver"

    finish(run, ready_agent)
    assert states(ready_agent[0]) == [("scope", "succeeded"), ("7zip", "running"), ("old", "waiting")]
    assert states(other_agent[0]) == [("scope", "running"), ("7zip", "waiting"), ("old", "waiting")]
    finish(run, ready_agent, "failed")  # one that fails does not hold up the next
    finish(run, ready_agent)
    assert states(ready_agent[0]) == [("scope", "succeeded"), ("7zip", "not_completed"), ("old", "succeeded")]
    shown = operator_client.get(f"{BATCHES}/{batch['id']}").json()["data"]
    assert counts(shown) == {"running": 1, "failed": 1}


def test_starting_twice_starts_one_job(run, operator_client, ready_agent):
    run(post_batch, operator_client, [ready_agent[0]], [install(), install("scope", "2.0")])
    assert application.start_next_jobs([ready_agent[0].pk]) == 0
    assert application.start_waiting_jobs() == 0
    assert AgentCommand.objects.count() == 1


def test_the_schedule_starts_what_no_message_did(operator_client, ready_agent):
    assert post_batch(operator_client, [ready_agent[0]], [install()]).status_code == 201
    assert states(ready_agent[0]) == [("7zip", "waiting")]
    assert application.start_waiting_jobs() == 1
    assert states(ready_agent[0]) == [("7zip", "running")]


def test_a_command_of_an_operator_goes_first(run, operator_client, ready_agent):
    assert run(create, operator_client, ready_agent[0], {"action": "list_processes"}).status_code == 201
    run(post_batch, operator_client, [ready_agent[0]], [install()])
    assert states(ready_agent[0]) == [("7zip", "waiting")]
    command = AgentCommand.objects.get()
    cancel = f"/api/agents/{ready_agent[0].pk}/commands/{command.pk}/actions/cancel"
    assert run(operator_client.post, cancel).status_code == 200
    assert states(ready_agent[0]) == [("7zip", "running")]


def test_one_computer_with_a_problem_does_not_stop_the_others(monkeypatch, operator_client, ready_agent, other_agent):
    post_batch(operator_client, [ready_agent[0], other_agent[0]], [install()])
    start = application.start_next_job

    def broken(agent_id):
        if agent_id == ready_agent[0].pk:
            raise RuntimeError("broken")
        return start(agent_id)

    monkeypatch.setattr(application, "start_next_job", broken)
    assert application.start_waiting_jobs() == 1
    assert states(other_agent[0]) == [("7zip", "running")]


# --- What does not start ------------------------------------------------------------------------------------------


def waits_for(client, agent):
    jobs = client.get(f"{JOBS}?agent_id={agent.pk}").json()["data"]
    return [job["waits_for"] and job["waits_for"]["value"] for job in jobs]


def test_a_computer_in_use_is_changed_after_its_booking(
    run, operator_client, ready_agent, other_agent, booking_in_progress
):
    run(post_batch, operator_client, [ready_agent[0], other_agent[0]], [install(), remove("old")])
    assert waits_for(operator_client, ready_agent[0]) == ["computer_in_use"] * 2
    assert states(other_agent[0]) == [("7zip", "running"), ("old", "waiting")]
    assert waits_for(operator_client, other_agent[0]) == [None, None]
    assert application.start_waiting_jobs() == 0
    BenchBooking.objects.update(status=BookingStatus.RESERVED)  # no longer in progress
    assert application.start_waiting_jobs() == 1
    assert states(ready_agent[0]) == [("7zip", "running"), ("old", "waiting")]


def test_a_computer_that_is_offline_is_changed_when_it_is_back(run, operator_client, ready_agent):
    AgentIdentity.objects.update(
        last_seen_at=timezone.now() - timedelta(days=2), service_last_seen_at=timezone.now() - timedelta(days=2)
    )
    run(post_batch, operator_client, [ready_agent[0]], [install()])
    assert application.start_waiting_jobs() == 0
    assert waits_for(operator_client, ready_agent[0]) == ["computer_offline"]
    AgentIdentity.objects.update(last_seen_at=timezone.now(), service_last_seen_at=timezone.now())
    assert waits_for(operator_client, ready_agent[0]) == [None]
    assert application.start_waiting_jobs() == 1


def test_a_reason_goes_ahead_during_a_booking(run, operator_client, ready_agent, booking_in_progress):
    body = {"is_booking_override": True, "reason": "The holder asked for it"}
    run(post_batch, operator_client, [ready_agent[0]], [install()], **body)
    command = AgentCommand.objects.get()
    assert command.override_active_session and command.reason == body["reason"]


def test_a_computer_that_is_not_ready_says_why(run, operator_client, ready_agent):
    set_software(ready_agent[0], not_ready_reason="chocolatey_missing")
    run(post_batch, operator_client, [ready_agent[0]], [install()])
    job = SoftwareJob.objects.get()
    assert (job.status, job.result_code) == ("not_started", "software_not_ready")
    assert "Chocolatey" in job.result_detail


def test_a_version_that_left_the_repository_does_not_stop_the_next(run, operator_client, ready_agent):
    post_batch(operator_client, [ready_agent[0]], [install(), install("scope", "2.0")])
    SoftwareRelease.objects.filter(package__name="7zip").update(is_listed=False)
    assert application.start_waiting_jobs() == 1
    assert states(ready_agent[0]) == [("7zip", "not_completed"), ("scope", "running")]
    assert SoftwareJob.objects.get(package_name="7zip").result_detail == "This version is not in the repository."


def test_a_command_the_computer_never_collected_is_sent_again(run, operator_client, ready_agent):
    batch = run(post_batch, operator_client, [ready_agent[0]], [install(), remove("old")]).json()["data"]
    first = AgentCommand.objects.get()
    AgentCommand.objects.update(expires_at=timezone.now())  # it went offline just then
    reconcile_commands()
    assert counts(operator_client.get(f"{BATCHES}/{batch['id']}").json()["data"]) == {"waiting": 1}
    assert application.start_waiting_jobs() == 1
    job = SoftwareJob.objects.get(package_name="7zip")
    assert job.command_id not in (None, first.pk)
    assert states(ready_agent[0]) == [("7zip", "running"), ("old", "waiting")]


@pytest.mark.parametrize("what", ["job", "batch"])
def test_a_job_that_waits_again_can_be_cancelled(run, operator_client, ready_agent, what):
    batch = run(post_batch, operator_client, [ready_agent[0]], [install()]).json()["data"]
    AgentCommand.objects.update(expires_at=timezone.now())
    reconcile_commands()
    job = operator_client.get(JOBS).json()["data"][0]
    assert job["can_cancel"] is True
    path = f"{JOBS}/{job['id']}" if what == "job" else f"{BATCHES}/{batch['id']}"
    assert operator_client.post(f"{path}/actions/cancel").status_code == 200
    assert SoftwareJob.objects.get().status == "cancelled"
    assert application.start_waiting_jobs() == 0


def test_a_job_whose_command_expired_long_ago_still_gets_its_place_back(run, operator_client, ready_agent):
    run(post_batch, operator_client, [ready_agent[0]], [install()])
    long_ago = timezone.now() - timedelta(days=30)  # no worker ran since
    AgentCommand.objects.update(created_at=long_ago, expires_at=long_ago + timedelta(minutes=30))
    reconcile_commands()
    SoftwareJob.objects.update(created_at=long_ago)
    application.start_waiting_jobs()
    assert SoftwareJob.objects.get().result_code == "waited_too_long"


def test_only_the_service_of_a_computer_can_take_a_job(run, operator_client, ready_agent):
    AgentIdentity.objects.update(service_last_seen_at=timezone.now() - timedelta(days=2))  # the desktop app still runs
    run(post_batch, operator_client, [ready_agent[0]], [install()])
    assert application.start_waiting_jobs() == 0
    assert waits_for(operator_client, ready_agent[0]) == ["service_stopped"]


@pytest.mark.parametrize("ending", ["timed_out", "rejected_by_agent"])
def test_a_computer_that_gave_up_gets_no_more_of_this_batch(run, operator_client, ready_agent, ending):
    run(post_batch, operator_client, [ready_agent[0]], [install(), remove("old")])
    if ending == "timed_out":
        identity, key = ready_agent
        run(agent_post, identity, key, CLAIM)
        run(report, identity, key, AgentCommand.objects.get(), "acked")
        reconcile_commands(now=timezone.now() + timedelta(minutes=61))
    else:
        finish(run, ready_agent, "rejected_by_agent")
    assert AgentCommand.objects.get().status == ending
    application.start_waiting_jobs()
    assert SoftwareJob.objects.get(package_name="old").result_code == "computer_not_answering"
    # A new request is a new try.
    run(post_batch, operator_client, [ready_agent[0]], [install()])
    assert states(ready_agent[0])[0] == ("7zip", "running")


def test_a_job_does_not_wait_for_ever(operator_client, ready_agent):
    post_batch(operator_client, [ready_agent[0]], [install()])
    AgentIdentity.objects.update(last_seen_at=None, service_last_seen_at=None)  # it never came back
    SoftwareJob.objects.update(created_at=timezone.now() - timedelta(days=MAX_WAIT_DAYS) + timedelta(minutes=1))
    application.start_waiting_jobs()
    assert SoftwareJob.objects.get().status == "waiting"
    SoftwareJob.objects.update(created_at=timezone.now() - timedelta(days=MAX_WAIT_DAYS))
    application.start_waiting_jobs()
    assert SoftwareJob.objects.get().result_code == "waited_too_long"
    assert not AgentCommand.objects.exists()


def test_a_job_that_is_too_old_does_not_start_when_the_computer_is_back(monkeypatch, operator_client, ready_agent):
    monkeypatch.setattr(application, "MAX_WAIT_DAYS", 0)
    post_batch(operator_client, [ready_agent[0]], [install()])
    assert application.start_next_job(ready_agent[0].pk) is False
    assert SoftwareJob.objects.get().result_code == "waited_too_long"


@pytest.mark.parametrize("setting", ["AGENT_COMMAND_KEY_ID", "SOFTWARE_ARTIFACTORY_TOKEN"])
def test_jobs_keep_their_place_while_a_feature_is_off(settings, operator_client, ready_agent, setting):
    post_batch(operator_client, [ready_agent[0]], [install()])
    value = getattr(settings, setting)
    setattr(settings, setting, "")
    assert application.start_waiting_jobs() == 0
    assert states(ready_agent[0]) == [("7zip", "waiting")]
    setattr(settings, setting, value)
    assert application.start_waiting_jobs() == 1


def test_an_operator_who_lost_the_right_starts_nothing(run, operator, operator_client, ready_agent):
    post_batch(operator_client, [ready_agent[0]], [install()])
    operator.groups.clear()
    run(application.start_waiting_jobs)
    command = AgentCommand.objects.get()
    assert (command.status, command.envelope) == ("cancelled", None)


# --- Cancel -------------------------------------------------------------------------------------------------------


def test_cancel_a_waiting_job_and_then_the_one_not_yet_begun(run, operator, operator_client, ready_agent):
    run(post_batch, operator_client, [ready_agent[0]], [install(), remove("old"), install("scope", "2.0")])
    first, second, _ = SoftwareJob.objects.order_by("position")
    for _ in range(2):  # repeating it changes nothing
        response = run(operator_client.post, f"{JOBS}/{second.pk}/actions/cancel")
        assert response.status_code == 200
        assert response.json()["data"]["cancelled_by"]["id"] == operator.pk
    response = run(operator_client.post, f"{JOBS}/{first.pk}/actions/cancel")
    assert response.json()["data"]["command"]["status"]["value"] == "cancelled"
    assert states(ready_agent[0]) == [("7zip", "not_completed"), ("old", "not_completed"), ("scope", "running")]


def test_a_job_that_began_or_ended_cannot_be_cancelled(run, operator_client, ready_agent):
    run(post_batch, operator_client, [ready_agent[0]], [install()])
    identity, key = ready_agent
    job = SoftwareJob.objects.get()
    run(agent_post, identity, key, CLAIM)
    run(report, identity, key, job.command, "acked")
    response = operator_client.post(f"{JOBS}/{job.pk}/actions/cancel")
    assert (response.status_code, error_code(response)) == (409, "not_cancellable")
    set_software(identity, not_ready_reason="chocolatey_missing")
    run(report, identity, key, job.command, "succeeded", result=RESULT)
    run(post_batch, operator_client, [identity], [install()])
    ended = SoftwareJob.objects.get(status="not_started")
    assert operator_client.post(f"{JOBS}/{ended.pk}/actions/cancel").status_code == 409


def test_cancel_a_batch_leaves_what_has_begun(run, operator_client, ready_agent, other_agent):
    batch = run(post_batch, operator_client, [ready_agent[0], other_agent[0]], [install(), remove("old")]).json()
    identity, key = ready_agent
    run(agent_post, identity, key, CLAIM)
    run(report, identity, key, AgentCommand.objects.get(agent=identity), "acked")
    response = run(operator_client.post, f"{BATCHES}/{batch['data']['id']}/actions/cancel")
    assert counts(response.json()["data"]) == {"running": 1, "cancelled": 1}
    assert states(identity)[0] == ("7zip", "running")


# --- Request ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ([install(version="99.0")], "changes.0.version"),
        ([install(), install("nothere", "1.0")], "changes.1.version"),
        ([install("labmango", "2.8.0")], "changes.0.package_name"),
        ([remove("Chocolatey")], "changes.0.package_name"),
        ([remove("--all")], "changes.0.package_name"),
        ([install(), remove("7ZIP")], "changes.1.package_name"),
        ([{**remove(), "version": "1.0"}], "changes.0.version"),
        ([{"action": "install_software", "package_name": "7zip"}], "changes.0.version"),
        ([], "changes"),
        ([remove(f"p{number}") for number in range(21)], "changes"),
    ],
)
def test_changes_that_make_no_sense_are_refused(operator_client, ready_agent, changes, field):
    response = post_batch(operator_client, [ready_agent[0]], changes)
    assert response.status_code == 422, response.json()
    assert field in [item["field"] for item in response.json()["error"]["details"]], response.json()
    assert not SoftwareBatch.objects.exists()


def test_every_computer_needs_an_active_agent(operator_client, ready_agent):
    revoked, _ = make_agent(state=AgentIdentity.State.REVOKED)
    response = post_batch(operator_client, [ready_agent[0], revoked], [install()])
    assert response.status_code == 422 and str(revoked.pk) in str(response.json()["error"]["details"])
    assert post_batch(operator_client, [ready_agent[0], ready_agent[0]], [install()]).status_code == 422
    assert post_batch(operator_client, [], [install()]).status_code == 422


def test_an_override_needs_a_reason(operator_client, ready_agent):
    response = post_batch(operator_client, [ready_agent[0]], [install()], is_booking_override=True, reason=" ")
    assert response.status_code == 422 and "reason" in str(response.json()["error"]["details"])


def test_the_same_key_makes_one_batch(operator_client, ready_agent):
    key = str(uuid.uuid4())
    first = post_batch(operator_client, [ready_agent[0]], [install()], key=key)
    again = post_batch(operator_client, [ready_agent[0]], [install()], key=key)
    assert again.json() == first.json() and SoftwareBatch.objects.count() == 1


def test_waiting_jobs_are_bounded(monkeypatch, operator_client, ready_agent):
    monkeypatch.setattr(application, "MAX_WAITING_PER_OPERATOR", 2)
    assert post_batch(operator_client, [ready_agent[0]], [install(), remove("old")]).status_code == 201
    response = post_batch(operator_client, [ready_agent[0]], [install()])
    assert (response.status_code, error_code(response)) == (409, "too_many_waiting_jobs")
    monkeypatch.setattr(application, "MAX_JOBS", 1)
    assert post_batch(operator_client, [ready_agent[0]], [install(), remove("old")]).status_code == 422


def test_a_batch_does_not_use_up_the_operators_commands(run, operator_client, ready_agent):
    agents = [ready_agent[0]]
    for _ in range(RATE_LIMIT_COUNT):
        identity, _ = make_agent()
        set_software(identity)
        agents.append(identity)
    run(post_batch, operator_client, agents, [install()])
    assert AgentCommand.objects.count() == RATE_LIMIT_COUNT + 1
    other, _ = make_agent()
    assert create(operator_client, other).status_code == 201


def test_commands_must_be_configured(settings, operator_client, ready_agent):
    settings.AGENT_COMMAND_KEY_ID = ""
    assert post_batch(operator_client, [ready_agent[0]], [install()]).status_code == 503


@pytest.mark.parametrize("role", ["member", None])
def test_only_lab_operators(role, operator_client, api_key_client, ready_agent):
    post_batch(operator_client, [ready_agent[0]], [install()])
    batch, job = SoftwareBatch.objects.get(), SoftwareJob.objects.get()
    paths = (
        JOBS,
        BATCHES,
        f"{BATCHES}/{batch.pk}",
        f"{BATCHES}/{batch.pk}/computers",
        "/api/software-computers",
        "/api/software-catalog",
        "/api/software-overview",
    )
    for client, status in ((client_for(make_user(f"no-operator-{role}", role)), 403), (api_key_client, 401)):
        assert post_batch(client, [ready_agent[0]], [install()]).status_code == status
        assert client.post(f"{BATCHES}/{batch.pk}/actions/cancel").status_code == status
        assert client.post(f"{BATCHES}/{batch.pk}/actions/retry", HTTP_IDEMPOTENCY_KEY="k").status_code == status
        assert client.post(f"{JOBS}/{job.pk}/actions/cancel").status_code == status
        for path in paths:
            assert client.get(path).status_code == status, path


# --- Reads --------------------------------------------------------------------------------------------------------


def test_the_list_filters_and_stays_at_two_queries(
    run, operator_client, ready_agent, other_agent, django_assert_max_num_queries
):
    batch = run(post_batch, operator_client, [ready_agent[0], other_agent[0]], [install(), remove("old")]).json()[
        "data"
    ]
    finish(run, ready_agent)
    for query, number in (
        ("", 4),
        ("?state=waiting", 1),
        ("?state=succeeded", 1),
        (f"?batch_id={batch['id']}&state=running", 2),
        (f"?agent_id={other_agent[0].pk}", 2),
        (f"?batch_id={uuid.uuid4()}", 0),
    ):
        assert operator_client.get(JOBS + query).json()["meta"]["pagination"]["count"] == number, query
    assert operator_client.get(f"{JOBS}?state=nothing").status_code == 400
    done = operator_client.get(f"{JOBS}?state=succeeded").json()["data"][0]
    assert done["has_result"] is True and done["can_cancel"] is False
    assert done["equipment"]["id"] == ready_agent[0].equipment_id
    with django_assert_max_num_queries(1):
        list(list_software_jobs()[:50])


def test_what_does_not_exist_is_not_found(operator_client):
    nothing = uuid.uuid4()
    assert operator_client.get(f"{BATCHES}/{nothing}").status_code == 404
    assert operator_client.post(f"{BATCHES}/{nothing}/actions/cancel").status_code == 404
    assert operator_client.post(f"{JOBS}/{nothing}/actions/cancel").status_code == 404


# --- Database -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("values", "constraint"),
    [
        ({"status": "started"}, "software_job_started_iff_command"),
        ({"status": "cancelled"}, "software_job_completed_iff_ended"),
        ({"version": ""}, "software_job_action_version"),
        ({"status": "gone"}, "software_job_completed_iff_ended"),
    ],
)
def test_the_database_refuses_impossible_jobs(operator_client, ready_agent, values, constraint):
    post_batch(operator_client, [ready_agent[0]], [install()])
    with pytest.raises(IntegrityError, match=constraint), transaction.atomic():
        SoftwareJob.objects.update(**values)
