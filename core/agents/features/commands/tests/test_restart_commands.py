"""Remote restart (docs/proposals/agent-remote-restart.md): operator API, agent claim/report, reconciliation."""

from __future__ import annotations

import base64
import json
import uuid
from datetime import timedelta
from typing import Any

import pytest
from cryptography.hazmat.primitives import serialization
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from core.agents.features.commands import application, signing
from core.agents.models import AgentCommand, AgentCommandStatus, AgentIdentity
from core.agents.tests.signing import signed_headers

from .conftest import client_for, make_agent, make_user

S = AgentCommandStatus
CLAIM = "/agent/commands/actions/claim"


def commands_url(agent: AgentIdentity) -> str:
    return f"/api/agents/{agent.pk}/commands"


def create(client: APIClient, agent: AgentIdentity, body: dict | None = None, *, key: str | None = None):
    payload = {"action": "restart", **(body or {})}
    return client.post(commands_url(agent), payload, format="json", HTTP_IDEMPOTENCY_KEY=key or str(uuid.uuid4()))


def queue_signed(client, agent, capture, body=None):
    """Create a command and run the on-commit signing task (eager Celery)."""
    with capture(execute=True):
        response = create(client, agent, body)
    assert response.status_code == 201, response.json()
    return AgentCommand.objects.get(pk=response.json()["data"]["id"])


def agent_post(identity, device_key, path: str, payload: dict | None = None, **extra):
    body = json.dumps(payload or {}).encode()
    headers: dict[str, Any] = {**signed_headers(device_key, identity.agent_uid, body, path=path), **extra}
    return APIClient().post(path, data=body, content_type="application/json", **headers)


def agent_get(identity, device_key, path: str):
    headers: dict[str, Any] = signed_headers(device_key, identity.agent_uid, b"", method="GET", path=path)
    return APIClient().get(path, **headers)


def report(identity, device_key, command, status, **fields):
    return agent_post(
        identity, device_key, f"/agent/commands/{command.pk}/actions/report", {"status": status, **fields}
    )


def error_code(response) -> str:
    return response.json()["error"]["code"]


# --- Operator: create ---------------------------------------------------------------------------------------------


