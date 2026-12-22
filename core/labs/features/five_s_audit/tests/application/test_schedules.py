"""Schedules: create, rotation, the tick (I7 expiry, idempotency), entry reminders and trends."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from django.utils import timezone

from core.labs.features.five_s_audit import application, queries
from core.labs.features.five_s_audit.application.schedules import add_months, next_due
from core.labs.features.five_s_audit.exceptions import (
    FiveSPermissionDeniedError,
    FiveSScheduleExistsError,
    InvalidScheduleError,
)
from core.labs.features.five_s_audit.tests.application.test_audits import submittable
from core.labs.features.five_s_audit.tests.factories import make_room, make_user, seed_template
from core.labs.models.auditing.five_s import FiveSAudit, FiveSSchedule
from core.websocket.models import Notification

pytestmark = pytest.mark.django_db


def schedule(actor, room, *, start=None, cadence="weekly", lead_days=2, rotation=()):
    return application.create_schedule(
        application.CreateScheduleInput(
            target_kind="room",
            target_id=room.pk,
            template_id=seed_template().pk,
            cadence=cadence,
            start_date=start or timezone.localdate(),
            lead_days=lead_days,
            rotation=tuple(user.pk for user in rotation),
        ),
        actor=actor,
    )


def test_cadence_arithmetic_clamps_month_ends():
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2026, 11, 30), 2) == date(2027, 1, 30)
    assert next_due(date(2026, 12, 21), "every_2_weeks") == date(2027, 1, 4)


class TestCreate:
    def test_only_managers_create_and_one_active_per_target(self, admin, operator, room):
        with pytest.raises(FiveSPermissionDeniedError):
            schedule(operator, room)
        created = schedule(admin, room, rotation=[operator])
        assert created.next_due_date == timezone.localdate()
        assert [u.pk for u in created.rotation_users] == [operator.pk]
        with pytest.raises(FiveSScheduleExistsError):
            schedule(admin, room)

    def test_rotation_needs_active_users_and_lead_days_are_bounded(self, admin, room):
        gone = make_user("coord", username="gone")
        gone.is_active = False
        gone.save(update_fields=["is_active"])
        with pytest.raises(InvalidScheduleError):
            schedule(admin, room, rotation=[gone])
        with pytest.raises(InvalidScheduleError):
            schedule(admin, room, lead_days=31)

    def test_deactivate_keeps_open_audits(self, admin, operator, room):
        created = schedule(admin, room, rotation=[operator])
        application.tick_schedules()
        application.deactivate_schedule(created.pk, actor=admin)
        assert FiveSSchedule.objects.get(pk=created.pk).is_active is False
        assert FiveSAudit.objects.filter(schedule_id=created.pk, status="scheduled").count() == 1


class TestTick:
    def test_tick_creates_one_scheduled_audit_and_rotates(self, admin, room):
        first = make_user("coord", username="first")
        second = make_user("coord", username="second")
        today = timezone.localdate()
        created = schedule(admin, room, start=today + timedelta(days=2), rotation=[first, second])

        result = application.tick_schedules(today=today)
        again = application.tick_schedules(today=today)

        assert (result.created, again.created) == (1, 0)
        audit = FiveSAudit.objects.get(schedule_id=created.pk)
        assert audit.status == "scheduled"
        assert audit.auditor_id == first.pk
        assert audit.due_date == today + timedelta(days=2)
        assert audit.answers.count() == 20
        refreshed = FiveSSchedule.objects.get(pk=created.pk)
        assert refreshed.next_due_date == today + timedelta(days=9)
        assert refreshed.rotation_index == 1
        assert Notification.objects.filter(target_user=first, message__startswith="5S audit for you").exists()

    def test_not_yet_in_the_lead_window_creates_nothing(self, admin, operator, room):
        today = timezone.localdate()
        schedule(admin, room, start=today + timedelta(days=5), lead_days=2, rotation=[operator])
        assert application.tick_schedules(today=today).created == 0

    def test_empty_rotation_falls_back_to_the_owner(self, admin):
        owner = make_user("member", username="owner")
        room = make_room(owner=owner)
        schedule(admin, room)
        application.tick_schedules()
        assert FiveSAudit.objects.get(target_room=room).auditor_id == owner.pk

    def test_a_target_with_an_open_audit_gets_no_second_one(self, admin, operator, room):
        application.start_audit(
            application.StartAuditInput(
                template_id=seed_template().pk, entry_mode="paper", target_kind="room", target_id=room.pk
            ),
            actor=operator,
        )
        created = schedule(admin, room, rotation=[operator])
        result = application.tick_schedules()
        assert result.created == 0
        assert FiveSSchedule.objects.get(pk=created.pk).next_due_date > timezone.localdate()

    def test_stale_scheduled_audits_expire_and_count_a_miss(self, admin, operator, room, settings):
        settings.FIVE_S_SCHEDULED_EXPIRY_DAYS = 14
        today = timezone.localdate()
        created = schedule(admin, room, start=today, rotation=[operator])
        application.tick_schedules(today=today)

        result = application.tick_schedules(today=today + timedelta(days=15))

        assert result.expired == 1
        expired = FiveSAudit.objects.get(schedule_id=created.pk, due_date=today)
        assert expired.status == "cancelled" and expired.cancel_reason == "expired"
        assert FiveSSchedule.objects.get(pk=created.pk).missed_count == 1

    def test_a_scheduled_audit_is_started_by_its_auditor(self, admin, operator, room):
        schedule(admin, room, rotation=[operator])
        application.tick_schedules()
        audit = FiveSAudit.objects.get(target_room=room)
        started = application.begin_audit(audit.pk, actor=operator, entry_mode="live")
        assert started.status == "in_progress"
        assert started.entry_mode == "live"
        assert started.conducted_date == timezone.localdate()


class TestEntryReminders:
    def test_a_printed_sheet_not_entered_reminds_once_a_day(self, operator, room, settings):
        settings.FIVE_S_ENTRY_REMINDER_DAYS = 2
        audit = application.start_audit(
            application.StartAuditInput(
                template_id=seed_template().pk, entry_mode="paper", target_kind="room", target_id=room.pk
            ),
            actor=operator,
        )
        FiveSAudit.objects.filter(pk=audit.pk).update(sheet_printed_at=timezone.now() - timedelta(days=3))

        assert application.remind_entries() == 1
        assert application.remind_entries() == 0
        assert (
            Notification.objects.filter(target_user=operator, message__startswith="5S results to enter").count() == 1
        )


def test_trend_lists_scored_audits_oldest_first(operator, room):
    for _ in range(2):
        audit = submittable(operator, room)
        application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)
    points = queries.target_trend(actor=operator, target_kind="room", target_id=room.pk)
    assert len(points) == 2
    assert points[0].pk < points[1].pk
    stranger = make_user("member", username="stranger")
    with pytest.raises(FiveSPermissionDeniedError):
        queries.target_trend(actor=stranger, target_kind="room", target_id=room.pk)


def test_overview_lists_scheduled_targets_with_their_next_due_date(admin, operator, room):
    created = schedule(admin, room, start=timezone.localdate() + timedelta(days=10), rotation=[operator])
    rows = queries.list_overview(actor=operator)
    row = next(r for r in rows if r.target_id == room.pk)
    assert row.next_due_date == created.next_due_date
    assert row.latest_audit_id is None
