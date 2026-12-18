from datetime import timedelta
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.models.keys import KeyLocker, KeySlot, LabKey
from core.users.permissions import ROLE_PERMISSIONS, LabsPermission
from core.users.roles import LabsRole
from tests.factories import UserFactory, grant_labs_role

LOCKERS = "/api/labs/key-lockers"
KEYS = "/api/labs/lab-keys"
BOOKINGS = "/api/labs/key-bookings"
LOANS = "/api/labs/key-loans"
EVENTS = "/api/labs/key-events"


@pytest.fixture
def plain_member(db):
    """A Lab Member as shipped: key management is closed to them (key_booking.manage_own starts at Lab Coordinator)."""
    return grant_labs_role(UserFactory.create(username="key-plain-member", display_name="Pia Plain"), "member")


@pytest.fixture
def key_user_permission(monkeypatch):
    """Lets the Member role use keys in this test.

    Shipped, only Lab Coordinators and Administrators hold ``key_booking.manage_own``, and they are operators.
    The ownership, masking and 404 rules for people who are not operators are still code, so the tests that
    exercise them need a non-operator who holds the permission.
    """
    monkeypatch.setitem(
        ROLE_PERMISSIONS, LabsRole.MEMBER, ROLE_PERMISSIONS[LabsRole.MEMBER] | {LabsPermission.KEY_BOOKING_MANAGE_OWN}
    )


@pytest.fixture
def member(db, key_user_permission):
    return grant_labs_role(UserFactory.create(username="key-member", display_name="Mia Member"), "member")


@pytest.fixture
def other_member(db, key_user_permission):
    return grant_labs_role(UserFactory.create(username="key-other", display_name="Otto Other"), "member")


@pytest.fixture
def operator(db):
    return grant_labs_role(UserFactory.create(username="key-operator", display_name="Olga Operator"), "coord")


@pytest.fixture
def outsider(db):
    return UserFactory(username="key-outsider")


@pytest.fixture
def client_for():
    def make(user):
        client = APIClient()
        client.force_authenticate(user=user)
        return client

    return make


@pytest.fixture
def locker(db):
    locker = KeyLocker.objects.create(name="Main cabinet", location="Door A")
    KeySlot.objects.bulk_create(KeySlot(locker=locker, number=n) for n in range(1, 5))
    return locker


@pytest.fixture
def key(locker):
    return LabKey.objects.create(slot=locker.slots.get(number=1), code="K-1", name="Rack 1", category="Rack")


@pytest.fixture
def second_key(locker):
    return LabKey.objects.create(slot=locker.slots.get(number=2), code="K-2", name="Rack 2", category="Rack")


@pytest.fixture
def at():
    """Whole-minute times relative to now, so booking windows are stable inside a test."""
    base = timezone.now().replace(second=0, microsecond=0) + timedelta(minutes=1)

    def make(**delta):
        return base + timedelta(**delta)

    return make


def post(client, url, body=None, *, idem=None):
    headers = {"Idempotency-Key": idem} if idem else {}
    return client.post(url, body or {}, format="json", headers=headers)


def book(client, key, starts_at, ends_at, **kw):
    return post(client, BOOKINGS, {"key_id": key.pk, "starts_at": starts_at, "ends_at": ends_at}, **kw)


def new_key():
    return str(uuid4())