def test_create_queues_a_restart_and_signs_it_after_commit(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, _ = agent
    with django_capture_on_commit_callbacks(execute=True):
        response = create(operator_client, identity, {"params": {"delay_seconds": 45, "notify_message": "Bye"}})

    assert response.status_code == 201
    data = response.json()["data"]
    assert response["Location"].endswith(f"{commands_url(identity)}/{data['id']}")
    assert data["status"]["value"] == "queued"
    assert data["params"] == {"delay_seconds": 45, "notify_message": "Bye"}
    command = AgentCommand.objects.get(pk=data["id"])
    assert command.envelope is not None
    assert command.envelope["key_id"] == "cmd-test-1"
    assert command.expires_at.microsecond == 0


def test_signed_envelope_verifies_against_the_published_key(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, _ = agent
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks)
    envelope = command.envelope
    fields = {k: envelope[k] for k in ("backend_key", "agent_uid", "command_id", "action", "params")}
    message = signing.command_message(**fields, issued_at=envelope["issued_at"], expires_at=envelope["expires_at"])
    signature = base64.urlsafe_b64decode(envelope["sig"] + "==")

    signing_key.public_key().verify(signature, message)  # raises InvalidSignature on mismatch
    assert envelope["agent_uid"] == str(identity.agent_uid)
    assert envelope["command_id"] == str(command.pk)


def test_replaying_the_same_key_returns_the_first_command(signing_key, operator_client, agent):
    identity, _ = agent
    key = str(uuid.uuid4())
    first = create(operator_client, identity, key=key)
    second = create(operator_client, identity, key=key)

    assert first.status_code == second.status_code == 201
    assert second["Idempotency-Replayed"] == "true"
    assert second.json()["data"]["id"] == first.json()["data"]["id"]
    assert AgentCommand.objects.filter(agent=identity).count() == 1


def test_same_key_with_a_different_body_is_refused(signing_key, operator_client, agent):
    identity, _ = agent
    key = str(uuid.uuid4())
    create(operator_client, identity, key=key)
    response = create(operator_client, identity, {"ttl_seconds": 600}, key=key)
    assert response.status_code == 422


def test_create_requires_an_idempotency_key(signing_key, operator_client, agent):
    identity, _ = agent
    response = operator_client.post(commands_url(identity), {"action": "restart"}, format="json")
    assert response.status_code == 400


def test_second_open_command_conflicts(signing_key, operator_client, agent):
    identity, _ = agent
    assert create(operator_client, identity).status_code == 201
    response = create(operator_client, identity)
    assert response.status_code == 409
    assert error_code(response) == "command_already_open"


def test_database_allows_one_open_command_per_agent(signing_key, operator, agent):
    identity, _ = agent
    values = {"agent": identity, "action": "restart", "created_by": operator}
    AgentCommand.objects.create(**values, expires_at=timezone.now() + timedelta(minutes=5))
    with pytest.raises(IntegrityError), transaction.atomic():
        AgentCommand.objects.create(**values, expires_at=timezone.now() + timedelta(minutes=5))


def test_booking_in_progress_blocks_the_restart(signing_key, operator_client, agent, booking_in_progress):
    identity, _ = agent
    response = create(operator_client, identity)

    assert response.status_code == 409
    body = response.json()["error"]
    assert body["code"] == "booking_in_progress"
    assert booking_in_progress.booking_code in body["message"]
    assert "Booking-Holder" in body["message"]
    fields = {item["field"]: item["message"] for item in body["details"]}
    assert fields["booking_code"] == booking_in_progress.booking_code
    assert fields["holder"] == "Booking-Holder"
    assert fields["ends_at"] == signing.wire_time(booking_in_progress.ends_at)
    assert not AgentCommand.objects.exists()


def test_override_needs_a_reason(signing_key, operator_client, agent, booking_in_progress):
    identity, _ = agent
    response = create(operator_client, identity, {"is_booking_override": True})
    assert response.status_code == 422
    assert {item["field"] for item in response.json()["error"]["details"]} == {"reason"}


def test_override_with_a_reason_restarts_during_a_booking(signing_key, operator_client, agent, booking_in_progress):
    identity, _ = agent
    response = create(operator_client, identity, {"is_booking_override": True, "reason": "Frozen machine"})
    assert response.status_code == 201
    assert response.json()["data"]["is_booking_override"] is True
    assert response.json()["data"]["reason"] == "Frozen machine"


def test_out_of_range_parameters_are_refused(signing_key, operator_client, agent):
    identity, _ = agent
    response = create(operator_client, identity, {"params": {"delay_seconds": 5}, "ttl_seconds": 10})
    assert response.status_code == 422
    fields = {item["field"] for item in response.json()["error"]["details"]}
    assert fields == {"params.delay_seconds", "ttl_seconds"}


def test_inactive_agent_cannot_be_restarted(signing_key, operator_client):
    identity, _ = make_agent(state=AgentIdentity.State.REVOKED)
    response = create(operator_client, identity)
    assert response.status_code == 409
    assert error_code(response) == "agent_not_active"


def test_unknown_agent_is_not_found(signing_key, operator_client):
    response = operator_client.post(
        "/api/agents/999999/commands", {"action": "restart"}, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4())
    )
    assert response.status_code == 404


def test_feature_off_without_keys(operator_client, agent):
    identity, _ = agent
    response = create(operator_client, identity)
    assert response.status_code == 503
    assert error_code(response) == "feature_unavailable"


def test_user_without_agent_manage_is_forbidden(signing_key, agent):
    identity, _ = agent
    viewer = client_for(make_user("cmd-member", "member"))
    assert create(viewer, identity).status_code == 403
    assert viewer.get(commands_url(identity)).status_code == 403


def test_rate_limit_is_twenty_per_operator_per_ten_minutes(signing_key, operator, operator_client):
    agents = [make_agent()[0] for _ in range(21)]
    for agent in agents[:20]:
        assert create(operator_client, agent).status_code == 201
    response = create(operator_client, agents[20])
    assert response.status_code == 429
    assert error_code(response) == "rate_limited"


# --- Operator: read and cancel ------------------------------------------------------------------------------------


