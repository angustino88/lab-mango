"""Every status change records why (condition, lifecycle, return) and resolves bookings it blocks."""

from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.utils import timezone

from core.labs.features.equipment.application import (
    ChangeConditionInput,
    ChangeLifecycleInput,
    CreateEquipmentInput,
    HandOverEquipmentInput,
    ReserveEquipmentBatchInput,
    ReturnEquipmentInput,
    change_condition,
    change_lifecycle,
    create_equipment,
    hand_over_equipment,
    reserve_equipment_batch,
    return_equipment,
)
from core.labs.features.equipment.exceptions import EquipmentDowntimeBookingConflict
from core.labs.models import (
    Bench,
    EquipmentBooking,
    EquipmentCategory,
    EquipmentKind,
    EquipmentLoan,
    EquipmentPlacement,
    ResourceDowntime,
)
from tests.factories import create_computing_equipment


@pytest.fixture
def kind(db):
    category, _ = EquipmentCategory.objects.get_or_create(
        key="computing", defaults={"name": "Computing", "definition": "Computing", "active": True}
    )
    return EquipmentKind.objects.create(category=category, name="Record PC")


@pytest.fixture
def unit(kind):
    return create_computing_equipment(sku="REC-1", name="Record unit", kind=kind)


def _condition(unit, condition, **extra):
    return change_condition(ChangeConditionInput(equipment_id=unit.pk, condition=condition, **extra), actor=None)


def _reserve(unit, *, start_hours, length_hours=4):
    starts_at = timezone.now() + timedelta(hours=start_hours)
    reserve_equipment_batch(
        ReserveEquipmentBatchInput(
            equipment_ids=(unit.pk,),
            starts_at=starts_at,
            ends_at=starts_at + timedelta(hours=length_hours),
            borrower_name="Bao",
        ),
        actor=None,
    )
    return EquipmentBooking.objects.get(equipment_id=unit.pk, status="reserved")


def _windows(unit):
    return list(ResourceDowntime.objects.for_resource(unit).order_by("pk"))


def _hand_over(unit):
    hand_over_equipment(
        HandOverEquipmentInput(equipment_id=unit.pk, borrower_name="Di", due_at=timezone.now() + timedelta(days=1)),
        actor=None,
    )


# Condition -----------------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("reason", ["", "   "])
def test_condition_change_needs_a_reason(unit, reason):
    with pytest.raises(ValidationError) as error:
        _condition(unit, "out_of_service", reason=reason, downtime_reason="fault")
    assert "reason" in error.value.message_dict
    assert _windows(unit) == []


@pytest.mark.django_db
@pytest.mark.parametrize("condition", ["in_maintenance", "out_of_service"])
def test_out_of_use_needs_a_downtime_reason(unit, condition):
    with pytest.raises(ValidationError) as error:
        _condition(unit, condition, reason="Fan noise")
    assert "downtime_reason" in error.value.message_dict


@pytest.mark.django_db
def test_expected_end_must_be_ahead(unit):
    with pytest.raises(ValidationError) as error:
        _condition(
            unit,
            "in_maintenance",
            reason="Fan noise",
            downtime_reason="maintenance",
            ends_at=timezone.now() - timedelta(minutes=1),
        )
    assert "ends_at" in error.value.message_dict


@pytest.mark.django_db
def test_window_records_reason_notes_expected_end_and_resolution(unit):
    expected = timezone.now() + timedelta(days=2)
    _condition(unit, "in_maintenance", reason="Fan noise", downtime_reason="calibration", ends_at=expected)
    (window,) = _windows(unit)
    assert (window.condition, window.reason, window.notes, window.ends_at) == (
        "in_maintenance",
        "calibration",
        "Fan noise",
        expected,
    )

    _condition(unit, "operational", reason="Replaced the fan")

    window.refresh_from_db()
    assert window.ends_at <= timezone.now()
    assert window.notes == "Fan noise\nResolved: Replaced the fan"


