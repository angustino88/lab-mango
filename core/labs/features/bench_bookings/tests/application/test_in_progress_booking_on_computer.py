"""public.in_progress_booking_on_computer: the booking an agent restart would interrupt."""

from datetime import timedelta

from django.utils import timezone

from core.labs.features.bench_bookings.public import bookings_in_progress, in_progress_booking_on_computer
from core.labs.models import BenchBooking, BookingStatus, EquipmentAssignment


def _computer(bench):
    return EquipmentAssignment.objects.get(bench=bench, unassigned_at__isnull=True).equipment


def _booking(make_booking, status):
    now = timezone.now()
    return make_booking(starts_at=now - timedelta(hours=1), ends_at=now + timedelta(hours=1), status=status)


def test_in_progress_booking_on_the_computers_bench(bench, make_booking, actor):
    booking = _booking(make_booking, BookingStatus.IN_PROGRESS)
    BenchBooking.objects.filter(pk=booking.pk).update(requester=actor)

    found = in_progress_booking_on_computer(computing_id=_computer(bench).pk)

    assert found is not None
    assert found.booking_id == booking.pk
    assert found.booking_code == booking.booking_code
    assert found.ends_at == booking.ends_at
    assert found.holder_display_name == (actor.display_name or actor.username)


def test_holder_is_blank_without_a_requester(bench, make_booking):
    booking = _booking(make_booking, BookingStatus.IN_PROGRESS)
    BenchBooking.objects.filter(pk=booking.pk).update(requester=None)
    found = in_progress_booking_on_computer(computing_id=_computer(bench).pk)
    assert found is not None and found.holder_display_name == ""


def test_a_reserved_booking_is_not_in_progress(bench, make_booking):
    _booking(make_booking, BookingStatus.RESERVED)
    assert in_progress_booking_on_computer(computing_id=_computer(bench).pk) is None


def test_a_computer_moved_off_the_bench_has_no_booking(bench, make_booking):
    _booking(make_booking, BookingStatus.IN_PROGRESS)
    computer = _computer(bench)
    EquipmentAssignment.objects.filter(equipment=computer).update(unassigned_at=timezone.now())
    assert in_progress_booking_on_computer(computing_id=computer.pk) is None


def test_bookings_in_progress_names_only_computers_that_have_one(bench, make_booking, django_assert_num_queries):
    computer = _computer(bench)
    booking = _booking(make_booking, BookingStatus.IN_PROGRESS)
    with django_assert_num_queries(2):
        found = bookings_in_progress(computing_ids=[computer.pk, 987654321])
    assert {pk: (item.booking_id, item.ends_at) for pk, item in found.items()} == {
        computer.pk: (booking.pk, booking.ends_at)
    }
    BenchBooking.objects.filter(pk=booking.pk).update(status=BookingStatus.RESERVED)
    assert bookings_in_progress(computing_ids=[computer.pk]) == {}


def test_an_unknown_computer_has_no_booking(db):
    assert in_progress_booking_on_computer(computing_id=987654321) is None


def test_one_query(bench, make_booking, django_assert_num_queries):
    _booking(make_booking, BookingStatus.IN_PROGRESS)
    computer_id = _computer(bench).pk
    with django_assert_num_queries(1):
        in_progress_booking_on_computer(computing_id=computer_id)
