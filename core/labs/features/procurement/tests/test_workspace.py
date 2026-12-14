import pytest
from rest_framework.test import APIClient

from core.users.models import User
from tests.factories import grant_labs_role

pytestmark = pytest.mark.django_db
ROOT = "/api/labs/purchases"
SHARED = "/api/labs/shared-purchases"
LINE = {"description": "Trays", "quantity": 2, "unit_price": {"amount": "2.50", "currency": "EUR"}}


def client(name, role):
    api = APIClient()
    api.force_authenticate(grant_labs_role(User.objects.create_user(username=name), role))
    return api


def order(manager):
    result = manager.post(
        ROOT,
        {"supplier": "Test", "purchase_date": "2026-01-12", "total": {"amount": "5.00", "currency": "EUR"}},
        format="json",
    )
    return f"{ROOT}/{result.json()['data']['id']}"


def call(api, url, action="sync", expected=200, **kwargs):
    result = api.post(url + "/actions/workspace", {"workspace_action": action, **kwargs}, format="json")
    assert result.status_code == expected, result.content
    if expected == 200:
        return result.json()["data"]


def test_access_lifecycle():
    manager = client("finance", "admin")
    guest = client("guest", "member")
    url = order(manager)
    call(guest, url, expected=404)
    assert guest.get(SHARED).json()["data"]["count"] == 0
    call(manager, url, "share", username="guest", role="viewer")
    assert guest.get(SHARED).json()["data"]["orders"][0]["role"] == "viewer"
    data = call(guest, url)
    assert data["members"] == [] and "transactions" not in data and "guest" in data["online"]
    for action in ["add", "export"]:
        call(guest, url, action, 403, line=LINE, version=1)
    call(guest, url, "share", 403, username="guest", role="editor")
    assert guest.get(url).status_code == 403
    call(manager, url, "share", username="guest", role="editor")
    saved = call(guest, url, "add", line=LINE, version=1)
    assert saved["lines"][0]["line_value"]["amount"] == "5.00"
    call(guest, url, "add", 412, line=LINE, version=1)
    call(guest, url, "export", version=saved["order"]["version"])
    call(manager, url, "share", username="guest", role="viewer")
    call(guest, url, "delete", 403, item_id=saved["lines"][0]["id"], version=1)
    call(manager, url, "share", username="guest", role="remove")
    call(guest, url, expected=404)
    assert guest.get(SHARED).json()["data"]["count"] == 0


def test_concurrent_edits_and_cross_order():
    manager = client("lead", "admin")
    guest = client("member", "member")
    url = order(manager)
    other = order(manager)
    call(manager, url, "share", username="member", role="editor")
    first = call(manager, url, "add", version=1, line=LINE)["lines"][0]
    second = call(manager, url, "add", version=2, line=LINE)["lines"][1]
    call(manager, other, "delete", 404, item_id=first["id"], version=1)
    for user, row in [(manager, first), (guest, second)]:
        call(user, url, "edit", item_id=row["id"], version=row["version"], line={**LINE, "quantity": 3})
    call(guest, url, "edit", 412, item_id=first["id"], version=first["version"], line=LINE)
    call(guest, url, "delete", 412, item_id=first["id"], version=first["version"])
    data = call(guest, url)
    assert [line["quantity"] for line in data["lines"]] == [3, 3]
    assert data["activity"][0]["actor"] == "member"
    call(guest, url, "delete", item_id=first["id"], version=data["lines"][0]["version"])


def test_incremental_sync_and_closed_order():
    from core.labs.models import Purchase

    manager = client("buyer", "admin")
    guest = client("staff", "member")
    url = order(manager)
    call(manager, url, "share", username="staff", role="editor")
    data = call(guest, url)
    assert call(guest, url, version=data["order"]["version"])["lines"] is None
    Purchase.objects.filter(pk=data["order"]["id"]).update(status="ordered")
    call(guest, url, "add", 409, version=1, line=LINE)
    assert call(guest, url)["order"]["status"]["value"] == "ordered"


@pytest.mark.django_db(transaction=True)
def test_simultaneous_edits_have_one_winner():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections

    manager = client("owner", "admin")
    guest = client("partner", "member")
    url = order(manager)
    call(manager, url, "share", username="partner", role="editor")
    row = call(manager, url, "add", version=1, line=LINE)["lines"][0]
    barrier = Barrier(2)

    def edit(api, quantity):
        try:
            barrier.wait(timeout=5)
            return api.post(
                url + "/actions/workspace",
                {
                    "workspace_action": "edit",
                    "line": {**LINE, "quantity": quantity},
                    "version": row["version"],
                    "item_id": row["id"],
                },
                format="json",
            ).status_code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(edit, [manager, guest], [4, 5])) == [200, 412]


@pytest.mark.django_db(transaction=True)
def test_waiting_writer_rechecks_access_after_revocation(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from django.db import connections, transaction

    from core.labs.features.procurement.application import commands

    manager = client("revoker", "admin")
    guest = client("waiting-editor", "member")
    url = order(manager)
    call(manager, url, "share", username="waiting-editor", role="editor")
    reached_lock = Event()
    lock_purchase = commands._locked_purchase

    def acquire_lock(purchase_id):
        reached_lock.set()
        return lock_purchase(purchase_id)

    def add():
        try:
            call(guest, url, "add", 404, line=LINE, version=1)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            call(manager, url, "share", username="waiting-editor", role="remove")
            monkeypatch.setattr(commands, "_locked_purchase", acquire_lock)
            result = pool.submit(add)
            assert reached_lock.wait(timeout=2)
        result.result(timeout=5)

    assert call(manager, url)["lines"] == []
