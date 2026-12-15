"""Real-database races: two requests released together by a barrier, each on its own connection."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from django.db import connections
from django.utils import timezone

from core.labs.features.keys.application import (
    CheckOutKeyInput,
    CreateKeyBookingInput,
    check_out_key,
    create_key_booking,
)
from core.labs.features.keys.exceptions import (
    KeyBookingOverlap,
    KeyBookingRejected,
    KeyCheckoutRejected,
)
from core.labs.models.keys import KeyBooking, KeyEvent, KeyLoan, KeyLocker, KeySlot, LabKey
from tests.factories import UserFactory, grant_labs_role


def _user(username, role):
    return grant_labs_role(UserFactory.create(username=username), role)


def _race(*calls):
    barrier = Barrier(len(calls))

    def run(call):
        try:
            barrier.wait(timeout=10)
            call()
            return "ok"
        except Exception as exc:  # noqa: BLE001 - the outcome is the assertion
            return type(exc).__name__
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        return sorted(pool.map(run, calls))


def _keys(count):
    locker = KeyLocker.objects.create(name="Race locker")
    return [
        LabKey.objects.create(slot=KeySlot.objects.create(locker=locker, number=n), code=f"R{n}", name="r")
        for n in range(1, count + 1)
    ]


@pytest.mark.django_db(transaction=True)
def test_simultaneous_reservations_of_one_key():
    (key,) = _keys(1)
    people = [_user(n, "member") for n in ("alice", "bob")]
    start = timezone.now() + timedelta(hours=1)
    data = CreateKeyBookingInput(key.pk, start, start + timedelta(hours=1))
    outcome = _race(*(lambda p=p: create_key_booking(actor=p, data=data) for p in people))
    assert outcome == sorted(["ok", KeyBookingOverlap.__name__])
    assert KeyBooking.objects.count() == 1
    assert KeyEvent.objects.filter(action="booked").count() == 1


@pytest.mark.django_db(transaction=True)
def test_active_cap_holds_across_keys(settings):
    settings.KEY_BOOKING_MAX_ACTIVE = 1
    keys = _keys(2)
    person = _user("carol", "member")
    start = timezone.now() + timedelta(hours=1)
    outcome = _race(
        *(
            lambda k=k: create_key_booking(
                actor=person, data=CreateKeyBookingInput(k.pk, start, start + timedelta(hours=1))
            )
            for k in keys
        )
    )
    assert outcome == sorted(["ok", KeyBookingRejected.__name__])
    assert KeyBooking.objects.filter(owner=person).count() == 1


@pytest.mark.django_db(transaction=True)
def test_walk_in_and_reservation_race():
    (key,) = _keys(1)
    operator = _user("dave", "coord")
    member = _user("erin", "member")
    now = timezone.now()
    outcome = _race(
        lambda: check_out_key(
            actor=operator,
            data=CheckOutKeyInput(key.pk, due_at=now + timedelta(hours=2), holder_name="Walk-in"),
        ),
        lambda: create_key_booking(
            actor=member,
            data=CreateKeyBookingInput(key.pk, now + timedelta(minutes=30), now + timedelta(hours=1)),
        ),
    )
    # Whichever commits first wins; the other sees it under the key row lock.
    assert outcome in (
        sorted(["ok", KeyBookingRejected.__name__]),
        sorted(["ok", KeyCheckoutRejected.__name__]),
    )
    assert KeyLoan.objects.count() + KeyBooking.objects.count() == 1
