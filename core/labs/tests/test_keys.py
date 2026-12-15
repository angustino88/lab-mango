from datetime import timedelta
from uuid import uuid4

import pytest
from django.utils.timezone import now
from rest_framework.test import APIClient

from core.labs.models.keys import KeyBooking, KeyLoan, KeySlot
from core.users.public import LabsPermission


@pytest.mark.django_db
def test_key_flow(django_user_model, monkeypatch):
    client = APIClient()
    admin = django_user_model.objects.create(username="operator", is_superuser=True)
    member = django_user_model.objects.create(username="member")
    monkeypatch.setattr(
        "core.labs.features.keys.application.effective_permissions",
        lambda user: {LabsPermission.LAB_OPERATIONS_MANAGE} if user == admin else {LabsPermission.DASHBOARD_READ},
    )
    client.force_authenticate(admin)
    url = "/api/labs/keys"

    def post(action, status=204, **kw):
        result = client.post(url, {"action": action, "request_id": str(uuid4()), **kw}, format="json")
        assert result.status_code == status, result.content

    post("locker", name="Main", location="Lab", count=20)
    assert KeySlot.objects.count() == 20
    slot = KeySlot.objects.first().pk
    post("assign", slot=slot, code="A", category="Rack", name="R1")
    client.force_authenticate(member)
    post("toggle", 403, slot=slot, enabled=False)
    start = now()
    end = start + timedelta(hours=1)
    command = dict(slot=slot, start=start, end=end, request_id=str(uuid4()))
    post("book", **command)
    post("book", **command)
    post("book", 409, slot=slot, start=start, end=end)
    booking = KeyBooking.objects.get()
    post("book", slot=slot, start=end, end=end + timedelta(hours=1))
    post("cancel", slot=slot, booking=KeyBooking.objects.last().pk)
    post("checkout", 403, slot=slot, booking=booking.pk)
    client.force_authenticate(admin)
    post("checkout", slot=slot, booking=booking.pk)
    post("checkout", 422, slot=slot, booking=booking.pk)
    loan = KeyLoan.objects.get()
    assert loan.holder == "member"
    result = client.get(url)
    assert result.data["lockers"][0]["slots"][0]["key"]["loan"]["holder"] == "member"
    post("return", slot=slot, loan=loan.pk)
    loan.refresh_from_db()
    assert loan.returned
    post("assign", 409, slot=slot, code="OTHER", category="Cabinet", name="C2")
    walk = KeySlot.objects.last().pk
    post("assign", slot=walk, code="B", category="Cabinet", name="C2")
    post("checkout", slot=walk, holder="Walk-in", due=end)
    client.force_authenticate(member)
    result = client.get(url).data
    assert result["history"] == []
    assert result["lockers"][0]["slots"][-1]["key"]["loan"]["holder"] == ""
    post("book", 422, slot=walk, start=start, end=end)
    client.force_authenticate(admin)
    post("return", 422, slot=walk, loan=loan.pk)
    post("return", slot=walk, loan=KeyLoan.objects.get(returned=None).pk)
    post("toggle", slot=walk, enabled=False)
    post("book", 422, slot=walk, start=start, end=end)


@pytest.mark.django_db(transaction=True)
def test_simultaneous_reservations(django_user_model):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections

    from core.labs.models.keys import KeyEvent, KeyLocker, LabKey

    locker = KeyLocker.objects.create(name="Test locker", location="Lab")
    slot = KeySlot.objects.create(locker=locker, number=1)
    LabKey.objects.create(slot=slot, code="K1", category="Rack", name="Rack 1")
    people = [django_user_model.objects.create(username=name, is_superuser=True) for name in ("alice", "bob")]
    start = now() + timedelta(hours=1)
    ready = Barrier(2)

    def reserve(person):
        try:
            client = APIClient()
            client.force_authenticate(person)
            ready.wait(timeout=10)
            response = client.post(
                "/api/labs/keys",
                dict(
                    action="book", request_id=str(uuid4()), slot=slot.pk, start=start, end=start + timedelta(hours=1)
                ),
                format="json",
            )
            return response.status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(reserve, people)) == [204, 409]
    assert KeyBooking.objects.count() == 1
    assert KeyEvent.objects.filter(action="book").count() == 1
