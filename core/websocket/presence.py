"""Short-lived presence rosters in Redis: who has a page open, and what they are doing there.

One hash per room, one field per member (``HSET``), so concurrent heartbeats never overwrite each other. A member
counts as present while their last heartbeat is younger than the lease; stale fields are dropped on read and the
whole hash expires shortly after the last heartbeat. Rooms are namespaced by database name so environments (and
parallel test databases) that share one Redis never mix.

Presence is advisory. When Redis is unavailable these functions log and return ``None``; callers then show nobody
else rather than failing the request.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from django.conf import settings
from redis.exceptions import RedisError

from core.websocket.publish_service import _get_sync_redis

logger = logging.getLogger(__name__)

Roster = dict[int, dict[str, Any]]


def _key(room: str) -> str:
    database = settings.DATABASES["default"].get("NAME", "")
    return f"presence:{database}:{room}"


def _decode(raw: dict[str, str], lease_seconds: float, now: float) -> tuple[Roster, list[str]]:
    roster: Roster = {}
    stale: list[str] = []
    for field, value in raw.items():
        try:
            entry = json.loads(value)
            member_id = int(field)
        except TypeError, ValueError:
            stale.append(field)
            continue
        if now - float(entry.get("at", 0)) <= lease_seconds:
            roster[member_id] = entry
        else:
            stale.append(field)
    return roster, stale


def touch(room: str, member_id: int, state: dict[str, Any], *, lease_seconds: float) -> tuple[Roster, Roster] | None:
    """Record ``member_id`` as present with ``state``. Returns the roster (before, after), or None if Redis is down."""
    return _write(room, member_id, state, lease_seconds=lease_seconds)


def leave(room: str, member_id: int, *, lease_seconds: float) -> tuple[Roster, Roster] | None:
    """Remove ``member_id`` at once. Returns the roster (before, after), or None if Redis is down."""
    return _write(room, member_id, None, lease_seconds=lease_seconds)


def roster(room: str, *, lease_seconds: float) -> Roster | None:
    try:
        raw = _get_sync_redis().hgetall(_key(room))
    except RedisError:
        logger.warning("Presence roster unavailable (%s)", room, exc_info=True)
        return None
    return _decode(raw, lease_seconds, time.time())[0]


def _write(
    room: str, member_id: int, state: dict[str, Any] | None, *, lease_seconds: float
) -> tuple[Roster, Roster] | None:
    key = _key(room)
    now = time.time()
    try:
        client = _get_sync_redis()
        pipe = client.pipeline(transaction=True)
        pipe.hgetall(key)
        if state is None:
            pipe.hdel(key, str(member_id))
        else:
            pipe.hset(key, str(member_id), json.dumps({**state, "at": now}))
            pipe.expire(key, int(lease_seconds * 2))
        raw_before = pipe.execute()[0]
        before, stale = _decode(raw_before, lease_seconds, now)
        stale = [field for field in stale if field != str(member_id)]
        if stale:
            client.hdel(key, *stale)
    except RedisError:
        logger.warning("Presence update failed (%s)", room, exc_info=True)
        return None
    after = {other: entry for other, entry in before.items() if other != member_id}
    if state is not None:
        after[member_id] = {**state, "at": now}
    return before, after


__all__ = ["Roster", "leave", "roster", "touch"]
