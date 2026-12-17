"""Private requisitions: a requisition is seen only by its creator, the people it is shared with, its chosen
approvers, storekeepers (once it has been sent) and administrators (read only). Everyone else gets 404, so a
requisition's existence is not disclosed; people who may see it but not act get 403."""

import pytest
from django.utils import timezone

from core.labs.models import GoodsReceipt, RequisitionDocument
from core.users.models import User
from tests.factories import grant_labs_role

from .test_requisition_fulfilment import (
    BASE,
    _client,
    _create,
    _deliver,
    _detail,
    _items,
    _order,
    _post,
    _receive,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _media(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    settings.STORAGES = {**settings.STORAGES, "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}


def _person(username, role):
    return grant_labs_role(User.objects.create_user(username=username, display_name=username.title()), role)


def _storekeeper(username):
    """Lab Storekeeper is an extra role: it counts on a Lab Coordinator (or Lab Administrator)."""
    user = User.objects.create_user(username=username, display_name=username.title(), extra_labs_roles=["storekeeper"])
    return grant_labs_role(user, "coord")


@pytest.fixture
def owner():
    return _person("priv-owner", "coord")


@pytest.fixture
def ordered(owner):
    """An ordered requisition with one received unit, so every register has a row for it."""
    owner_client = _client(owner)
    requisition_id = _create(owner_client, items=(("Probe", 3),))
    _order(owner_client, requisition_id)
    item_id = _items(owner_client, requisition_id)[0]["id"]
    assert _receive(owner_client, requisition_id, {item_id: 1}).status_code == 201
    return requisition_id


def test_a_coordinator_it_is_not_shared_with_cannot_find_it_anywhere(owner, ordered):
    stranger = _client(_person("priv-stranger", "coord"))
    mine = _create(stranger)

    assert [row["id"] for row in stranger.get(BASE).json()["data"]] == [mine]
    assert stranger.get(f"{BASE}/summary").json()["data"]["total_count"] == 1
    assert stranger.get("/api/labs/requisition-lines/outstanding").json()["data"] == []
    assert stranger.get("/api/labs/goods-receipts").json()["data"] == []
    for path in ("", "/items", "/documents", "/receipts", "/audit-events", "/collaborators", "/transactions"):
        response = stranger.get(f"{BASE}/{ordered}{path}")
        assert response.status_code == 404, (path, response.content)
    item_id = _items(_client(owner), ordered)[0]["id"]
    assert stranger.get(f"{BASE}/{ordered}/items/{item_id}").status_code == 404


def test_a_storekeeper_sees_sent_requisitions_and_receives_but_does_not_act(owner, ordered):
    keeper_user = _storekeeper("priv-keeper")
    keeper = _client(keeper_user)
    draft = _create(_client(owner))

    assert [row["id"] for row in keeper.get(BASE).json()["data"]] == [ordered]  # drafts stay private
    assert keeper.get(f"{BASE}/{draft}").status_code == 404
    etag, data = _detail(keeper, ordered)
    assert data["access"]["role"]["value"] == "receiver"
    assert data["access"]["can_read"] and data["access"]["can_receive"] and not data["access"]["can_act"]
    assert len(keeper.get("/api/labs/requisition-lines/outstanding").json()["data"]) == 1

    item_id = _items(keeper, ordered)[0]["id"]
    assert _receive(keeper, ordered, {item_id: 1}).status_code == 201
    cancelled = keeper.post(
        f"{BASE}/{ordered}/actions/change-status",
        {"to_status": "cancelled", "reason": "Not mine to cancel"},
        format="json",
        HTTP_IF_MATCH=_detail(keeper, ordered)[0],
    )
    assert cancelled.status_code == 403, cancelled.content
    assert _post(keeper, ordered, "close-remaining", {"reason": "Short"}).status_code == 403


def test_an_administrator_reads_every_requisition_but_acts_only_where_shared(owner, ordered):
    auditor = _client(_person("priv-admin", "admin"))
    assert [row["id"] for row in auditor.get(BASE).json()["data"]] == [ordered]
    _, data = _detail(auditor, ordered)
    assert data["access"]["role"]["value"] == "auditor"
    assert not data["access"]["can_act"] and not data["access"]["can_receive"]
    assert auditor.get(f"{BASE}/{ordered}/audit-events").status_code == 200

    item_id = _items(auditor, ordered)[0]["id"]
    receive = auditor.post(
        f"{BASE}/{ordered}/receipts",
        {"received_at": timezone.now().isoformat(), "lines": [{"item_id": item_id, "quantity_accepted": 1}]},
        format="json",
        HTTP_IF_MATCH=_detail(auditor, ordered)[0],
    )
    assert receive.status_code == 403, receive.content
    assert _post(auditor, ordered, "close-remaining", {"reason": "Short"}).status_code == 403


def test_a_chosen_approver_may_read_the_requisition(settings, owner):
    settings.PROCUREMENT_APPROVAL_REQUIRED = True
    approver_user = _person("priv-approver", "admin")
    other_admin = _person("priv-other", "admin")
    owner_client = _client(owner)
    requisition_id = _create(owner_client)
    requested = _post(owner_client, requisition_id, "request-approval", {"approver_ids": [approver_user.pk]})
    assert requested.status_code == 200, requested.content

    # Administrators read everything anyway; the approver role is what lets the chosen one decide.
    assert _detail(_client(approver_user), requisition_id)[1]["approval"]["can_decide"] is True
    assert _detail(_client(other_admin), requisition_id)[1]["approval"]["can_decide"] is False


def test_one_delivery_cannot_reach_a_requisition_the_caller_cannot_see(owner, ordered):
    stranger = _client(_person("priv-courier", "coord"))
    mine = _create(stranger, items=(("Cable", 2),))
    _order(stranger, mine)
    owner_client = _client(owner)
    receipts_before, documents_before = GoodsReceipt.objects.count(), RequisitionDocument.objects.count()

    def part(client, requisition_id):
        return {
            "requisition_id": requisition_id,
            "if_match": _detail(client, requisition_id)[0],
            "lines": [{"item_id": _items(client, requisition_id)[0]["id"], "quantity_accepted": 1}],
        }

    response = _deliver(stranger, [part(stranger, mine), part(owner_client, ordered)])
    assert response.status_code == 404, response.content
    # All or nothing: not even the stranger's own requisition got the proof of delivery.
    assert GoodsReceipt.objects.count() == receipts_before
    assert RequisitionDocument.objects.count() == documents_before


def _receivable(client, url, **params):
    return {row["id"]: row["can_receive"] for row in client.get(url, params).json()["data"]}


def test_lists_say_who_may_receive_each_row_and_filter_on_it(owner, ordered):
    owner_client = _client(owner)
    viewer_user, editor_user = _person("priv-viewer", "coord"), _person("priv-editor", "coord")
    for user, role in ((viewer_user, "viewer"), (editor_user, "editor")):
        shared = owner_client.put(f"{BASE}/{ordered}/collaborators/{user.pk}", {"role": role}, format="json")
        assert shared.status_code in (200, 201), shared.content
    lines, receipts = "/api/labs/requisition-lines/outstanding", "/api/labs/goods-receipts"
    readers = {
        "owner": (owner_client, True),
        "editor": (_client(editor_user), True),
        "storekeeper": (_client(_storekeeper("priv-store")), True),
        "viewer": (_client(viewer_user), False),
        "auditor": (_client(_person("priv-auditor", "admin")), False),
    }
    for name, (client, expected) in readers.items():
        line_access = _receivable(client, lines)
        receipt_access = _receivable(client, receipts)
        assert len(line_access) == 1 and set(line_access.values()) == {expected}, name
        assert len(receipt_access) == 1 and set(receipt_access.values()) == {expected}, name
        # ``receivable=true`` keeps only what the caller may receive (the default view for administrators).
        assert len(_receivable(client, lines, receivable="true")) == (1 if expected else 0), name
        assert len(_receivable(client, receipts, receivable="true")) == (1 if expected else 0), name