def test_list_and_detail(signing_key, operator_client, agent):
    identity, _ = agent
    created = create(operator_client, identity).json()["data"]

    listed = operator_client.get(commands_url(identity))
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["data"]] == [created["id"]]
    detail = operator_client.get(f"{commands_url(identity)}/{created['id']}")
    assert detail.status_code == 200
    assert detail.json()["data"]["created_by"]["username"] == "cmd-operator"


def test_command_of_another_agent_is_not_found(signing_key, operator_client, agent):
    identity, _ = agent
    other, _ = make_agent()
    created = create(operator_client, identity).json()["data"]
    assert operator_client.get(f"{commands_url(other)}/{created['id']}").status_code == 404


def test_cancel_queued_command_and_repeat_is_a_no_op(signing_key, operator_client, agent):
    identity, _ = agent
    created = create(operator_client, identity).json()["data"]
    url = f"{commands_url(identity)}/{created['id']}/actions/cancel"

    first = operator_client.post(url)
    second = operator_client.post(url)
    assert first.status_code == second.status_code == 200
    assert first.json()["data"]["status"]["value"] == "cancelled"
    assert create(operator_client, identity).status_code == 201  # the slot is free again


def test_cancel_after_ack_is_refused(signing_key, operator_client, agent, django_capture_on_commit_callbacks):
    identity, device_key = agent
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks)
    agent_post(identity, device_key, CLAIM)
    assert report(identity, device_key, command, "acked").status_code == 200

    response = operator_client.post(f"{commands_url(identity)}/{command.pk}/actions/cancel")
    assert response.status_code == 409
    assert error_code(response) == "not_cancellable"


def test_ack_after_cancel_is_refused_so_the_agent_does_not_restart(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, device_key = agent
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks)
    agent_post(identity, device_key, CLAIM)
    operator_client.post(f"{commands_url(identity)}/{command.pk}/actions/cancel")

    response = report(identity, device_key, command, "acked")
    assert response.status_code == 409
    assert error_code(response) == "invalid_transition"


# --- Agent: heartbeat, claim, report ------------------------------------------------------------------------------


def test_heartbeat_hints_pending_commands_only_once_signed(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, device_key = agent
    create(operator_client, identity)  # on_commit not run: unsigned
    assert agent_post(identity, device_key, "/agent/heartbeat").json()["data"]["pending_commands"] == 0
    application.sign_command(AgentCommand.objects.get().pk)
    assert agent_post(identity, device_key, "/agent/heartbeat").json()["data"]["pending_commands"] == 1


def test_claim_dispatches_once_and_returns_the_same_envelope_again(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, device_key = agent
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks)

    first = agent_post(identity, device_key, CLAIM)
    command.refresh_from_db()
    dispatched_at = command.dispatched_at
    second = agent_post(identity, device_key, CLAIM)
    command.refresh_from_db()

    assert first.status_code == second.status_code == 200
    assert first.json()["data"] == second.json()["data"] == [command.envelope]
    assert command.status == S.DISPATCHED
    assert command.dispatched_at == dispatched_at


def test_claim_returns_nothing_for_another_agent(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, _ = agent
    queue_signed(operator_client, identity, django_capture_on_commit_callbacks)
    other, other_key = make_agent()
    assert agent_post(other, other_key, CLAIM).json()["data"] == []


def test_unsigned_claim_is_unauthenticated(signing_key):
    assert APIClient().post(CLAIM, {}, format="json").status_code == 401


def test_full_restart_lifecycle(signing_key, operator_client, agent, django_capture_on_commit_callbacks):
    identity, device_key = agent
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks)
    agent_post(identity, device_key, CLAIM)
    boot_before = "2026-12-21T08:00:00Z"
    boot_after = "2026-12-21T10:01:00Z"

    assert report(identity, device_key, command, "acked").json()["data"]["status"]["value"] == "acked"
    assert report(identity, device_key, command, "reboot_pending", boot_time=boot_before).status_code == 200
    done = report(identity, device_key, command, "succeeded", boot_time=boot_after, result_code="ok")

    assert done.status_code == 200
    command.refresh_from_db()
    assert command.status == S.SUCCEEDED
    assert command.acked_at and command.reboot_pending_at and command.completed_at
    assert signing.wire_time(command.pre_boot_at) == boot_before
    assert signing.wire_time(command.post_boot_at) == boot_after
    assert command.result_code == "ok"


def test_succeeded_straight_from_dispatched_sets_acked_at(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, device_key = agent
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks)
    agent_post(identity, device_key, CLAIM)
    assert report(identity, device_key, command, "succeeded", boot_time="2026-12-21T10:01:00Z").status_code == 200
    command.refresh_from_db()
    assert command.acked_at is not None and command.completed_at is not None


def test_repeating_a_report_is_a_no_op(signing_key, operator_client, agent, django_capture_on_commit_callbacks):
    identity, device_key = agent
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks)
    agent_post(identity, device_key, CLAIM)
    report(identity, device_key, command, "acked")
    command.refresh_from_db()
    acked_at = command.acked_at

    assert report(identity, device_key, command, "acked").status_code == 200
    command.refresh_from_db()
    assert command.acked_at == acked_at


