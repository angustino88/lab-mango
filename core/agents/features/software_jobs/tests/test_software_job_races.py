"""Software jobs when two things happen at once, and the limits and turns the other tests leave open."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic

import pytest
from django.conf import settings as django_settings
from django.db import close_old_connections, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from config.celery_app import app
from core.agents.features.commands.application import RATE_LIMIT_COUNT, reconcile_commands, report_command
from core.agents.features.commands.contracts import CommandReportInput, QueueCommandInput
from core.agents.features.commands.exceptions import CommandAlreadyOpen, IllegalCommandReport
from core.agents.features.commands.tests.conftest import client_for, make_agent, make_user
from core.agents.features.commands.tests.test_restart_commands import CLAIM, agent_post, create, error_code
from core.agents.features.software_jobs import application, tasks
from core.agents.models import AgentCommand, SoftwareBatch, SoftwareJob
from core.labs.models import BenchBooking, BookingStatus
from tests.factories import BenchBookingFactory

from .conftest import BATCHES, install, post_batch, remove, set_software
from .test_software_jobs import finish, run, states  # noqa: F401 - run is a fixture

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("signing_key", "catalog")]
two_connections = pytest.mark.django_db(transaction=True)
WAIT = 20


def in_thread(function, *args, **kwargs):
    close_old_connections()
    try:
        return function(*args, **kwargs)
    finally:
        connection.close()


def wait_until_blocking():
    """Return once another connection waits for a lock of this one."""
    deadline = monotonic() + WAIT
    with connection.cursor() as cursor:
        while monotonic() < deadline:
            cursor.execute(
                "SELECT 1 FROM pg_locks WHERE NOT granted AND pg_backend_pid() = ANY(pg_blocking_pids(pid))"
            )
            if cursor.fetchone():
                return
    raise AssertionError("nothing waits for this transaction")


@pytest.fixture
def race(monkeypatch):
    """Run ``first`` up to the end of ``step`` (its transaction stays open), let ``second`` run into its locks, then
    let both finish. Returns both results; an exception is a result."""

    def call(step, first, second):
        reached = Event()
        original = getattr(application, step)

        def paused(*args, **kwargs):
            result = original(*args, **kwargs)
            if not reached.is_set():
                reached.set()
                wait_until_blocking()
            return result

        monkeypatch.setattr(application, step, paused)
        with ThreadPoolExecutor(max_workers=2) as pool:
            one = pool.submit(in_thread, first)
            assert reached.wait(timeout=WAIT)
            two = pool.submit(in_thread, second)
            return [item.exception(timeout=WAIT) or item.result() for item in (one, two)]

    return call


@pytest.fixture
def two_waiting(operator, ready_agent):
    """A batch of two jobs on one computer that no worker has looked at yet."""
    batch = SoftwareBatch.objects.create(created_by=operator)
    now = timezone.now()
    for position, name in enumerate(("first", "second")):
        job = SoftwareJob(
            batch=batch,
            agent=ready_agent[0],
            position=position,
            action="remove_software",
            package_name=name,
            created_at=now,
        )
        job.request_mac = application.job_mac(job)
        job.save()
    return batch


# --- At the same time ---------------------------------------------------------------------------------------------


@two_connections
def test_two_workers_start_one_job(race, ready_agent, two_waiting):
    agent_id = ready_agent[0].pk

    def start():
        return application.start_next_job(agent_id)

    assert race("queue_command", start, start) == [True, False]
    assert states(ready_agent[0]) == [("first", "running"), ("second", "waiting")]
    assert AgentCommand.objects.count() == 1


@two_connections
@pytest.mark.parametrize("what", ["job", "batch"])
def test_a_cancel_during_the_start_cancels_the_command(race, operator, ready_agent, two_waiting, what):
    def cancel():
        if what == "batch":
            application.cancel_software_batch(two_waiting.pk, actor=operator)
        else:
            application.cancel_software_job(two_waiting.jobs.get(position=0).pk, actor=operator)

    assert race("queue_command", lambda: application.start_next_job(ready_agent[0].pk), cancel) == [True, None]
    first = SoftwareJob.objects.select_related("command").get(position=0)
    assert (first.status, first.command.status, first.command.cancelled_by) == ("started", "cancelled", operator)
    # One job: the next gets its turn. The whole batch: nothing is left.
    second = {"job": "running", "batch": "not_completed"}[what]
    assert states(ready_agent[0]) == [("first", "not_completed"), ("second", second)]


@two_connections
@pytest.mark.parametrize("what", ["job", "batch"])
def test_a_start_during_the_cancel_does_not_start_that_job(race, operator, ready_agent, two_waiting, what):
    def cancel():
        if what == "batch":
            application.cancel_software_batch(two_waiting.pk, actor=operator)
        else:
            application.cancel_software_job(two_waiting.jobs.get(position=0).pk, actor=operator)

    started = race("_cancel", cancel, lambda: application.start_next_job(ready_agent[0].pk))
    assert started == [None, what == "job"]
    assert SoftwareJob.objects.get(position=0).status == "cancelled"
    assert [command.params for command in AgentCommand.objects.all()] == (
        [{"package_name": "second"}] if what == "job" else []
    )


@two_connections
@pytest.mark.parametrize("is_job_first", [True, False])
def test_a_job_and_a_command_of_an_operator_share_the_computer(race, operator, ready_agent, two_waiting, is_job_first):
    agent_id = ready_agent[0].pk

    @transaction.atomic
    def by_hand():
        command = QueueCommandInput(agent_id=agent_id, action="list_processes")
        return application.queue_command(command, actor=operator).action

    def start():
        return application.start_next_job(agent_id)

    if is_job_first:
        started, refused = race("queue_command", start, by_hand)
        assert started is True and isinstance(refused, CommandAlreadyOpen)
    else:
        assert race("queue_command", by_hand, start) == ["list_processes", False]
    assert states(ready_agent[0]) == [("first", "running" if is_job_first else "waiting"), ("second", "waiting")]
    assert AgentCommand.objects.count() == 1


@two_connections
@pytest.mark.parametrize("is_computer_first", [True, False])
def test_a_command_is_cancelled_or_begun_but_not_both(race, operator, ready_agent, two_waiting, is_computer_first):
    identity, key = ready_agent
    assert application.start_next_job(identity.pk)
    assert agent_post(identity, key, CLAIM).status_code == 200
    begin = CommandReportInput(command_id=AgentCommand.objects.get().pk, status="acked")

    def cancel():
        application.cancel_software_batch(two_waiting.pk, actor=operator)

    if is_computer_first:
        report_command(identity, begin)
        cancel()
        assert states(identity) == [("first", "running"), ("second", "not_completed")]
    else:
        cancelled, begun = race("_lock_commands", cancel, lambda: report_command(identity, begin))
        assert cancelled is None and isinstance(begun, IllegalCommandReport)
        assert states(identity) == [("first", "not_completed"), ("second", "not_completed")]


@two_connections
def test_reconcile_does_not_wait_for_a_command_that_is_being_cancelled(operator, ready_agent, two_waiting):
    application.start_next_job(ready_agent[0].pk)
    late = AgentCommand.objects.get().expires_at
    with transaction.atomic():
        AgentCommand.objects.select_for_update().get()
        with ThreadPoolExecutor(max_workers=1) as pool:
            assert pool.submit(in_thread, reconcile_commands, now=late).result(timeout=WAIT)["expired"] == 0
    assert reconcile_commands(now=late)["expired"] == 1


@two_connections
@pytest.mark.parametrize("what", ["job", "batch"])
def test_a_command_that_expires_during_the_cancel_does_not_come_back(
    monkeypatch, operator, ready_agent, two_waiting, what
):
    application.start_next_job(ready_agent[0].pk)
    late = AgentCommand.objects.get().expires_at
    put_back = application._put_back

    def expires_just_now(**only):
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(in_thread, reconcile_commands, now=late).result(timeout=WAIT)
        return put_back(**only)

    monkeypatch.setattr(application, "_put_back", expires_just_now)
    if what == "batch":
        application.cancel_software_batch(two_waiting.pk, actor=operator)
    else:
        application.cancel_software_job(two_waiting.jobs.get(position=0).pk, actor=operator)
    assert states(ready_agent[0])[0] == ("first", "not_completed")
    assert AgentCommand.objects.earliest("created_at").status == "cancelled"


def book_after(earlier):
    """This booking is over, and another one is in progress on its bench."""
    BenchBooking.objects.filter(pk=earlier.pk).delete()
    return BenchBookingFactory(
        bench=earlier.bench,
        starts_at=earlier.starts_at,
        ends_at=earlier.ends_at,
        status=BookingStatus.IN_PROGRESS,
        requester=make_user("next holder"),
    )


# --- Turns --------------------------------------------------------------------------------------------------------


def test_an_earlier_request_is_finished_first(run, operator_client, ready_agent):  # noqa: F811
    for changes in ([install(), remove("old")], [install("scope", "2.0")]):
        post_batch(operator_client, [ready_agent[0]], changes)
    run(application.start_waiting_jobs)
    for _ in range(3):
        finish(run, ready_agent)
    done = AgentCommand.objects.order_by("created_at").values_list("params__package_name", flat=True)
    assert list(done) == ["7zip", "old", "scope"]


def test_an_override_is_only_for_a_booking_known_when_it_was_requested(
    operator_client, ready_agent, booking_in_progress
):
    post_batch(operator_client, [ready_agent[0]], [install()], is_booking_override=True, reason="Asked the holder")
    assert SoftwareJob.objects.get().override_booking_id == booking_in_progress.pk
    book_after(booking_in_progress)
    assert application.start_waiting_jobs() == 0


def test_an_override_ends_with_the_booking_it_was_for(run, request, operator_client, ready_agent):  # noqa: F811
    first = request.getfixturevalue("booking_in_progress")
    run(
        post_batch, operator_client, [ready_agent[0]], [install()], is_booking_override=True, reason="Asked the holder"
    )
    assert AgentCommand.objects.get().override_active_session is True
    # The computer has not collected it yet when the next booking begins, one that was made with a start in the past.
    book_after(first)
    identity, key = ready_agent
    assert run(agent_post, identity, key, CLAIM).json()["data"] == []
    assert states(identity) == [("7zip", "waiting")]
    assert application.start_waiting_jobs() == 0


def test_an_override_does_not_wait_behind_jobs_that_have_none(
    monkeypatch, operator_client, ready_agent, booking_in_progress
):
    monkeypatch.setattr(application, "TRIES_PER_RUN", 1)
    post_batch(operator_client, [ready_agent[0]], [install("scope", "2.0")])
    post_batch(operator_client, [ready_agent[0]], [install()], is_booking_override=True, reason="Asked the holder")
    assert application.start_waiting_jobs() == 1
    assert dict(states(ready_agent[0])) == {"scope": "waiting", "7zip": "running"}


def test_a_refused_signature_brings_the_next_job(run, operator, operator_client, ready_agent):  # noqa: F811
    post_batch(operator_client, [ready_agent[0]], [install(), remove("old")])
    operator.groups.clear()
    run(application.start_waiting_jobs)
    assert [command.result_code for command in AgentCommand.objects.all()] == ["refused_at_signing"] * 2


def test_a_batch_is_accepted_while_the_broker_is_down(run, monkeypatch, operator_client, ready_agent):  # noqa: F811
    def broker_is_down(*args):
        raise ConnectionError

    monkeypatch.setattr(tasks.start_next_jobs_task, "delay", broker_is_down)
    assert run(post_batch, operator_client, [ready_agent[0]], [install()]).status_code == 201
    assert application.start_waiting_jobs() == 1


def test_a_lost_message_neither_fails_the_report_nor_loses_the_job(
    run,  # noqa: F811
    monkeypatch,
    operator_client,
    ready_agent,
):
    run(post_batch, operator_client, [ready_agent[0]], [install(), remove("old")])

    def broker_is_down(*args):
        raise ConnectionError

    monkeypatch.setattr(tasks.start_next_jobs_task, "delay", broker_is_down)
    finish(run, ready_agent)  # asserts 200
    assert states(ready_agent[0]) == [("7zip", "succeeded"), ("old", "waiting")]
    entry = django_settings.CELERY_BEAT_SCHEDULE["agent-software-jobs-start"]
    app.loader.import_default_modules()
    assert app.tasks[entry["task"]].run() == {"started": 1}
    assert states(ready_agent[0]) == [("7zip", "succeeded"), ("old", "running")]


# --- Request ------------------------------------------------------------------------------------------------------


def test_the_limits_of_a_request(operator_client):
    agents = [make_agent()[0] for _ in range(26)]
    changes = [remove(f"p{number}") for number in range(20)]
    too_many_computers = {"agent_ids": list(range(1, 52)), "changes": [remove()]}
    response = operator_client.post(BATCHES, too_many_computers, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()))
    assert response.status_code == 422
    assert [item["field"] for item in response.json()["error"]["details"]] == ["agent_ids"]
    response = post_batch(operator_client, agents, changes)  # 520 jobs
    assert response.status_code == 422
    assert [item["field"] for item in response.json()["error"]["details"]] == ["changes"]
    for _ in range(2):  # 500 jobs each
        assert post_batch(operator_client, agents[:25], changes).status_code == 201
    response = post_batch(operator_client, agents[:1], [remove()])
    assert (response.status_code, error_code(response)) == (409, "too_many_waiting_jobs")


def test_only_the_operators_own_waiting_jobs_count(monkeypatch, operator, operator_client, ready_agent):
    monkeypatch.setattr(application, "MAX_WAITING_PER_OPERATOR", 1)
    assert post_batch(operator_client, [ready_agent[0]], [install()]).status_code == 201
    assert post_batch(operator_client, [ready_agent[0]], [install()]).status_code == 409
    colleague = client_for(make_user("colleague", "coord"))
    assert post_batch(colleague, [ready_agent[0]], [install()]).status_code == 201
    application.cancel_software_batch(SoftwareBatch.objects.get(created_by=operator).pk, actor=operator)
    assert post_batch(operator_client, [ready_agent[0]], [install()]).status_code == 201


def test_a_repeated_request_adds_nothing_even_after_the_jobs_ended(run, operator, operator_client, ready_agent):  # noqa: F811
    key = str(uuid.uuid4())
    first = run(post_batch, operator_client, [ready_agent[0]], [install(), remove("old")], key=key)
    run(application.cancel_software_batch, SoftwareBatch.objects.get().pk, actor=operator)
    again = run(post_batch, operator_client, [ready_agent[0]], [install(), remove("old")], key=key)
    assert (again.status_code, again["Idempotency-Replayed"]) == (201, "true")
    assert (again.json(), again["Location"]) == (first.json(), first["Location"])
    other = post_batch(operator_client, [ready_agent[0]], [install()], key=key)
    assert (other.status_code, error_code(other)) == (422, "idempotency_key_reuse")
    body = {"agent_ids": [ready_agent[0].pk], "changes": [install()]}
    without_key = operator_client.post(BATCHES, body, format="json")
    assert (without_key.status_code, error_code(without_key)) == (400, "idempotency_key_required")
    assert (SoftwareBatch.objects.count(), SoftwareJob.objects.count(), AgentCommand.objects.count()) == (1, 2, 1)


def test_busy_computers_do_not_crowd_out_a_free_one(monkeypatch, run, operator_client, ready_agent, other_agent):  # noqa: F811
    run(post_batch, operator_client, [ready_agent[0]], [install(), remove("old")])
    post_batch(operator_client, [other_agent[0]], [install()])
    monkeypatch.setattr(application, "START_BATCH", 1)
    assert application.start_waiting_jobs() == 1
    assert states(other_agent[0]) == [("7zip", "running")]


def test_an_operator_at_the_command_limit_still_gets_the_jobs_done(operator_client, ready_agent):
    for _ in range(RATE_LIMIT_COUNT):
        assert create(operator_client, make_agent()[0]).status_code == 201
    assert create(operator_client, ready_agent[0]).status_code == 429
    post_batch(operator_client, [ready_agent[0]], [install()])
    assert application.start_waiting_jobs() == 1
    assert states(ready_agent[0]) == [("7zip", "running")]


def test_a_command_a_booking_ended_does_not_count_against_the_operator(
    monkeypatch,
    run,  # noqa: F811
    request,
    operator_client,
    ready_agent,  # noqa: F811
):
    monkeypatch.setattr("core.agents.features.commands.application.RATE_LIMIT_COUNT", 1)
    run(post_batch, operator_client, [ready_agent[0]], [install()])
    request.getfixturevalue("booking_in_progress")
    run(agent_post, *ready_agent, CLAIM)
    application.start_waiting_jobs()
    assert SoftwareJob.objects.get().command is None
    assert create(operator_client, make_agent()[0]).status_code == 201


# --- Security -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "change", [{"package_name": "driver"}, {"agent": True}, {"request_mac": ""}, {"override_booking_id": 1}]
)
def test_a_job_changed_in_the_database_never_becomes_a_command(operator_client, ready_agent, other_agent, change):
    post_batch(operator_client, [ready_agent[0]], [install()])
    identity = other_agent[0] if change.pop("agent", False) else ready_agent[0]
    SoftwareJob.objects.update(agent=identity, **change)
    assert application.start_waiting_jobs() == 0
    assert SoftwareJob.objects.get().result_code == "not_requested_here"
    assert not AgentCommand.objects.exists()


def test_a_cancelled_job_brought_back_in_the_database_does_not_start(operator, operator_client, ready_agent):
    post_batch(operator_client, [ready_agent[0]], [install()])
    application.cancel_software_batch(SoftwareBatch.objects.get().pk, actor=operator)
    SoftwareJob.objects.update(status="waiting", cancelled_by=None, completed_at=None, result_code="")
    assert application.start_waiting_jobs() == 0
    assert SoftwareJob.objects.get().result_code == "not_requested_here"


def test_an_override_added_in_the_database_is_noticed(operator_client, ready_agent):
    post_batch(operator_client, [ready_agent[0]], [install()])
    SoftwareBatch.objects.update(override_active_session=True, reason="Not the operator's")
    assert application.start_waiting_jobs() == 0


def test_a_booking_that_began_meanwhile_is_not_disturbed(run, request, operator_client, ready_agent):  # noqa: F811
    run(post_batch, operator_client, [ready_agent[0]], [install()])
    request.getfixturevalue("booking_in_progress")
    identity, key = ready_agent
    assert run(agent_post, identity, key, CLAIM).json()["data"] == []
    command = AgentCommand.objects.get()
    assert (command.status, command.result_code) == ("cancelled", "booking_in_progress")
    assert states(identity) == [("7zip", "waiting")]  # after the booking


def test_a_long_queue_is_worked_off_in_parts(monkeypatch, operator_client, ready_agent):
    monkeypatch.setattr(application, "TRIES_PER_RUN", 2)
    set_software(ready_agent[0], not_ready_reason="chocolatey_missing")
    post_batch(operator_client, [ready_agent[0]], [remove(name) for name in ("a", "b", "c")])
    for waiting in (1, 0):
        assert application.start_waiting_jobs() == 0
        assert SoftwareJob.objects.filter(status="waiting").count() == waiting


# --- Queries ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/api/software-jobs", "/api/software-computers", BATCHES, "batch", "computers"])
def test_reads_do_not_grow_with_the_rows(operator, operator_client, path, django_assert_num_queries):
    def add():
        batch = (
            batches[0] if path == "computers" else SoftwareBatch.objects.create(created_by=make_user(uuid.uuid4().hex))
        )
        for _ in range(2):
            SoftwareJob.objects.create(
                batch=batch,
                agent=make_agent()[0],
                position=0,
                action="remove_software",
                package_name="old",
                created_at=timezone.now(),
            )
        return {"batch": f"{BATCHES}/{batch.pk}", "computers": f"{BATCHES}/{batch.pk}/computers"}.get(path, path)

    batches = [SoftwareBatch.objects.create(created_by=operator)]
    url = add()
    operator_client.get(url)  # warm what is cached per process
    with CaptureQueriesContext(connection) as one:
        assert operator_client.get(url).status_code == 200
    for _ in range(3):
        url = add()
    with django_assert_num_queries(len(one)):
        assert operator_client.get(url).status_code == 200


def test_cancelling_locks_the_jobs_of_a_computer_in_running_order(operator, operator_client, ready_agent):
    """In another order than ``start_next_job`` the two could wait for each other."""
    post_batch(operator_client, [ready_agent[0]], [install()])
    with CaptureQueriesContext(connection) as queries:
        application.cancel_software_batch(SoftwareBatch.objects.get().pk, actor=operator)
    locks = [q["sql"] for q in queries if q["sql"].endswith('FOR UPDATE OF "agents_softwarejob"')]
    order = ", ".join(
        f'"agents_softwarejob"."{field}" ASC' for field in ("agent_id", "created_at", "batch_id", "position")
    )
    assert len(locks) >= 2 and all(f"ORDER BY {order} FOR UPDATE" in sql for sql in locks[:2]), locks


@two_connections
def test_two_operators_retry_the_same_failures_once(race, operator, ready_agent, two_waiting):
    application.start_next_job(ready_agent[0].pk)
    now = timezone.now()
    AgentCommand.objects.update(status="failed", dispatched_at=now, acked_at=now, completed_at=now)

    def again():
        return application.retry_software_batch(two_waiting.pk, actor=operator)

    results = race("_store", again, again)
    assert [type(item).__name__ for item in results] == ["SoftwareBatch", "NothingToRetry"]
    assert SoftwareBatch.objects.count() == 2