@pytest.mark.django_db
def test_back_to_operational_needs_what_was_done(unit):
    _condition(unit, "out_of_service", reason="Will not boot", downtime_reason="fault")
    with pytest.raises(ValidationError) as error:
        _condition(unit, "operational", reason="")
    assert "reason" in error.value.message_dict
    assert ResourceDowntime.objects.condition_of(unit) == "out_of_service"


@pytest.mark.django_db
def test_bookings_in_the_way_are_a_conflict_until_cancelled(unit):
    booking = _reserve(unit, start_hours=2)

    with pytest.raises(EquipmentDowntimeBookingConflict) as error:
        _condition(unit, "out_of_service", reason="Dropped", downtime_reason="fault")
    assert error.value.code == "downtime_booking_conflict"
    assert error.value.details
    assert _windows(unit) == []

    _condition(unit, "out_of_service", reason="Dropped", downtime_reason="fault", cancel_conflicting_bookings=True)

    booking.refresh_from_db()
    assert booking.status == "cancelled"
    assert ResourceDowntime.objects.condition_of(unit) == "out_of_service"


@pytest.mark.django_db
def test_an_expected_end_before_the_booking_keeps_it(unit):
    booking = _reserve(unit, start_hours=48)

    _condition(
        unit,
        "in_maintenance",
        reason="Quick check",
        downtime_reason="maintenance",
        ends_at=timezone.now() + timedelta(hours=4),
    )

    booking.refresh_from_db()
    assert booking.status == "reserved"


# Lifecycle -----------------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("target", ["retired", "lost"])
def test_lifecycle_change_needs_a_reason(unit, target):
    with pytest.raises(ValidationError) as error:
        change_lifecycle(ChangeLifecycleInput(equipment_id=unit.pk, lifecycle_state=target), actor=None)
    assert "reason" in error.value.message_dict
    unit.refresh_from_db()
    assert unit.lifecycle_state == "in_service"


@pytest.mark.django_db
def test_new_unit_out_of_use_needs_a_reason(kind):
    with pytest.raises(ValidationError) as error:
        create_equipment(
            CreateEquipmentInput(
                fields=(("kind", kind), ("sku", "REC-NEW"), ("name", "New")), condition="out_of_service"
            ),
            actor=None,
        )
    assert "condition_reason" in error.value.message_dict


# Return --------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_return_needs_the_condition_it_came_back_in(unit):
    _hand_over(unit)
    with pytest.raises(ValidationError) as error:
        return_equipment(ReturnEquipmentInput(equipment_id=unit.pk), actor=None)
    assert "condition" in error.value.message_dict
    with pytest.raises(ValidationError) as error:
        return_equipment(ReturnEquipmentInput(equipment_id=unit.pk, condition="out_of_service"), actor=None)
    assert "condition_in" in error.value.message_dict
    assert EquipmentLoan.objects.get(equipment_id=unit.pk).returned_at is None


@pytest.mark.django_db
def test_return_damaged_opens_a_fault_window(unit):
    _hand_over(unit)

    return_equipment(
        ReturnEquipmentInput(equipment_id=unit.pk, condition="out_of_service", condition_in="Cracked case"),
        actor=None,
    )

    (window,) = _windows(unit)
    assert (window.condition, window.reason, window.notes) == ("out_of_service", "fault", "Returned: Cracked case")


@pytest.mark.django_db
def test_borrowed_to_in_use_is_one_return_onto_a_bench(unit):
    bench = Bench.objects.create(name="Return bench", sku="REC-BENCH")
    _hand_over(unit)

    return_equipment(
        ReturnEquipmentInput(equipment_id=unit.pk, condition="operational", condition_in="ok", bench_id=bench.pk),
        actor=None,
    )

    loan = EquipmentLoan.objects.get(equipment_id=unit.pk)
    assert loan.returned_at is not None and loan.condition_in == "ok"
    placement = EquipmentPlacement.objects.get(equipment=unit, unassigned_at__isnull=True)
    assert placement.bench_id == bench.pk
