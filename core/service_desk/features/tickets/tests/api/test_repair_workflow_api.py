"""Out of service, repaired, verified, back in use, through a ticket."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from django.db import close_old_connections
from django.utils import timezone

from core.labs.models import ResourceDowntime, ResourceServiceRecord
from core.service_desk.features.tickets.application.outages import (
    StartOutageInput,
    VerifyRepairInput,
    start_outage,
    verify_repair,
)
from core.service_desk.models import Ticket, TicketResourceOutage
from tests.factories import BenchBookingFactory, BenchFactory, create_computing_equipment

TICKETS = "/api/service-desk/tickets"


@pytest.fixture
def equipment(db):
    return create_computing_equipment(sku="PC-1", name="PC 1")


@pytest.fixture
def ticket(service_desk_setup, agent_client, equipment):
    body = {
        "subject": "Broken",
        "description": "Sparks",
        "category_id": service_desk_setup["category"].id,
        "linked_resources": [{"resource_type": "equipment", "resource_id": str(equipment.pk)}],
    }
    res = agent_client.post(TICKETS, body, format="json")
    assert res.status_code == 201, res.content
    return res.json()["data"]


def _start(client, ticket, equipment, **extra):
    body = {"resource_type": "equipment", "resource_id": str(equipment.pk), "reason": "Sparks", **extra}
    return client.post(f"{TICKETS}/{ticket['key']}/actions/start-outage", body, format="json")


def _act(client, ticket, outage_id, verb, **body):
    return client.post(f"{TICKETS}/{ticket['key']}/outages/{outage_id}/actions/{verb}", body, format="json")


def _condition(equipment):
    return ResourceDowntime.objects.condition_of(equipment)


@pytest.mark.django_db
class TestRepairWorkflow:
    def test_full_cycle_with_a_failed_check(self, ticket, equipment, agent_client):
        res = _start(agent_client, ticket, equipment)
        assert res.status_code == 200, res.content
        data = res.json()["data"]
        assert data["can_manage_outages"] is True
        outage = data["outages"][0]
        assert outage["status"] == {"value": "out_of_service", "label": "Out of service"} or outage["is_open"]
        assert outage["resource"] == {"id": str(equipment.pk), "name": "PC 1", "type": "equipment"}
        assert _condition(equipment) == "out_of_service"

        early = _act(agent_client, ticket, outage["id"], "verify", is_passed=True)
        assert (early.status_code, early.json()["error"]["code"]) == (409, "invalid_state_transition")

        assert _act(agent_client, ticket, outage["id"], "record-repair", notes="New PSU").status_code == 200
        assert _condition(equipment) == "out_of_service"
        failed = _act(agent_client, ticket, outage["id"], "verify", is_passed=False, notes="Still sparks")
        assert failed.json()["data"]["outages"][0]["status"]["value"] == "out_of_service"
        assert not ResourceServiceRecord.objects.exists()

        _act(agent_client, ticket, outage["id"], "record-repair", notes="New board")
        passed = _act(agent_client, ticket, outage["id"], "verify", is_passed=True, notes="Runs")
        assert passed.status_code == 200, passed.content
        assert passed.json()["data"]["outages"][0]["is_open"] is False
        assert _condition(equipment) == "operational"
        record = ResourceServiceRecord.objects.get()
        assert (record.kind, record.result) == ("inspection", "pass")
        again = _act(agent_client, ticket, outage["id"], "verify", is_passed=True)
        assert again.status_code == 200
        assert ResourceServiceRecord.objects.count() == 1

    def test_requester_cannot_take_equipment_out_of_service(self, service_desk_setup, requester_client, equipment):
        body = {"subject": "s", "description": "d", "category_id": service_desk_setup["category"].id}
        mine = requester_client.post(TICKETS, body, format="json").json()["data"]
        assert mine["can_manage_outages"] is False
        res = _start(requester_client, mine, equipment)
        assert (res.status_code, res.json()["error"]["code"]) == (403, "permission_denied")
        assert not ResourceDowntime.objects.exists()

    def test_hidden_ticket_is_404(self, ticket, equipment, requester_client):
        assert _start(requester_client, ticket, equipment).status_code == 404

    def test_resource_must_be_linked(self, ticket, agent_client, db):
        other = create_computing_equipment(sku="PC-2", name="PC 2")
        assert _start(agent_client, ticket, other).status_code == 422

    def test_second_outage_is_refused(self, ticket, equipment, agent_client):
        _start(agent_client, ticket, equipment)
        res = _start(agent_client, ticket, equipment)
        assert (res.status_code, res.json()["error"]["code"]) == (409, "resource_already_out_of_service")

    def test_booked_bench_is_refused_until_the_bookings_may_be_cancelled(self, service_desk_setup, agent_client):
        bench = BenchFactory()
        now = timezone.now()
        booking = BenchBookingFactory(
            bench=bench, starts_at=now - timedelta(hours=1), ends_at=now + timedelta(hours=2)
        )
        body = {
            "subject": "Bench",
            "description": "d",
            "category_id": service_desk_setup["category"].id,
            "linked_resources": [{"resource_type": "bench", "resource_id": str(bench.pk)}],
        }
        filed = agent_client.post(TICKETS, body, format="json").json()["data"]
        res = _start(agent_client, filed, bench, resource_type="bench")
        assert res.status_code == 409, res.content
        booking.refresh_from_db()
        assert booking.status == "reserved"
        assert not TicketResourceOutage.objects.exists()

        res = _start(agent_client, filed, bench, resource_type="bench", cancel_conflicting_bookings=True)
        assert res.status_code == 200, res.content
        booking.refresh_from_db()
        assert booking.status == "cancelled"

    def test_license_and_unknown_fields_are_422(self, ticket, equipment, agent_client):
        assert _start(agent_client, ticket, equipment, resource_type="license").status_code == 422
        assert _start(agent_client, ticket, equipment, nope=1).status_code == 422

    def test_cancel_ends_the_downtime_without_a_record(self, ticket, equipment, agent_client):
        outage = _start(agent_client, ticket, equipment).json()["data"]["outages"][0]
        res = _act(agent_client, ticket, outage["id"], "cancel", reason="Wrong unit")
        assert res.json()["data"]["outages"][0]["status"]["value"] == "cancelled"
        assert _condition(equipment) == "operational"
        assert not ResourceServiceRecord.objects.exists()

    def test_overdue_schedule_needs_a_new_due_date_and_future_one_is_kept(self, ticket, equipment, agent_client):
        now = timezone.now()
        record = ResourceServiceRecord.for_new_resource(
            equipment,
            kind="calibration",
            performed_at=now - timedelta(days=400),
            next_due_at=now - timedelta(days=35),
            result="pass",
        )
        record.save()
        outage = _start(agent_client, ticket, equipment).json()["data"]["outages"][0]
        _act(agent_client, ticket, outage["id"], "record-repair", notes="Fixed")
        res = _act(agent_client, ticket, outage["id"], "verify", is_passed=True, service_kind="calibration")
        assert res.status_code == 422
        assert res.json()["error"]["details"][0]["field"] == "next_due_at"
        assert _condition(equipment) == "out_of_service"
        due = (now + timedelta(days=365)).isoformat()
        ok = _act(
            agent_client, ticket, outage["id"], "verify", is_passed=True, service_kind="calibration", next_due_at=due
        )
        assert ok.status_code == 200, ok.content

    @pytest.mark.parametrize("is_required", [False, True])
    def test_resolving_with_an_unverified_repair(
        self, is_required, ticket, equipment, agent_client, service_desk_setup
    ):
        settings = service_desk_setup["settings"]
        settings.repair_verification_required = is_required
        settings.save()
        url = f"{TICKETS}/{ticket['key']}/actions/transition"
        body = {"to_status_id": service_desk_setup["status_active"].id, "version": ticket["version"]}
        agent_client.post(url, body, format="json")
        version = _start(agent_client, ticket, equipment).json()["data"]["version"]
        body = {
            "to_status_id": service_desk_setup["status_resolved"].id,
            "version": version,
            "resolution_summary": "done",
        }
        res = agent_client.post(url, body, format="json")
        if is_required:
            assert (res.status_code, res.json()["error"]["code"]) == (409, "repair_verification_required")
        else:
            assert res.status_code == 200, res.content
            assert Ticket.objects.get().activities.filter(payload__unverified_outages=1).exists()


@pytest.mark.django_db(transaction=True)
def test_two_tickets_cannot_take_one_resource_out_of_service(
    ticket, equipment, agent_client, agent_user, service_desk_setup
):
    body = {
        "subject": "Same",
        "description": "d",
        "category_id": service_desk_setup["category"].id,
        "linked_resources": [{"resource_type": "equipment", "resource_id": str(equipment.pk)}],
    }
    second = agent_client.post(TICKETS, body, format="json").json()["data"]
    barrier = threading.Barrier(2)

    def run(key):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            start_outage(StartOutageInput(key, "equipment", str(equipment.pk), "x"), actor=agent_user)
            return "ok"
        except Exception as error:  # noqa: BLE001 - the outcome is asserted below
            return getattr(error, "code", repr(error))
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = sorted(pool.map(run, [ticket["key"], second["key"]]))
    assert outcomes[0] == "ok" or outcomes[1] == "ok"
    assert outcomes.count("ok") == 1
    assert set(outcomes) - {"ok"} <= {"resource_already_out_of_service", "downtime_overlap"}
    assert TicketResourceOutage.objects.count() == 1
    assert ResourceDowntime.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_verification_writes_one_service_record(ticket, equipment, agent_client, agent_user):
    outage = _start(agent_client, ticket, equipment).json()["data"]["outages"][0]
    _act(agent_client, ticket, outage["id"], "record-repair", notes="Fixed")
    barrier = threading.Barrier(2)

    def run(_):
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return verify_repair(VerifyRepairInput(ticket["key"], outage["id"], True), actor=agent_user).status
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(run, range(2))) == ["returned", "returned"]
    assert ResourceServiceRecord.objects.count() == 1
