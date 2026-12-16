"""Live requisition editing: committed changes and who-edits-which-cell are pushed to ws/requisitions/{id}."""

import asyncio
import json

import pytest
from asgiref.sync import async_to_sync

from core.labs.features.procurement.tests.test_requisition_collaboration import (
    ROOT,
    add_line,
    api,
    create,
    invite,
    person,
)
from core.websocket.features.requisitions.handler import _can_watch, _listen_redis

pytestmark = pytest.mark.django_db


@pytest.fixture
def published(monkeypatch):
    sent = []
    monkeypatch.setattr(
        "core.labs.features.procurement.application.live.publish_requisition_event",
        lambda requisition_id, data: sent.append((requisition_id, data)),
    )
    return sent


def presence(client, rid, **body):
    response = client.post(f"{ROOT}/{rid}/actions/report-presence", body, format="json")
    assert response.status_code == 200, response.content
    return response.json()["data"]


def test_committed_line_changes_are_announced_with_the_actor_and_line(published, django_capture_on_commit_callbacks):
    owner, editor = person("live-owner"), person("live-editor")
    rid = create(api(owner))
    invite(api(owner), rid, editor, "editor")
    line = add_line(api(owner), rid)
    published.clear()

    with django_capture_on_commit_callbacks(execute=True):
        response = api(editor).patch(
            f"{ROOT}/{rid}/items/{line.json()['data']['id']}",
            {"quantity": 7},
            format="json",
            HTTP_IF_MATCH=line["ETag"],
        )
    assert response.status_code == 200, response.content

    changes = [data for _, data in published if data["type"] == "requisition.changed"]
    assert len(changes) == 1
    change = changes[0]
    assert change["item_id"] == line.json()["data"]["id"]
    assert change["actor"] == {"id": editor.pk, "username": "live-editor", "display_name": "live-editor"}
    assert change["version"] == api(owner).get(f"{ROOT}/{rid}").json()["data"]["version"]
    assert "quantity" not in json.dumps(change)  # ids only; values are read over HTTP


def test_rejected_writes_announce_nothing(published, django_capture_on_commit_callbacks):
    owner, other = person("quiet-owner"), person("quiet-other")
    rid = create(api(owner))
    published.clear()
    with django_capture_on_commit_callbacks(execute=True):
        add_line(api(other), rid, expected=404)  # not shared with them
    assert published == []


def test_presence_shares_which_cell_each_person_edits_and_pushes_only_changes(published):
    owner, editor = person("cell-owner"), person("cell-editor")
    rid = create(api(owner))
    invite(api(owner), rid, editor, "editor")
    item_id = add_line(api(owner), rid).json()["data"]["id"]
    published.clear()

    presence(api(owner), rid)
    data = presence(api(editor), rid, editing_item_id=item_id, editing_field="quantity", is_typing=True)
    assert data["editing"] == [
        {
            "user": {"id": editor.pk, "username": "cell-editor", "display_name": "cell-editor"},
            "item_id": item_id,
            "field": {"value": "quantity", "label": "Quantity"},
            "is_typing": True,
        }
    ]
    assert len(published) == 2

    presence(api(editor), rid, editing_item_id=item_id, editing_field="quantity", is_typing=True)  # heartbeat only
    assert len(published) == 2

    presence(api(editor), rid, editing_item_id=item_id, editing_field="quantity", is_typing=False)  # stopped typing
    assert len(published) == 3 and published[-1][1]["editing"][0]["is_typing"] is False

    presence(api(editor), rid, editing_item_id=None, editing_field=None)
    assert published[-1][1]["editing"] == []

    data = presence(api(editor), rid, leaving=True)
    assert [row["display_name"] for row in data["online"]] == ["cell-owner"]
    assert [row["display_name"] for row in published[-1][1]["online"]] == ["cell-owner"]


