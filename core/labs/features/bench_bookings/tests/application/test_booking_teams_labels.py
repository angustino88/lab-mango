"""Lab and project names added to the booking Teams flow body at send time."""

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from core.labs.features.bench_bookings.application.notification_delivery import booking_labels
from core.labs.features.bench_bookings.contracts import BookingNotificationSnapshot
from core.labs.features.bench_bookings.integrations.teams_flow import BookingLabels
from core.labs.models import BookingNotification, Room, Station

pytestmark = pytest.mark.django_db


def _row(booking):
    snapshot = BookingNotificationSnapshot(
        booking_code=booking.booking_code,
        bench_id=booking.bench_id,
        starts_at=booking.starts_at.isoformat(),
        ends_at=booking.ends_at.isoformat(),
        status=booking.status,
        approval_status=booking.approval_status,
    )
    return BookingNotification(booking=booking, snapshot=snapshot.as_payload()), snapshot


def test_placed_bench_with_project_gives_room_and_project_names(make_booking, bench, project, now):
    room = Room.objects.create(sku="TF-R-1", name="Clean Room 3")
    station = Station.objects.create(sku="TF-S-1", name="Station A", room=room)
    bench.setup_location = station
    bench.save(update_fields=["setup_location"])
    booking = make_booking(starts_at=now + timedelta(hours=1), ends_at=now + timedelta(hours=2))
    booking.project = project
    booking.save(update_fields=["project"])
    row, snapshot = _row(booking)

    with CaptureQueriesContext(connection) as queries:
        labels = booking_labels(row=row, snapshot=snapshot)

    assert labels == BookingLabels(lab="Clean Room 3", project="Test Project")
    assert len(queries) <= 2


def test_unplaced_bench_without_project_gives_nulls(make_booking, now):
    booking = make_booking(starts_at=now + timedelta(hours=1), ends_at=now + timedelta(hours=2))
    row, snapshot = _row(booking)

    assert booking_labels(row=row, snapshot=snapshot) == BookingLabels(lab=None, project=None)
