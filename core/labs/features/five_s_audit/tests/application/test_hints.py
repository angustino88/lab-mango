"""Auto hints (spec "Auto hints"): facts next to a check, never a score."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from core.labs.features.equipment.application import PlaceEquipmentInput, place_equipment
from core.labs.features.five_s_audit import application
from core.labs.features.five_s_audit.application import hints
from core.labs.features.five_s_audit.tests.application.test_audits import start, submittable
from core.labs.features.five_s_audit.tests.application.test_fixes import raise_fix
from core.labs.features.five_s_audit.tests.factories import make_room, make_user
from core.labs.models import Equipment, ResourceServiceRecord
from tests.factories import create_computing_equipment

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("every_hint_on_the_room_checklist")]


def hint(audit, source):
    answer = audit.answers.filter(template_check__auto_source=source).order_by("id").first()
    return answer.hint, answer.hint_score


def overdue_unit_in(room, sku):
    unit = create_computing_equipment(sku=sku, name=sku)
    Equipment.objects.filter(pk=unit.pk).update(calibration_required=True)
    ResourceServiceRecord.for_new_resource(
        unit,
        kind="calibration",
        performed_at=timezone.now() - timedelta(days=400),
        next_due_at=timezone.now() - timedelta(days=1),
        result="pass",
    ).save()
    place_equipment(PlaceEquipmentInput(equipment_id=unit.pk, room_id=room.pk), actor=None)
    return unit


def test_a_first_audit_gets_plain_start_hints(operator, room):
    audit = start(operator, room)

    assert hint(audit, "calibration") == ("No equipment here is past its calibration date.", 5)
    assert hint(audit, "previous_fixes") == ("No earlier audit of this place.", None)
    assert hint(audit, "trend") == ("No earlier scores for this place.", None)
    assert hint(audit, "schedule") == ("", None)
    # A hint never fills the score.
    assert not audit.answers.exclude(score__isnull=True).exists()


def test_calibration_counts_overdue_units_placed_in_the_room(operator, room):
    overdue_unit_in(room, "5S-CAL-1")
    overdue_unit_in(room, "5S-CAL-2")
    overdue_unit_in(make_room(), "5S-CAL-3")  # elsewhere, not counted

    audit = start(operator, room)

    assert hint(audit, "calibration") == ("2 units here are past the calibration date.", 3)


def test_previous_fixes_and_trend_come_from_the_last_scored_audit(operator, room):
    first = submittable(operator, room)
    owner = make_user("member", username="hint-fixer")
    raise_fix(first, operator, owner, title="Label drawer")
    raise_fix(first, operator, owner, title="Sweep floor")
    application.submit_audit(application.SubmitAuditInput(audit_id=first.pk), actor=operator)

    second = start(operator, room)

    assert second.previous_audit_id == first.pk
    assert hint(second, "previous_fixes") == ("Fixes from the last audit: 2 open.", None)
    assert hint(second, "trend") == ("Last scores, newest first: 100%.", None)


def test_schedule_hint_is_set_at_submit(operator, room):
    audit = submittable(operator, room)
    application.submit_audit(application.SubmitAuditInput(audit_id=audit.pk), actor=operator)
    assert hint(audit, "schedule") == ("Not on a schedule.", None)


def test_schedule_hint_text_for_late_and_on_time_walks(operator, room):
    audit = start(operator, room)
    audit.conducted_date = timezone.localdate()
    audit.due_date = audit.conducted_date - timedelta(days=3)
    assert hints.schedule_hint(audit).startswith("Walked 3 days late (due ")
    audit.due_date = audit.conducted_date
    assert hints.schedule_hint(audit).startswith("Walked on time (due ")


def test_a_failing_hint_does_not_block_the_start(operator, room, monkeypatch):
    def broken(**_):
        raise RuntimeError("equipment is down")

    monkeypatch.setattr(hints, "count_calibration_overdue_at", broken)
    audit = start(operator, room)
    assert hint(audit, "calibration") == ("", None)
    assert hint(audit, "trend") == ("No earlier scores for this place.", None)
