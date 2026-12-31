"""What a rule does on its own: which computers get which version, when, and what stops it."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from core.agents.features.commands.public import QueueCommandInput, queue_command
from core.agents.features.commands.tests.conftest import make_user
from core.agents.features.software_jobs import application as software_jobs
from core.agents.features.software_rules import application
from core.agents.models import (
    AgentCommand,
    AgentIdentity,
    SoftwareBatch,
    SoftwareJob,
    SoftwareRelease,
    SoftwareRule,
    SoftwareRuleComputer,
)

from .conftest import (
    NEWEST,
    RULES,
    a_day_passes,
    computer,
    end_command,
    error_code,
    jobs,
    offered_for,
    post_rule,
    report,
    states,
)

pytestmark = pytest.mark.usefixtures("catalog", "signing_key")


def make(client, **body):
    response = post_rule(client, **body)
    assert response.status_code == 201, response.json()
    return response.json()["data"]


def test_every_computer_that_has_it_gets_the_newest(operator, operator_client):
    old, missing, current, ahead = computer("9.0.0"), computer(), computer(NEWEST), computer("30.0")
    rule = make(operator_client)
    assert application.apply_rules() == 1
    assert jobs() == [(old.pk, NEWEST)]
    batch = SoftwareBatch.objects.get()
    assert (str(batch.rule_id), batch.created_by) == (rule["id"], operator)
    assert states() == {old.pk: "updating", current.pk: "current", ahead.pk: "current"}
    assert missing.pk not in states()
    assert application.apply_rules() == 0  # one job is enough
    assert software_jobs.start_waiting_jobs() == 1
    command = AgentCommand.objects.get()
    assert (command.action, command.created_by, command.override_active_session) == (
        "install_software",
        operator,
        False,
    )
    report(old, NEWEST)
    end_command(old.pk)
    assert states()[old.pk] == "current"


def test_a_new_release_is_installed_without_asking_again(operator_client):
    identity = computer(NEWEST)
    make(operator_client)
    assert application.apply_rules() == 0
    release = SoftwareRelease.objects.get(version=NEWEST)
    release.pk, release.version = None, "25.0"
    release.save()
    assert application.apply_rules() == 1
    assert jobs() == [(identity.pk, "25.0")]


def test_prereleases_are_not_the_newest(operator_client):
    computer(NEWEST)
    assert make(operator_client)["target_version"] == NEWEST  # the repository also has 24.0.0-beta1


def test_a_fixed_version_also_goes_back(operator_client):
    newer, same = computer(NEWEST), computer("9.0.0")
    make(operator_client, version="9.0.0")
    assert application.apply_rules() == 1
    assert jobs() == [(newer.pk, "9.0.0")]
    assert states()[same.pk] == "current"


def test_chosen_computers_get_it_even_without_having_it(operator_client):
    chosen, other = computer(), computer("9.0.0")
    make(operator_client, scope="selected", agent_ids=[chosen.pk])
    assert application.apply_rules() == 1
    assert jobs() == [(chosen.pk, NEWEST)]
    assert list(states()) == [chosen.pk] != [other.pk]


def test_a_chosen_computer_is_left_out_of_the_rule_for_all(operator_client):
    chosen, other = computer(NEWEST), computer("9.0.0")
    everyone = make(operator_client)
    mine = make(operator_client, scope="selected", agent_ids=[chosen.pk], version="9.0.0")
    assert states(everyone["id"]) == {other.pk: "waiting"}
    assert states(mine["id"]) == {chosen.pk: "waiting"}
    assert application.apply_rules() == 2
    assert jobs() == sorted([(chosen.pk, "9.0.0"), (other.pk, NEWEST)])


# --- Test computers -----------------------------------------------------------------------------------------------


def test_the_others_follow_a_day_after_the_test_computer(operator_client):
    first, other = computer("9.0.0"), computer("9.0.0")
    make(operator_client, test_agent_ids=[first.pk])
    assert application.apply_rules() == 1
    assert states() == {first.pk: "updating", other.pk: "test_computers"}
    offered_for(25)
    assert application.apply_rules() == 0  # the test computer does not have it yet
    report(first, NEWEST)
    software_jobs.start_waiting_jobs()
    end_command(first.pk)
    offered_for(23)
    assert application.apply_rules() == 0
    offered_for(24)
    assert application.apply_rules() == 0  # it was installed there just now
    a_day_passes()
    assert application.apply_rules() == 1
    assert states() == {first.pk: "current", other.pk: "updating"}


def test_a_failed_test_computer_holds_the_others_back(operator_client):
    first, second, other = computer("9.0.0"), computer(NEWEST), computer("9.0.0")
    make(operator_client, test_agent_ids=[first.pk, second.pk])
    offered_for(48)
    SoftwareRelease.objects.filter(version=NEWEST).update(created=timezone.now())
    application.apply_rules()
    software_jobs.start_waiting_jobs()
    end_command(first.pk, "failed", detail="Exit code 1603")
    offered_for(48)
    assert application.apply_rules() == 0
    assert states() == {first.pk: "failed", second.pk: "current", other.pk: "test_computers"}


@pytest.fixture
def failed_test(operator_client):
    """A version that is old enough and works on one test computer, and failed on the other one."""
    failed, good, other = computer("9.0.0"), computer(NEWEST), computer("9.0.0")
    rule = make(operator_client, test_agent_ids=[failed.pk, good.pk])
    application.apply_rules()
    software_jobs.start_waiting_jobs()
    end_command(failed.pk, "failed", detail="Exit code 1603")
    offered_for(48)
    return rule, failed, other


def test_trying_again_on_the_test_computer_does_not_release_the_others(operator_client, failed_test):
    rule, failed, other = failed_test
    for action in ("pause", "resume"):
        operator_client.post(f"{RULES}/{rule['id']}/actions/{action}")
    assert application.apply_rules() == 1
    assert states() == {failed.pk: "updating", other.pk: "test_computers"} | {
        agent_id: "current" for agent_id in states() if agent_id not in (failed.pk, other.pk)
    }
    # Once it works there, a day later the others get it.
    software_jobs.start_waiting_jobs()
    report(failed, NEWEST)
    end_command(failed.pk)
    a_day_passes()
    assert application.apply_rules() == 1
    assert states()[other.pk] == "updating"


def test_a_retry_by_hand_does_not_release_the_others(operator_client, failed_test):
    from core.agents.features.software_jobs.tests.conftest import install, post_batch

    _, failed, other = failed_test
    post_batch(operator_client, [failed], [install()])
    assert application.apply_rules() == 0
    assert states()[other.pk] == "test_computers"


def test_a_test_computer_that_reports_another_version_holds_the_others_back(operator_client, failed_test):
    _, failed, other = failed_test
    end_command(failed.pk)
    report(failed, "9.0.0")
    a_day_passes()
    assert application.apply_rules() == 1  # the test computer again
    assert states()[other.pk] == "test_computers"


def test_a_test_computer_that_lost_the_package_holds_the_others_back(operator_client, failed_test):
    """The update removed the old version and then failed: it is shown as failed, and nobody else gets the version."""
    _, failed, other = failed_test
    report(failed, "")
    a_day_passes()
    assert application.apply_rules() == 0
    assert (states()[failed.pk], states()[other.pk]) == ("failed", "test_computers")


def test_a_test_computer_that_lost_it_by_hand_holds_the_others_back(operator_client):
    from core.agents.features.software_jobs.tests.conftest import install, post_batch

    first, second, other = computer("9.0.0"), computer(NEWEST), computer("9.0.0")
    post_batch(operator_client, [first], [install()])
    software_jobs.start_waiting_jobs()
    end_command(first.pk, "failed")
    report(first, "")
    make(operator_client, test_agent_ids=[first.pk, second.pk])
    offered_for(48)
    a_day_passes()
    application.apply_rules()
    assert states()[other.pk] == "test_computers"


def test_a_package_removed_after_a_failed_update_does_not_come_back(operator, operator_client):
    identity = computer("9.0.0")
    make(operator_client)
    application.apply_rules()
    software_jobs.start_waiting_jobs()
    end_command(identity.pk, "failed")
    assert states() == {identity.pk: "failed"}
    queue_command(
        QueueCommandInput(agent_id=identity.pk, action="remove_software", package_name="7zip"), actor=operator
    )
    end_command(identity.pk)
    report(identity, "")
    assert states() == {}


def test_a_computer_that_lost_the_package_in_an_update_is_shown_as_failed(operator_client):
    broken, removed = computer("9.0.0"), computer("9.0.0")
    make(operator_client)
    application.apply_rules()
    software_jobs.start_waiting_jobs()
    end_command(broken.pk, "failed")
    end_command(removed.pk)
    for identity in (broken, removed):  # one lost it in the update, on the other one somebody removed it later
        report(identity, "")
    assert states() == {broken.pk: "failed"}


@pytest.mark.parametrize("ending", ["timed_out", "failed"])
def test_a_test_computer_that_has_it_after_all_releases_the_others_a_day_later(operator_client, ending):
    first, other = computer("9.0.0"), computer("9.0.0")
    make(operator_client, test_agent_ids=[first.pk])
    application.apply_rules()
    software_jobs.start_waiting_jobs()
    end_command(first.pk, ending)
    report(first, NEWEST)
    offered_for(48)
    assert application.apply_rules() == 0
    a_day_passes()
    assert application.apply_rules() == 1
    assert states() == {first.pk: "current", other.pk: "updating"}


def test_no_test_computer_left_stops_the_rule(operator_client):
    first, other = computer("9.0.0"), computer("9.0.0")
    rule = make(operator_client, test_agent_ids=[first.pk])
    report(first, "")
    assert application.apply_rules() == 0
    shown = operator_client.get(f"{RULES}/{rule['id']}").json()["data"]
    assert shown["problem"]["value"] == "test_computer_missing"
    assert states() == {other.pk: "rule_problem"}


# --- When a computer cannot take it -------------------------------------------------------------------------------


def test_it_waits_for_computers_that_are_offline_in_use_or_not_ready(operator_client, bench, booking_in_progress):
    offline, in_use, not_ready = computer("9.0.0"), computer("9.0.0", bench=bench), computer("9.0.0")
    AgentIdentity.objects.filter(pk=offline.pk).update(
        last_seen_at=timezone.now() - timedelta(days=3), service_last_seen_at=timezone.now() - timedelta(days=3)
    )
    not_ready.software.not_ready_reason = "chocolatey_missing"
    not_ready.software.save()
    make(operator_client)
    assert application.apply_rules() == 0
    assert states() == {
        offline.pk: "computer_offline",
        in_use.pk: "computer_in_use",
        not_ready.pk: "computer_not_ready",
    }
    AgentIdentity.objects.filter(pk=offline.pk).update(
        last_seen_at=timezone.now(), service_last_seen_at=timezone.now()
    )
    assert application.apply_rules() == 1
    assert jobs() == [(offline.pk, NEWEST)]


def test_a_queued_update_does_not_disturb_a_booking_that_begins(request, operator_client, bench):
    identity = computer("9.0.0", bench=bench)
    make(operator_client)
    assert application.apply_rules() == 1
    request.getfixturevalue("booking_in_progress")
    assert software_jobs.start_waiting_jobs() == 0
    assert states() == {identity.pk: "computer_in_use"}


def test_a_failed_version_is_not_tried_again_by_itself(operator_client):
    identity = computer("9.0.0")
    rule = make(operator_client)
    application.apply_rules()
    software_jobs.start_waiting_jobs()
    end_command(identity.pk, "failed", detail="Exit code 1603")
    assert application.apply_rules() == 0
    shown = operator_client.get(f"{RULES}/{rule['id']}/computers?state=failed").json()["data"]
    assert [(item["agent_id"], item["detail"]) for item in shown] == [(identity.pk, "Exit code 1603")]
    # Saving the rule again, or pausing and resuming it, is a new try.
    for action in ("pause", "resume"):
        assert operator_client.post(f"{RULES}/{rule['id']}/actions/{action}").status_code == 200
    assert application.apply_rules() == 1


def test_a_computer_that_still_reports_the_old_version_is_tried_again_a_day_later(operator_client):
    identity = computer("9.0.0")
    make(operator_client)
    application.apply_rules()
    software_jobs.start_waiting_jobs()
    end_command(identity.pk)
    assert states() == {identity.pk: "updating"}  # until its next report
    report(identity, "9.0.0")
    assert states() == {identity.pk: "failed"}
    assert application.apply_rules() == 0
    day = timedelta(hours=24, minutes=1)
    AgentCommand.objects.update(completed_at=timezone.now() - day, acked_at=timezone.now() - day)
    assert application.apply_rules() == 1


def test_resuming_tries_again_where_another_version_is_reported(operator_client):
    identity = computer("9.0.0")
    rule = make(operator_client)
    application.apply_rules()
    software_jobs.start_waiting_jobs()
    end_command(identity.pk)
    report(identity, "9.0.0")
    assert states() == {identity.pk: "failed"}
    for action in ("pause", "resume"):
        operator_client.post(f"{RULES}/{rule['id']}/actions/{action}")
    assert application.apply_rules() == 1


def test_a_job_the_server_gave_up_is_tried_again_a_day_later(operator_client):
    identity = computer("9.0.0")
    make(operator_client)
    application.apply_rules()
    gone = {"status": "not_started", "result_code": "validation_failed", "result_detail": "Not in the repository."}
    SoftwareJob.objects.update(completed_at=timezone.now(), **gone)
    assert application.apply_rules() == 0
    assert states() == {identity.pk: "failed"}
    SoftwareJob.objects.update(completed_at=timezone.now() - timedelta(hours=24))
    assert application.apply_rules() == 1


@pytest.mark.parametrize("code", ["waited_too_long", "software_not_ready", "agent_not_active", "rule_changed"])
def test_a_job_that_never_began_is_no_failure(operator_client, code):
    computer("9.0.0")
    make(operator_client)
    application.apply_rules()
    SoftwareJob.objects.update(status="not_started", result_code=code, completed_at=timezone.now())
    assert application.apply_rules() == 1


def test_an_update_somebody_else_asked_for_is_not_doubled(operator_client):
    from core.agents.features.software_jobs.tests.conftest import install, post_batch

    identity = computer("9.0.0")
    post_batch(operator_client, [identity], [install()])
    make(operator_client)
    assert application.apply_rules() == 0
    assert states() == {identity.pk: "updating"}


def test_a_limited_number_at_once_and_offline_ones_do_not_count(operator_client, monkeypatch):
    assert application.MAX_RULE_JOBS_AT_ONCE == 20
    monkeypatch.setattr(application, "MAX_RULE_JOBS_AT_ONCE", 2)
    computers = [computer("9.0.0") for _ in range(4)]
    make(operator_client)
    assert application.apply_rules() == 2
    assert application.apply_rules() == 0
    AgentIdentity.objects.filter(pk=SoftwareJob.objects.first().agent_id).update(
        last_seen_at=None, service_last_seen_at=None
    )
    assert application.apply_rules() == 1
    assert len(computers) - SoftwareJob.objects.count() == 1


def test_computers_that_come_back_together_do_not_all_start(operator_client, monkeypatch):
    monkeypatch.setattr(software_jobs, "MAX_RULE_JOBS_AT_ONCE", 2)
    for _ in range(4):
        computer("9.0.0")
    make(operator_client)
    assert application.apply_rules() == 4  # queued in several rounds while they were off
    assert software_jobs.start_waiting_jobs() == 2
    assert software_jobs.start_waiting_jobs() == 0
    end_command(AgentCommand.objects.first().agent_id)
    assert software_jobs.start_waiting_jobs() == 1


# --- One computer, two rules --------------------------------------------------------------------------------------


def test_a_computer_that_gets_its_own_rule_loses_the_job_of_the_other_one(operator_client):
    identity = computer("9.0.0")
    make(operator_client)
    assert application.apply_rules() == 1
    make(operator_client, scope="selected", agent_ids=[identity.pk], version="9.0.0")
    assert SoftwareJob.objects.get().status == "cancelled"
    assert software_jobs.start_waiting_jobs() == application.apply_rules() == 0


@pytest.mark.parametrize("change", ["named by another", "paused", "ended"])
def test_a_job_whose_rule_changed_at_that_moment_does_not_start(operator_client, change):
    identity = computer("9.0.0")
    rule = make(operator_client)
    if change == "named by another":
        make(operator_client, scope="selected", agent_ids=[identity.pk], version="9.0.0")
    else:
        operator_client.post(f"{RULES}/{rule['id']}/actions/{'pause' if change == 'paused' else 'end'}")
    software_jobs.queue_rule_jobs(SoftwareRule.objects.get(pk=rule["id"]), agent_ids=[identity.pk], version=NEWEST)
    assert software_jobs.start_waiting_jobs() == 0
    assert SoftwareJob.objects.get().result_code == "rule_changed"


def test_a_computer_keeps_its_rule_when_its_agent_is_enrolled_anew(operator_client):
    old = computer("9.0.0")
    make(operator_client)
    mine = make(operator_client, scope="selected", agent_ids=[old.pk], version="9.0.0")
    AgentIdentity.objects.filter(pk=old.pk).update(state="revoked")
    assert operator_client.get(f"{RULES}/{mine['id']}").json()["data"]["agent_ids"] == []
    new = AgentIdentity.objects.create(
        equipment_id=old.equipment_id, state="active", public_key="key", public_key_sha256="1" * 64
    )
    report(new, "9.0.0")
    assert application.apply_rules() == 0
    assert states(mine["id"]) == {new.pk: "current"}
    assert operator_client.get(f"{RULES}/{mine['id']}").json()["data"]["agent_ids"] == [new.pk]


# --- What stops a rule --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("action", ["pause", "end"])
def test_a_stopped_rule_takes_back_what_no_computer_has_begun(operator, operator_client, action):
    first, second = computer("9.0.0"), computer("9.0.0")
    rule = make(operator_client)
    assert application.apply_rules() == 2
    software_jobs.start_next_job(first.pk)
    AgentCommand.objects.update(status="acked", dispatched_at=timezone.now(), acked_at=timezone.now())
    for _ in range(2):  # repeating it changes nothing
        response = operator_client.post(f"{RULES}/{rule['id']}/actions/{action}")
        assert response.status_code == 200, response.json()
    data = response.json()["data"]
    assert (data["is_paused"], data["ended_at"] is not None) == (action == "pause", action == "end")
    assert AgentCommand.objects.get().status == "acked"  # what is being installed goes on
    job = SoftwareJob.objects.get(agent=second)
    assert (job.status, job.cancelled_by) == ("cancelled", operator)
    assert application.apply_rules() == application.apply_rule(SoftwareRule.objects.get().pk) == 0


def test_an_ended_rule_stays_ended(operator_client):
    rule = make(operator_client)
    operator_client.post(f"{RULES}/{rule['id']}/actions/end")
    assert operator_client.get(RULES).json()["data"] == []
    assert operator_client.get(f"{RULES}/{rule['id']}").status_code == 200
    for action in ("pause", "resume"):
        response = operator_client.post(f"{RULES}/{rule['id']}/actions/{action}")
        assert (response.status_code, error_code(response)) == (409, "invalid_state_transition")


def test_an_author_who_lost_the_right_updates_nothing(operator, operator_client):
    identity = computer("9.0.0")
    make(operator_client)
    operator.groups.clear()
    assert application.apply_rules() == 0
    assert states() == {identity.pk: "rule_problem"}


def test_a_version_that_left_the_repository_stops_the_rule(operator_client):
    computer("9.0.0")
    rule = make(operator_client, version=NEWEST)
    SoftwareRelease.objects.filter(version=NEWEST).update(is_listed=False)
    assert application.apply_rules() == 0
    shown = operator_client.get(f"{RULES}/{rule['id']}").json()["data"]
    assert (shown["problem"]["value"], shown["target_version"]) == ("version_not_offered", None)


def test_an_inactive_author_updates_nothing(operator, operator_client):
    identity = computer("9.0.0")
    make(operator_client)
    type(operator).objects.filter(pk=operator.pk).update(is_active=False)
    assert application.apply_rules() == 0
    assert states() == {identity.pk: "rule_problem"}


@pytest.mark.parametrize("action", ["pause", "end"])
def test_a_stopped_rule_started_again_in_the_database_does_nothing(operator_client, action):
    computer("9.0.0")
    rule = make(operator_client)
    operator_client.post(f"{RULES}/{rule['id']}/actions/{action}")
    SoftwareRule.objects.update(is_paused=False, ended_at=None, ended_by=None)
    assert application.apply_rules() == 0
    assert operator_client.get(RULES).json()["data"][0]["problem"]["value"] == "not_saved_here"
    if action == "end":  # pausing and resuming it here does not make it genuine
        for step in ("pause", "resume"):
            assert operator_client.post(f"{RULES}/{rule['id']}/actions/{step}").status_code == 200
        assert application.apply_rules() == 0


@pytest.mark.parametrize("change", [{"version": NEWEST}, {"version": ""}, {"created_at": timezone.now()}])
def test_a_rule_the_application_did_not_write_does_nothing(operator_client, change):
    identity = computer("10.0")
    make(operator_client, version="9.0.0")
    SoftwareRule.objects.update(**change)
    assert states() == {identity.pk: "rule_problem"}
    assert application.apply_rules() == 0
    assert not SoftwareJob.objects.exists()


@pytest.mark.parametrize("values", [{"package_key": "driver"}, {"is_active": False}])
def test_the_copies_of_a_named_computer_cannot_be_changed_in_the_database(operator_client, values):
    make(operator_client, scope="selected", agent_ids=[computer("9.0.0").pk])
    SoftwareRuleComputer.objects.update(**values)
    assert application.apply_rules() == 0


# --- Editing ------------------------------------------------------------------------------------------------------


@pytest.fixture
def with_one_away(operator_client):
    """A rule for two chosen computers that also test it. One of them has no active agent any more."""
    here, away = computer("9.0.0"), computer("9.0.0")
    ids = [here.pk, away.pk]
    rule = make(operator_client, scope="selected", agent_ids=ids, test_agent_ids=ids)
    AgentIdentity.objects.filter(pk=away.pk).update(state=AgentIdentity.State.REVOKED)
    return rule, here, away


def named(rule_id):
    found = SoftwareRuleComputer.objects.filter(rule_id=rule_id)
    return dict(found.values_list("equipment_id", "is_test"))


def test_an_edit_keeps_the_computers_that_have_no_agent_now(operator_client, with_one_away):
    rule, here, away = with_one_away
    shown = operator_client.get(f"{RULES}/{rule['id']}").json()["data"]
    assert shown["agent_ids"] == shown["test_agent_ids"] == [here.pk]
    assert [(item["equipment"]["id"], item["is_test"]) for item in shown["without_agent"]] == [
        (away.equipment_id, True)
    ]
    chosen = {"scope": "selected", "agent_ids": [here.pk]}
    edited = make(operator_client, **chosen, test_agent_ids=[here.pk], replaces_id=rule["id"])
    assert named(edited["id"]) == {here.equipment_id: True, away.equipment_id: True}
    edited = make(operator_client, **chosen, replaces_id=edited["id"])  # without test computers
    assert named(edited["id"]) == {here.equipment_id: False, away.equipment_id: False}


def test_a_test_computer_without_an_agent_is_not_lost_unseen(operator_client, with_one_away):
    """Only it is left to test: the edit cannot name it, and dropping it would release the version to all."""
    rule, here, away = with_one_away
    AgentIdentity.objects.filter(pk=here.pk).update(state=AgentIdentity.State.REVOKED)
    other = computer("9.0.0")
    edited = make(operator_client, scope="selected", agent_ids=[other.pk], replaces_id=rule["id"])
    assert named(edited["id"]) == {
        other.equipment_id: False,
        here.equipment_id: True,
        away.equipment_id: True,
    }
    assert application.apply_rules() == 0


def test_computers_added_in_the_database_are_not_taken_over(operator_client, with_one_away):
    rule, here, _ = with_one_away
    SoftwareRuleComputer.objects.filter(rule_id=rule["id"]).update(is_test=False)
    body = {"scope": "selected", "agent_ids": [here.pk], "replaces_id": rule["id"]}
    saved = post_rule(operator_client, **body).json()["data"]
    assert set(named(saved["id"])) == {here.equipment_id}


def test_a_rule_for_another_package_takes_nothing_over(operator_client, with_one_away):
    rule, here, _ = with_one_away
    chosen = {"scope": "selected", "agent_ids": [here.pk]}
    edited = make(operator_client, **chosen, package_name="driver", replaces_id=rule["id"])
    assert named(edited["id"]) == {here.equipment_id: False}


@pytest.mark.parametrize("change", ["author", "scope", "computer", "test computer"])
def test_who_and_which_computers_cannot_be_changed_in_the_database(operator_client, change):
    chosen, other = computer("9.0.0"), computer("9.0.0")
    make(operator_client, scope="selected", agent_ids=[chosen.pk])
    if change == "author":
        SoftwareRule.objects.update(created_by=make_user("colleague", "coord"))
    elif change == "scope":
        SoftwareRule.objects.update(scope="installed")
    elif change == "computer":
        SoftwareRuleComputer.objects.update(equipment_id=other.equipment_id)
    else:
        SoftwareRuleComputer.objects.update(is_test=True)
    assert application.apply_rules() == 0


def test_the_test_computers_come_first(operator_client, monkeypatch):
    monkeypatch.setattr(application, "MAX_RULE_JOBS_AT_ONCE", 1)
    computer("9.0.0"), computer(NEWEST)
    tests = [computer("9.0.0"), computer(NEWEST)]
    make(operator_client, test_agent_ids=[item.pk for item in tests])
    offered_for(48)
    assert application.apply_rules() == 1
    assert jobs() == [(tests[0].pk, NEWEST)]


def test_nothing_happens_while_commands_are_off(settings, operator_client):
    computer("9.0.0")
    make(operator_client)
    settings.AGENT_COMMAND_KEY_ID = ""
    assert application.apply_rules() == 0


def test_one_rule_that_breaks_does_not_stop_the_others(operator_client, monkeypatch):
    computer("9.0.0")
    broken = make(operator_client)
    other = computer("1.0.0", name="driver")
    make(operator_client, package_name="driver")
    real = application.apply_rule

    def apply(rule_id):
        if str(rule_id) == broken["id"]:
            raise RuntimeError("broken")
        return real(rule_id)

    monkeypatch.setattr(application, "apply_rule", apply)
    assert application.apply_rules() == 1
    assert SoftwareJob.objects.get().agent_id == other.pk