def test_report_on_an_undispatched_command_is_refused(signing_key, operator_client, agent):
    identity, device_key = agent
    command = AgentCommand.objects.get(pk=create(operator_client, identity).json()["data"]["id"])
    response = report(identity, device_key, command, "acked")
    assert response.status_code == 409
    assert error_code(response) == "invalid_transition"


def test_reboot_pending_needs_boot_time(signing_key, operator_client, agent, django_capture_on_commit_callbacks):
    identity, device_key = agent
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks)
    agent_post(identity, device_key, CLAIM)
    assert report(identity, device_key, command, "reboot_pending").status_code == 422


def test_rejection_by_the_agent_is_terminal(signing_key, operator_client, agent, django_capture_on_commit_callbacks):
    identity, device_key = agent
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks)
    agent_post(identity, device_key, CLAIM)
    response = report(identity, device_key, command, "rejected_by_agent", result_code="bad_signature")
    assert response.status_code == 200
    command.refresh_from_db()
    assert command.status == S.REJECTED_BY_AGENT
    assert command.acked_at is None and command.completed_at is not None


def test_another_agent_cannot_report_on_the_command(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, _ = agent
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks)
    other, other_key = make_agent()
    assert report(other, other_key, command, "acked").status_code == 404


def test_report_replays_with_an_idempotency_key(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, device_key = agent
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks)
    agent_post(identity, device_key, CLAIM)
    path = f"/agent/commands/{command.pk}/actions/report"
    key = str(uuid.uuid4())

    first = agent_post(identity, device_key, path, {"status": "acked"}, HTTP_IDEMPOTENCY_KEY=key)
    second = agent_post(identity, device_key, path, {"status": "acked"}, HTTP_IDEMPOTENCY_KEY=key)
    assert first.status_code == second.status_code == 200
    assert second["Idempotency-Replayed"] == "true"


def test_command_keys_endpoint_and_info_capability(signing_key, agent):
    identity, device_key = agent
    keys = agent_get(identity, device_key, "/agent/command-keys")
    assert keys.status_code == 200
    public = signing_key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    assert keys.json()["data"] == [
        {"key_id": "cmd-test-1", "public_key": base64.urlsafe_b64encode(public).rstrip(b"=").decode()}
    ]


def test_command_keys_empty_when_feature_off(agent):
    identity, device_key = agent
    assert agent_get(identity, device_key, "/agent/command-keys").json()["data"] == []


# --- Reconciliation -----------------------------------------------------------------------------------------------


def _command(operator, identity, status, **values):
    now = timezone.now()
    defaults = {
        "agent": identity,
        "action": "restart",
        "params": {"delay_seconds": 30},
        "created_by": operator,
        "status": status,
        "expires_at": now + timedelta(minutes=5),
        "envelope": {"v": 1},
    }
    if status != S.QUEUED:
        defaults["dispatched_at"] = now
    expires_at = values.pop("expires_at", None)
    command = AgentCommand.objects.create(**{**defaults, **values})
    if expires_at is not None:  # backdate creation so a past expiry still satisfies the expiry constraint
        AgentCommand.objects.filter(pk=command.pk).update(
            created_at=expires_at - timedelta(minutes=5), expires_at=expires_at
        )
    return command


