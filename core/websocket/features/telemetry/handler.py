"""WS handler: live telemetry of one room, station, bench or equipment item — ws/telemetry/{target_type}/{resource_id}

Messages (docs/proposals/environment-telemetry.md §7.4): `telemetry.latest` (a channel's newest reading),
`telemetry.status_changed` (a target's level changed) and `telemetry.connectivity` (a device's connectivity
changed, on room channels). A room channel also receives everything placed inside the room. Clients call the
latest/scene endpoints on (re)connect; the server sends a heartbeat every 30 s.

Authorization (deny by default, object-scoped): the user must hold `lab_operations.manage`, the permission
every telemetry HTTP endpoint requires, and the resource must exist.
"""

import asyncio
import json
import logging

from asgiref.sync import sync_to_async

from core.websocket import pubsub
from core.websocket.publish_service import TELEMETRY_TARGET_TYPES, telemetry_channel
from core.websocket.router import register_route

logger = logging.getLogger(__name__)

HEARTBEAT_SECONDS = 30


@sync_to_async
def _can_view(user_id: int, target_type: str, resource_id: int) -> bool:
    try:
        from django.contrib.auth import get_user_model

        from core.labs.models import Bench, Equipment, Room, Station
        from core.users.public import LabsPermission, has_permission

        user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
        if user is None or not has_permission(user, LabsPermission.LAB_OPERATIONS_MANAGE):
            return False
        model = {"room": Room, "station": Station, "bench": Bench, "equipment": Equipment}[target_type]
        return model.objects.filter(pk=resource_id).exists()
    except Exception:
        logger.warning("Telemetry WS authorization failed", exc_info=True)
        return False


async def telemetry_handler(scope: dict, receive, send) -> None:
    params = scope.get("url_params", {})
    target_type, resource_id = params.get("target_type"), params.get("resource_id")
    user_id = scope.get("user_id")
    if target_type not in TELEMETRY_TARGET_TYPES or not str(resource_id or "").isdigit() or not user_id:
        await send({"type": "websocket.close", "code": 4003})
        return
    if not await _can_view(user_id, target_type, int(resource_id)):
        logger.warning("User %s denied telemetry WS %s/%s", user_id, target_type, resource_id)
        await send({"type": "websocket.close", "code": 4003})
        return

    await send({"type": "websocket.accept"})
    tasks = [
        asyncio.create_task(_listen_redis(send, telemetry_channel(target_type, int(resource_id)))),
        asyncio.create_task(_heartbeat(send)),
    ]
    try:
        while True:
            message = await receive()
            if message["type"] == "websocket.disconnect":
                break
    except Exception:
        logger.debug("Telemetry WS disconnected (%s/%s)", target_type, resource_id, exc_info=True)
    finally:
        for task in tasks:
            task.cancel()
        for task in tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass


async def _heartbeat(send) -> None:
    while True:
        await asyncio.sleep(HEARTBEAT_SECONDS)
        await send({"type": "websocket.send", "text": json.dumps({"type": "heartbeat"})})


async def _listen_redis(send, channel: str) -> None:
    try:
        async for data in pubsub.subscribe(channel):
            await send({"type": "websocket.send", "text": json.dumps(data)})
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.error("Redis subscription error (%s)", channel, exc_info=True)


register_route("ws/telemetry/{target_type}/{resource_id}", telemetry_handler)
