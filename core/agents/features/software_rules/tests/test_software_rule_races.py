"""Software jobs and rules when two things happen at once, and at their limits: what the other tests leave open."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from time import monotonic, sleep

import pytest
from django.db import close_old_connections, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.agents.features.commands import application as commands
from core.agents.features.commands.contracts import CommandReportInput
from core.agents.features.commands.exceptions import IllegalCommandReport
from core.agents.features.commands.tests.conftest import make_agent, make_user
from core.agents.features.commands.tests.test_restart_commands import CLAIM, agent_post
from core.agents.features.software.tests.conftest import set_software
from core.agents.features.software_jobs import application as software_jobs
from core.agents.features.software_jobs import tasks as job_tasks
from core.agents.features.software_jobs.tests.conftest import install, post_batch
from core.agents.features.software_rules import application
from core.agents.features.software_rules import tasks as rule_tasks
from core.agents.features.software_rules.contracts import CreateSoftwareRuleInput
from core.agents.features.software_rules.exceptions import SoftwareRuleOverlap
from core.agents.models import (
    OPEN_COMMAND_STATUSES,
    AgentCommand,
    AgentIdentity,
    SoftwareJob,
    SoftwareRule,
    SoftwareRuleComputer,
)
from core.labs.models import BenchBooking, BookingStatus, Equipment
from tests.factories import BenchBookingFactory

from .conftest import NEWEST, computer

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("catalog", "signing_key")]
two_connections = pytest.mark.django_db(transaction=True)
WAIT = 20


@pytest.fixture(autouse=True)
def _no_messages(monkeypatch):
    """Nothing follows a commit by itself, so each test decides what runs when."""
    for task in (job_tasks.start_next_jobs_task, rule_tasks.apply_software_rule_task):
        monkeypatch.setattr(task, "delay", lambda *args: None)


@pytest.fixture
def race(monkeypatch):
    """Run ``first`` to the end of ``step`` (its transaction stays open), let ``second`` end or run into its locks,
    then let ``first`` finish. Returns both results; an exception is a result."""

    def in_thread(function):
        close_old_connections()
        try:
            return function()
        finally:
            connection.close()

    def is_blocking():
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT 1 FROM pg_locks WHERE NOT granted AND pg_backend_pid() = ANY(pg_blocking_pids(pid))"
            )
            return cursor.fetchone() is not None

    def call(module, step, first, second):
        reached, running, original = Event(), [], getattr(module, step)

        def paused(*args, **kwargs):
            result = original(*args, **kwargs)
            if not reached.is_set():
                reached.set()
                deadline = monotonic() + WAIT
                while not (running and running[0].done()) and not is_blocking():
                    assert monotonic() < deadline, "the second neither ended nor waits"
                    sleep(0.02)
            return result

        monkeypatch.setattr(module, step, paused)
        with ThreadPoolExecutor(max_workers=2) as pool:
            one = pool.submit(in_thread, first)
            assert reached.wait(timeout=WAIT), one.exception(timeout=WAIT)
            running.append(pool.submit(in_thread, second))
            return [item.exception(timeout=WAIT) or item.result() for item in (one, running[0])]

    return call


def save(actor, **values):
    values = {"package_name": "7zip", "version": "", "scope": "installed", **values}
    return application.create_software_rule(CreateSoftwareRuleInput(**values), actor=actor)


def open_commands():
    return AgentCommand.objects.filter(status__in=OPEN_COMMAND_STATUSES)


# --- At the same time ---------------------------------------------------------------------------------------------


@two_connections
@pytest.mark.parametrize("is_apply_first", [True, False])
@pytest.mark.parametrize("stop", ["pause", "end"])
def test_a_rule_that_is_stopped_while_it_is_applied_starts_nothing(race, operator, stop, is_apply_first):
    computer("9.0.0")
    rule = save(operator)

    def apply():
        return application.apply_rule(rule.pk)

    def end():
        if stop == "pause":
            application.set_rule_paused(rule.pk, is_paused=True, actor=operator)
        else:
            application.end_software_rule(rule.pk, actor=operator)

    if is_apply_first:
        assert race(application, "queue_rule_jobs", apply, end) == [1, None]
        assert SoftwareJob.objects.get().status == "cancelled"
    else:
        assert race(application, "cancel_rule_jobs", end, apply) == [None, 0]
        assert not SoftwareJob.objects.exists()
    assert software_jobs.start_waiting_jobs() == 0


@two_connections
@pytest.mark.parametrize(
    ("ending", "stop"), [("booking", "job"), ("booking", "pause"), ("expired", "pause"), ("expired", "batch")]
)
def test_a_job_that_is_cancelled_while_its_command_ends_does_not_come_back(race, bench, operator, ending, stop):
    """The operator's cancel waits for the command, which meanwhile ends as never collected."""
    identity = computer("9.0.0", bench=bench)
    rule = save(operator)
    assert application.apply_rule(rule.pk) == 1
    assert software_jobs.start_next_job(identity.pk)
    job = SoftwareJob.objects.get()

    def cancel():
        if stop == "job":
            software_jobs.cancel_software_job(job.pk, actor=operator)
        elif stop == "batch":
            software_jobs.cancel_software_batch(job.batch_id, actor=operator)
        else:
            application.set_rule_paused(rule.pk, is_paused=True, actor=operator)

    if ending == "booking":
        now = timezone.now()
        BenchBookingFactory(
            bench=bench,
            starts_at=now - timedelta(minutes=1),
            ends_at=now + timedelta(hours=1),
            status=BookingStatus.IN_PROGRESS,
            requester=make_user("holder"),
        )
        result = race(commands, "_end_for_booking", lambda: commands.dispatch_pending_commands(identity), cancel)
        assert result == [[], None]
        BenchBooking.objects.all().delete()
    else:
        AgentCommand.objects.update(expires_at=timezone.now())
        expire = transaction.atomic(lambda: commands.reconcile_commands()["expired"])
        assert race(commands, "_update_batch", expire, cancel) == [1, None]
    assert software_jobs.start_waiting_jobs() == 0
    assert not open_commands().exists()