def test_reconcile_expires_requeues_and_times_out(signing_key, operator):
    now = timezone.now()
    expired = _command(operator, make_agent()[0], S.DISPATCHED, expires_at=now - timedelta(seconds=1))
    stale = _command(operator, make_agent()[0], S.DISPATCHED, lease_expires_at=now - timedelta(seconds=1))
    leased = _command(operator, make_agent()[0], S.DISPATCHED, lease_expires_at=now + timedelta(seconds=60))
    silent = _command(operator, make_agent()[0], S.ACKED, acked_at=now - timedelta(minutes=16))
    waiting = _command(operator, make_agent()[0], S.ACKED, acked_at=now - timedelta(minutes=5))

    first = application.reconcile_commands(now=now)
    second = application.reconcile_commands(now=now)

    assert first == {"expired": 1, "requeued": 1, "resigned": 0, "shut_down": 0, "timed_out": 1}
    assert second == {"expired": 0, "requeued": 0, "resigned": 0, "shut_down": 0, "timed_out": 0}
    statuses = {c.pk: c.status for c in AgentCommand.objects.all()}
    assert statuses[expired.pk] == S.EXPIRED
    assert statuses[stale.pk] == S.QUEUED
    assert statuses[leased.pk] == S.DISPATCHED
    assert statuses[silent.pk] == S.TIMED_OUT
    assert statuses[waiting.pk] == S.ACKED


def test_expired_command_is_never_claimed(signing_key, operator, agent):
    identity, device_key = agent
    _command(operator, identity, S.QUEUED, expires_at=timezone.now() - timedelta(seconds=1))
    assert agent_post(identity, device_key, CLAIM).json()["data"] == []


def test_sign_command_is_safe_to_run_twice(signing_key, operator_client, agent):
    identity, _ = agent
    command_id = create(operator_client, identity).json()["data"]["id"]
    assert application.sign_command(command_id) is True
    envelope = AgentCommand.objects.get(pk=command_id).envelope
    assert application.sign_command(command_id) is False
    assert AgentCommand.objects.get(pk=command_id).envelope == envelope


# --- Review follow-ups: expiry, boot time, audit, re-signing, query budgets ------------------------------------------


def _dispatched(operator_client, identity, device_key, capture):
    command = queue_signed(operator_client, identity, capture)
    agent_post(identity, device_key, CLAIM)
    command.refresh_from_db()
    return command


def _expire(command):
    AgentCommand.objects.filter(pk=command.pk).update(
        created_at=timezone.now() - timedelta(minutes=10), expires_at=timezone.now() - timedelta(seconds=1)
    )


@pytest.mark.parametrize(
    ("status", "fields"),
    [
        ("acked", {}),
        ("reboot_pending", {"boot_time": "2026-12-21T08:00:00Z"}),
        ("succeeded", {"boot_time": "2026-12-21T10:01:00Z"}),
    ],
)
def test_expired_dispatched_command_cannot_be_started(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks, status, fields
):
    identity, device_key = agent
    command = _dispatched(operator_client, identity, device_key, django_capture_on_commit_callbacks)
    _expire(command)

    response = report(identity, device_key, command, status, **fields)

    assert response.status_code == 409
    assert error_code(response) == "invalid_transition"
    command.refresh_from_db()
    assert command.status == S.DISPATCHED