def test_presence_rejects_unknown_fields():
    owner = person("field-owner")
    rid = create(api(owner))
    response = api(owner).post(
        f"{ROOT}/{rid}/actions/report-presence", {"editing_item_id": 1, "editing_field": "secret"}, format="json"
    )
    assert response.status_code == 422, response.content


def test_only_people_who_may_read_the_requisition_may_watch_it():
    owner, outsider = person("watch-owner"), person("watch-outsider", role=None)
    coordinator, viewer = person("watch-coordinator"), person("watch-viewer")
    rid = create(api(owner))
    invite(api(owner), rid, viewer, "viewer")
    assert async_to_sync(_can_watch)(owner.pk, rid) is True
    assert async_to_sync(_can_watch)(viewer.pk, rid) is True
    assert async_to_sync(_can_watch)(outsider.pk, rid) is False
    assert async_to_sync(_can_watch)(coordinator.pk, rid) is False  # a coordinator it is not shared with
    assert async_to_sync(_can_watch)(owner.pk, 999_999) is False


def test_socket_forwards_only_requisition_messages(monkeypatch):
    async def subscribe(channel):
        assert channel == "ws:requisitions:5"
        for data in ({"type": "requisition.changed", "item_id": 1}, {"type": "other"}):
            yield data

    monkeypatch.setattr("core.websocket.features.requisitions.handler.pubsub.subscribe", subscribe)
    sent = []

    async def send(event):
        sent.append(json.loads(event["text"]))

    asyncio.run(_listen_redis(send, "ws:requisitions:5"))
    assert sent == [{"type": "requisition.changed", "item_id": 1}]


def test_presence_without_redis_reports_only_the_caller(monkeypatch, published):
    from redis.exceptions import ConnectionError as RedisConnectionError

    owner = person("offline-owner")
    rid = create(api(owner))

    def unavailable():
        raise RedisConnectionError("down")

    monkeypatch.setattr("core.websocket.presence._get_sync_redis", unavailable)
    data = presence(api(owner), rid)
    assert [row["display_name"] for row in data["online"]] == ["offline-owner"]
    assert published == []


def test_concurrent_heartbeats_never_drop_each_other():
    """One Redis field per person: writers do not read-modify-write a shared roster."""
    from core.websocket import presence as store

    for member in range(1, 21):
        store.touch("requisition:race", member, {"item_id": None, "field": None, "typing": False}, lease_seconds=30)
    assert sorted(store.roster("requisition:race", lease_seconds=30)) == list(range(1, 21))
    store.leave("requisition:race", 7, lease_seconds=30)
    assert 7 not in store.roster("requisition:race", lease_seconds=30)


def test_socket_closes_when_access_is_lost_or_the_token_expires(monkeypatch):
    from core.websocket.features.requisitions import handler

    async def no_wait(seconds):
        return None

    monkeypatch.setattr(handler.asyncio, "sleep", no_wait)
    access = iter([True, False])

    async def can_watch(user_id, requisition_id):
        return next(access)

    monkeypatch.setattr(handler, "_can_watch", can_watch)
    sent = []

    async def send(event):
        sent.append(event)

    asyncio.run(handler._guard(send, 1, 5, None))
    assert [event["type"] for event in sent] == ["websocket.send", "websocket.close"]
    assert sent[-1]["code"] == handler.CLOSE_FORBIDDEN

    sent.clear()
    asyncio.run(handler._guard(send, 1, 5, 1_000.0, clock=lambda: 1_000.0))
    assert sent == [{"type": "websocket.close", "code": handler.CLOSE_TOKEN_EXPIRED}]


def test_token_expiry_is_read_for_the_socket():
    from rest_framework_simplejwt.tokens import AccessToken

    from core.websocket.middleware import _token_expiry

    user = person("expiry-user")
    token = AccessToken.for_user(user)
    assert _token_expiry(str(token)) == float(token["exp"])
    assert _token_expiry("not-a-token") is None