@two_connections
@pytest.mark.parametrize("other", ["start", "save"])
def test_a_rule_is_replaced_while_something_else_happens_to_its_computer(race, operator, other):
    """Neither the start of a queued job nor another rule for the computer makes saving fail with a server error."""
    identity = computer("9.0.0")
    chosen = {"scope": "selected", "agent_ids": (identity.pk,)}
    rule = save(operator, **chosen)
    assert application.apply_rule(rule.pk) == 1

    def replace():
        save(operator, version="9.0.0", replaces_id=rule.pk, **chosen)

    if other == "start":
        # It holds the computer and has not looked at the jobs yet.
        found = race(software_jobs, "_put_back", lambda: software_jobs.start_next_job(identity.pk), replace)
        assert [item for item in found if isinstance(item, Exception)] == []
    else:
        found = race(application, "_apply_after_commit", replace, lambda: save(operator, **chosen))
        assert found[0] is None and isinstance(found[1], SoftwareRuleOverlap)
    active = SoftwareRuleComputer.objects.get(is_active=True)
    assert (active.rule.version, SoftwareRule.objects.filter(ended_at=None).count()) == ("9.0.0", 1)


@two_connections
def test_a_report_a_start_and_an_edit_do_not_wait_for_each_other(monkeypatch, operator):
    """The report holds the computer and waits for the agent, which the start holds. The start then waits for the
    job. The edit must not hold that job while it waits for the computer."""
    identity = computer("9.0.0")
    chosen = {"scope": "selected", "agent_ids": (identity.pk,)}
    rule = save(operator, **chosen)
    assert application.apply_rule(rule.pk) == 1
    has_agent, has_computer, is_editing = Event(), Event(), Event()
    original = software_jobs._put_back

    def put_back(**only):  # the start holds the agent here and has not locked a job
        if "agent_id" in only:
            has_agent.set()
            assert is_editing.wait(timeout=WAIT)
            sleep(0.5)  # the edit takes what it can get
        return original(**only)

    monkeypatch.setattr(software_jobs, "_put_back", put_back)

    def start():
        return software_jobs.start_next_job(identity.pk)

    def send_report():
        assert has_agent.wait(timeout=WAIT)
        with transaction.atomic():
            Equipment.objects.select_for_update().get(pk=identity.equipment_id)
            has_computer.set()
            AgentIdentity.objects.select_for_update().get(pk=identity.pk)

    def edit():
        assert has_computer.wait(timeout=WAIT)
        is_editing.set()
        save(operator, version="9.0.0", replaces_id=rule.pk, **chosen)

    def in_thread(function):
        close_old_connections()
        try:
            return function()
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=3) as pool:
        running = [pool.submit(in_thread, item) for item in (start, send_report, edit)]
        assert [item.exception(timeout=WAIT) for item in running] == [None, None, None]
    assert SoftwareRule.objects.get(ended_at=None).version == "9.0.0"


def test_an_edit_locks_all_jobs_in_one_step(operator):
    """Also when it changes the package: jobs of the old rule and of others for the new package."""
    identity, second = computer("9.0.0"), computer("1.0.0", name="driver")
    set_software(identity, [("chocolatey", "2.5.1"), ("7zip", "9.0.0"), ("driver", "1.0.0")])
    rule = save(operator)
    driver = save(operator, package_name="driver")
    assert application.apply_rule(rule.pk) == 1
    assert application.apply_rule(driver.pk) == 2
    chosen = {"scope": "selected", "agent_ids": (identity.pk,)}
    with CaptureQueriesContext(connection) as queries:
        save(operator, package_name="driver", version="1.0.0", replaces_id=rule.pk, **chosen)
    locks = [
        item["sql"]
        for item in queries
        if 'FROM "agents_softwarejob"' in item["sql"] and item["sql"].endswith('FOR UPDATE OF "agents_softwarejob"')
    ]
    assert len(locks) == 2 and locks[0] == locks[1]  # read twice, see ``_cancel_jobs``
    left = SoftwareJob.objects.filter(status="waiting")
    assert [(job.agent_id, job.package_name) for job in left] == [(second.pk, "driver")]