def test_agent_can_still_reject_an_expired_command(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, device_key = agent
    command = _dispatched(operator_client, identity, device_key, django_capture_on_commit_callbacks)
    _expire(command)
    assert report(identity, device_key, command, "rejected_by_agent", result_code="expired").status_code == 200


def test_acknowledged_command_finishes_after_its_expiry(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, device_key = agent
    command = _dispatched(operator_client, identity, device_key, django_capture_on_commit_callbacks)
    report(identity, device_key, command, "acked")
    _expire(command)
    assert report(identity, device_key, command, "succeeded", boot_time="2026-12-21T10:01:00Z").status_code == 200


def test_succeeded_needs_a_boot_after_the_restart_started(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks
):
    identity, device_key = agent
    command = _dispatched(operator_client, identity, device_key, django_capture_on_commit_callbacks)
    report(identity, device_key, command, "reboot_pending", boot_time="2026-12-21T08:00:00Z")

    same_boot = report(identity, device_key, command, "succeeded", boot_time="2026-12-21T08:00:00Z")
    assert same_boot.status_code == 409
    later = report(identity, device_key, command, "succeeded", boot_time="2026-12-21T10:01:00Z")
    assert later.status_code == 200


def test_cancel_records_who_cancelled_and_logs_the_transition(signing_key, operator, operator_client, agent, caplog):
    identity, _ = agent
    created = create(operator_client, identity).json()["data"]
    assert created["cancelled_by"] is None

    with caplog.at_level("INFO", logger="core.agents.features.commands.application"):
        response = operator_client.post(f"{commands_url(identity)}/{created['id']}/actions/cancel")

    assert response.json()["data"]["cancelled_by"]["username"] == operator.username
    record = next(
        r for r in caplog.records if r.getMessage() == "agent_command.transition" and r.to_status == "cancelled"
    )
    assert (record.from_status, record.to_status, record.actor_id) == ("queued", "cancelled", operator.pk)
    assert not any(
        "sig" in str(getattr(r, "__dict__", {})).lower() and "envelope" in r.getMessage() for r in caplog.records
    )


def test_database_keeps_cancelled_by_on_cancelled_commands_only(signing_key, operator, agent):
    identity, _ = agent
    with pytest.raises(IntegrityError), transaction.atomic():
        AgentCommand.objects.create(
            agent=identity,
            action="restart",
            created_by=operator,
            cancelled_by=operator,
            expires_at=timezone.now() + timedelta(minutes=5),
        )


def test_reconcile_resigns_a_command_whose_signing_was_lost(signing_key, operator_client, agent):
    identity, _ = agent
    command_id = create(operator_client, identity).json()["data"]["id"]  # on_commit not run: signing "lost"
    AgentCommand.objects.filter(pk=command_id).update(created_at=timezone.now() - timedelta(seconds=31))

    counts = application.reconcile_commands()  # eager Celery: the re-enqueued task signs at once

    assert counts["resigned"] == 1
    assert AgentCommand.objects.get(pk=command_id).envelope is not None
    assert application.reconcile_commands()["resigned"] == 0


def test_reconcile_does_not_resign_a_fresh_command(signing_key, operator_client, agent):
    identity, _ = agent
    create(operator_client, identity)
    assert application.reconcile_commands()["resigned"] == 0


def test_timeout_batch_is_not_blocked_by_rows_that_are_not_yet_due(signing_key, operator, monkeypatch):
    monkeypatch.setattr(application, "RECONCILE_BATCH", 2)
    now = timezone.now()
    for _ in range(3):  # open, older acked_at order first, but long delays make them not yet due
        _command(
            operator,
            make_agent()[0],
            S.ACKED,
            acked_at=now - timedelta(minutes=20),
            params={"delay_seconds": 600},
        )
    due = _command(operator, make_agent()[0], S.ACKED, acked_at=now - timedelta(minutes=16))

    application.reconcile_commands(now=now)

    assert AgentCommand.objects.get(pk=due.pk).status == S.TIMED_OUT


# Query budgets (query-performance instructions): constant in the number of rows.


def test_list_query_budget_is_constant(signing_key, operator, operator_client, agent, django_assert_max_num_queries):
    identity, _ = agent
    for status in (S.CANCELLED, S.EXPIRED, S.QUEUED):
        values = {"completed_at": timezone.now()} if status != S.QUEUED else {}
        _command(operator, identity, status, envelope=None, **values)
    with django_assert_max_num_queries(8) as captured:
        assert len(operator_client.get(commands_url(identity)).json()["data"]) == 3
    one_page = len(captured.captured_queries)
    for _ in range(5):
        _command(operator, identity, S.EXPIRED, envelope=None, completed_at=timezone.now())
    with django_assert_max_num_queries(one_page):
        operator_client.get(commands_url(identity))


def test_detail_claim_report_and_heartbeat_budgets(
    signing_key, operator_client, agent, django_capture_on_commit_callbacks, django_assert_max_num_queries
):
    identity, device_key = agent
    command = queue_signed(operator_client, identity, django_capture_on_commit_callbacks)
    with django_assert_max_num_queries(8):
        operator_client.get(f"{commands_url(identity)}/{command.pk}")
    with django_assert_max_num_queries(8):
        agent_post(identity, device_key, CLAIM)
    with django_assert_max_num_queries(10):
        report(identity, device_key, command, "acked")
    with django_assert_max_num_queries(8):
        agent_post(identity, device_key, "/agent/heartbeat")
