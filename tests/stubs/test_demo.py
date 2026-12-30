"""The demo lab: every area has believable data, a rerun adds nothing, and a later run adds only what is new.

The lab is built once for the module, with days instead of months of bookings, at a fixed time.
"""

from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.core.management import call_command
from django.db import connection, transaction
from django.test import override_settings
from freezegun import freeze_time

from core.labs.features.benches.queries.setup_templates import check_setup_template
from core.labs.features.procurement.public import signed_record_count, verify_requisition_audit_chain
from core.labs.models import (
    Bench,
    BenchBooking,
    BenchBookingLimit,
    BenchSetupTemplate,
    ComputingActivity,
    Equipment,
    EquipmentConnection,
    EquipmentLoan,
    Expense,
    ExpensePayment,
    GoodsReceipt,
    LabSessionLog,
    LicenseStatusRecord,
    Requisition,
    RequisitionItemResource,
    RequisitionTransaction,
    ResourceServiceRecord,
)
from core.service_desk.models import Ticket, TicketComment
from core.users.public import StubIdentitiesDisabled
from tools.stubs import dev
from tools.stubs.demo import bookings, cli
from tools.stubs.demo.people import DemoUnavailable
from tools.stubs.demo.timeline import Calendar, load
from tools.stubs.testing import stub_entra_environment

LAB_TIME = ZoneInfo("Asia/Ho_Chi_Minh")
AFTERNOON = datetime(2026, 6, 17, 14, 20, tzinfo=LAB_TIME)  # a Wednesday
NIGHT = datetime(2027, 2, 28, 2, 5, tzinfo=LAB_TIME)  # a Sunday
MODELS = (
    BenchBooking,
    LabSessionLog,
    Requisition,
    RequisitionTransaction,
    BenchSetupTemplate,
    Equipment,
    EquipmentConnection,
    EquipmentLoan,
    Expense,
    ExpensePayment,
    ResourceServiceRecord,
    Ticket,
    TicketComment,
)


def _short_history(name):
    spec = load(name)
    return {**spec, "history_days": 8} if name == "bookings" else spec


def _counts():
    return {model.__name__: model._default_manager.count() for model in MODELS}


@pytest.fixture(
    scope="module",
    params=[(AFTERNOON, False), (NIGHT, True)],
    ids=["weekday-afternoon", "weekend-night-with-required-approval"],
)
def demo_lab(request, django_db_setup, django_db_blocker, stub_issuer, tmp_path_factory):
    """One seeded lab, rolled back after the module. Each test runs in a savepoint inside it."""
    now, approval_required = request.param
    media = tmp_path_factory.mktemp("media")
    with (
        pytest.MonkeyPatch.context() as patch,
        django_db_blocker.unblock(),
        override_settings(MEDIA_ROOT=str(media), PROCUREMENT_APPROVAL_REQUIRED=approval_required),
        stub_entra_environment(stub_issuer),
        transaction.atomic(),
    ):
        patch.setenv("LABMANGO_STUB_HOME", str(tmp_path_factory.mktemp("stub-home")))
        patch.setattr(bookings, "load", _short_history)
        call_command("provision_reference_data", verbosity=0)
        with freeze_time(now):
            yield now, cli.seed()
        transaction.set_rollback(True)