@two_connections
@pytest.mark.parametrize("other", ["schedule", "message"])
def test_a_job_that_is_put_back_starts_once(race, operator, other):
    identity = computer("9.0.0")
    application.apply_rule(save(operator).pk)
    assert software_jobs.start_next_job(identity.pk)
    first = AgentCommand.objects.get()
    AgentCommand.objects.update(expires_at=timezone.now())
    commands.reconcile_commands()

    def start():
        return software_jobs.start_next_job(identity.pk)

    second = software_jobs.start_waiting_jobs if other == "schedule" else start
    assert race(software_jobs, "_put_back", start, second) == [True, 0]
    job = SoftwareJob.objects.get()
    assert job.status == "started" and job.command_id == open_commands().get().pk != first.pk
    # The computer had the first command after all: it may not begin it any more.
    with pytest.raises(IllegalCommandReport):
        commands.report_command(identity, CommandReportInput(command_id=first.pk, status="acked"))


# --- One computer, one direction ----------------------------------------------------------------------------------


def test_a_computer_that_gets_its_own_rule_is_no_longer_changed_by_the_rule_for_all(operator):
    """It has the version its own rule wants; the update queued before must not move it away."""
    identity = computer("9.0.0")
    assert application.apply_rule(save(operator).pk) == 1
    mine = save(operator, scope="selected", agent_ids=(identity.pk,), version="9.0.0")
    assert software_jobs.start_waiting_jobs() == 0, open_commands().get().params
    assert application.apply_rule(mine.pk) == 0


# --- Bookings -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("later", ["next_booking", "backdated_booking", "checked_in_later"])
def test_an_override_does_not_reach_a_booking_made_later(
    django_capture_on_commit_callbacks, operator_client, bench, later
):
    identity, key = make_agent(bench)
    set_software(identity, [("chocolatey", "2.5.1"), ("7zip", "9.0.0")])

    def book(starts, ends):
        now = timezone.now()
        return BenchBookingFactory(
            bench=bench,
            starts_at=now + timedelta(minutes=starts),
            ends_at=now + timedelta(minutes=ends),
            status=BookingStatus.IN_PROGRESS,
            requester=make_user(f"holder{starts}"),
        )

    known = book(-60, 60) if later == "next_booking" else None
    if later == "checked_in_later":  # it was due, but nobody was there yet
        reserved = book(-5, 60)
        BenchBooking.objects.filter(pk=reserved.pk).update(status=BookingStatus.RESERVED)
    post_batch(operator_client, [identity], [install()], is_booking_override=True, reason="The holder agreed")
    if known is not None:
        with django_capture_on_commit_callbacks(execute=True):  # signs it
            assert software_jobs.start_waiting_jobs() == 1
        BenchBooking.objects.filter(pk=known.pk).delete()
        book(0, 60)
    else:
        if later == "checked_in_later":
            BenchBooking.objects.update(status=BookingStatus.IN_PROGRESS)
        else:
            book(-1, 60)  # may start a little in the past
        with django_capture_on_commit_callbacks(execute=True):
            software_jobs.start_waiting_jobs()
    assert agent_post(identity, key, CLAIM).json()["data"] == []


# --- Limits -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("age", "is_started"), [(timedelta(days=7, seconds=-1), True), (timedelta(days=7), False)])
def test_a_job_does_not_start_once_it_has_waited_seven_days(operator_client, age, is_started):
    """Also when a message starts it before the schedule has given it up."""
    identity = computer("9.0.0")
    post_batch(operator_client, [identity], [install()])
    then = SoftwareJob.objects.get().created_at + age
    AgentIdentity.objects.update(last_seen_at=then, service_last_seen_at=then)
    assert software_jobs.start_next_job(identity.pk, now=then) is is_started


def test_a_rule_changes_twenty_computers_at_once_also_when_many_come_back(operator):
    for _ in range(25):
        computer("9.0.0")
    rule = save(operator)
    assert application.apply_rule(rule.pk) == 20
    AgentIdentity.objects.filter(software_jobs__isnull=False).update(service_last_seen_at=None)
    application.apply_rule(rule.pk)
    AgentIdentity.objects.update(service_last_seen_at=timezone.now())
    software_jobs.start_waiting_jobs()
    assert set(open_commands().values_list("params__version", flat=True)) == {NEWEST}
    assert open_commands().count() <= 20