@pytest.mark.django_db
class TestDemoLab:
    @pytest.fixture(autouse=True)
    def _lab(self, demo_lab):
        self.now, self.report = demo_lab

    def test_nothing_is_refused_on_an_untouched_database(self):
        assert self.report.refused == Counter()

    def test_requisitions_cover_every_channel_and_stage(self):
        stages = Counter(Requisition.objects.values_list("status", flat=True))
        assert set(stages) == {"draft", "submitted", "ordered", "received", "cancelled", "returned"}
        assert len(set(Requisition.objects.values_list("sourcing_channel", flat=True))) == 5
        assert set(Requisition.objects.values_list("approvals__decision", flat=True)) >= {"approved", "rejected"}

    def test_requisition_audit_trails_are_intact_and_in_time_order(self):
        for requisition in Requisition.objects.all():
            assert verify_requisition_audit_chain(requisition_id=requisition.pk).valid
            times = list(requisition.audit_events.order_by("pk").values_list("occurred_at", flat=True))
            assert times == sorted(times)

    def test_received_goods_are_in_the_inventory_and_linked_to_their_requisition(self):
        links = RequisitionItemResource.objects.select_related("requisition_item__requisition")
        assert links.count() > 10
        for link in links:
            assert link.resource.serial_number
            assert link.requisition_item.requisition.status in {"received", "returned", "ordered"}

    def test_old_receipts_have_a_signed_copy_and_the_open_delivery_does_not(self):
        for receipt in GoodsReceipt.objects.select_related("requisition"):
            assert signed_record_count(receipt) == (0 if receipt.requisition.status == "ordered" else 1)

    def test_only_the_license_past_its_last_day_is_expired(self):
        latest = {
            record.license.sku: record.status
            for record in LicenseStatusRecord.objects.select_related("license").order_by("created", "pk")
        }
        assert [sku for sku, status in latest.items() if status == "expired"] == ["LIC-ETAS-01"]

    def test_sessions_belong_to_bookings_or_are_walk_ins(self):
        logs = LabSessionLog.objects.all()
        assert set(logs.values_list("access_type", flat=True)) >= {"booked", "ad_hoc"}
        assert not logs.filter(access_type="booked", booking__isnull=True).exists()
        assert not logs.filter(user__isnull=True).exists()
        assert all(log.login_time < log.logout_time <= self.now for log in logs)

    def test_every_bench_shows_connections_and_only_the_unfinished_ones_fail_their_setup_check(self):
        benches = Bench.objects.filter(sku__in=[item["sku"] for item in load("inventory")["benches"]])
        unfinished = set()
        for bench in benches:
            assert EquipmentConnection.objects.filter(
                source__bench_assignments__bench=bench,
                source__bench_assignments__unassigned_at__isnull=True,
                disconnected_at__isnull=True,
            ).exists()
            if not check_setup_template(template_id=bench.setup_template_id, bench_id=bench.pk)["is_connected"]:
                unfinished.add(bench.sku)
        assert unfinished == {"HIL-04", "HIL-05", "ECU-03", "ECU-04"}

    def test_connections_include_a_shared_instrument_and_an_ended_one(self):
        ecu = Equipment.objects.get(bench_assignments__bench__sku="ECU-02", kind__name="ECU sample")
        shared = ecu.connections_out.get()
        assert shared.target.sku == "OSC-001"
        assert shared.disconnected_at is None
        moved = ecu.connections_in.filter(connection_type="can")
        assert list(moved.order_by("connected_at").values_list("source_port", "end_reason")) == [
            ("CH2", "removed"),
            ("CH1", ""),
        ]

    def test_bookings_have_a_past_and_a_future(self):
        statuses = set(BenchBooking.objects.values_list("status", flat=True))
        assert statuses >= {"completed", "cancelled", "reserved", "in_progress"}
        assert BenchBooking.objects.filter(starts_at__gt=self.now, approval_status="pending").exists()

    def test_benches_are_in_use_now(self):
        on_benches = ComputingActivity.objects.filter(
            computing__bench_assignments__bench__isnull=False,
            computing__bench_assignments__unassigned_at__isnull=True,
        )
        states = Counter(on_benches.values_list("status", flat=True))
        assert states["active"] + states["inactive"] >= 5
        assert states["offline"] == 1

    def test_money_is_paid_only_up_to_today(self):
        assert Expense.objects.count() == len(load("finance")["expenses"])
        assert ExpensePayment.objects.count() > 50
        assert not ExpensePayment.objects.filter(paid_at__gt=self.now).exists()

    def test_nothing_shown_to_people_is_called_a_stub(self):
        names = [
            *Bench.objects.values_list("name", flat=True),
            *Equipment.objects.values_list("name", flat=True),
            *Requisition.objects.values_list("creator__display_name", flat=True),
            *Ticket.objects.values_list("subject", flat=True),
        ]
        assert not [name for name in names if not name or "stub" in name.lower()]

    def test_a_second_run_adds_nothing(self):
        before = _counts()
        again = cli.seed()
        assert again.done == Counter()
        assert _counts() == before

    def test_a_run_without_the_daily_figures_repeats_no_step(self, monkeypatch):
        """A run that stopped on its first days replays from the start, so each step must see it is already done."""
        monkeypatch.setattr(bookings.Bookings, "replayed_until", lambda self: None)
        before = _counts()
        cli.seed()
        assert _counts() == before

    def test_a_later_run_adds_only_the_days_since(self):
        before = _counts()
        with freeze_time(self.now + timedelta(days=2)):
            report = cli.seed()
        after = _counts()
        assert report.done["session logs"] > 0
        assert after["BenchBooking"] > before["BenchBooking"]
        assert after["Requisition"] == before["Requisition"]
        assert after["Expense"] == before["Expense"]

    def test_sessions_that_were_live_are_logged_by_a_run_on_another_day(self):
        live = set(BenchBooking.objects.filter(status="in_progress").values_list("pk", flat=True))
        assert len(live) >= 5
        with freeze_time(self.now + timedelta(days=1)):
            cli.seed()
        assert not BenchBooking.objects.filter(pk__in=live, session_logs__isnull=True).exists()
        assert set(BenchBooking.objects.filter(pk__in=live).values_list("status", flat=True)) == {"completed"}

    @pytest.mark.parametrize("change", ["retire a bench", "delete a bench", "limit bookings"])
    def test_a_lab_changed_by_people_still_gets_its_later_days(self, change):
        bench = Bench.objects.get(sku="ECU-04")
        if change == "retire a bench":
            Bench.objects.filter(pk=bench.pk).update(lifecycle_status="retired")
        elif change == "delete a bench":
            Bench.objects.filter(pk=bench.pk).update(deleted_at=self.now)
        else:
            BenchBookingLimit.objects.create(max_active_bookings=2)
        with freeze_time(self.now + timedelta(days=4)):
            report = cli.seed()
        assert report.refused
        assert report.done["daily figures"] >= 3
        assert report.done["session logs"] > 0

    def test_a_second_seed_at_the_same_time_is_turned_away(self):
        before = _counts()
        other = connection.copy()
        try:
            with other.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_lock(%s)", [cli.SEED_LOCK])
            with pytest.raises(DemoUnavailable):
                cli.seed()
        finally:
            other.close()
        assert _counts() == before

    def test_another_backend_is_refused_before_anything_is_written(self):
        with override_settings(BACKEND_ID="workspace_b"), pytest.raises(DemoUnavailable):
            cli.seed()


@pytest.mark.django_db
def test_it_refuses_outside_local_stub_mode():
    with override_settings(ENTRA_STUB_ISSUER_ENABLED=False), pytest.raises(StubIdentitiesDisabled):
        cli.seed()


@pytest.mark.parametrize("offset", range(-9, 0))
def test_working_day_steps_never_change_places_or_land_on_a_weekend(offset):
    calendar = Calendar(anchor=AFTERNOON.date(), now=AFTERNOON)
    days = [calendar.workdays_after(offset, count) for count in range(12)]
    assert days == sorted(set(days))
    assert all(day.weekday() < 5 for day in days)


@pytest.mark.parametrize("exit_code", [0, 1])
def test_dev_seeds_the_demo_and_only_warns_when_it_fails(monkeypatch, capsys, exit_code):
    calls = []
    monkeypatch.setattr(dev.subprocess, "call", lambda command, **_: calls.append(command) or exit_code)
    dev.seed_demo()
    assert calls[0][-4:] == ["-m", "tools.stubs", "demo", "seed"]
    assert ("WARNING" in capsys.readouterr().out) is bool(exit_code)
