"""WS handler: live changes and presence of one requisition — ws/requisitions/{requisition_id}

Messages: `requisition.changed` (a change was committed: header, line, status, collaborators; clients refetch)
and `requisition.presence` (who has the requisition open and which cell each person is editing). Writes stay on
HTTP; this socket only listens. The server sends a heartbeat every 30 s.

Authorization (deny by default, object-scoped; the requisition must exist): active users holding
`finance.manage`, the same people who may read the requisition over HTTP.
"""

import asyncio
import json
import logging

from asgiref.sync import sync_to_async

from core.websocket import pubsub
from core.websocket.publish_service import requisition_channel
from core.websocket.router import register_route

logger = logging.getLogger(__name__)

HEARTBEAT_SECONDS = 30
MESSAGE_TYPES = frozenset({"requisition.changed", "requisition.presence"})


@sync_to_async
def _can_watch(user_id: int, requisition_id: int) -> bool:
    try:
        from django.contrib.auth import get_user_model

        from core.labs.models import Requisition
        from core.users.public import LabsPermission, has_permission

        user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
        if user is None or not has_permission(user, LabsPermission.FINANCE_MANAGE):
            return False
        return Requisition.objects.filter(pk=requisition_id).exists()
    except Exception:
        logger.warning("Requisition WS authorization failed", exc_info=True)
        return False


async def requisition_live_handler(scope: dict, receive, send) -> None:
    requisition_id = scope.get("url_params", {}).get("requisition_id")
    user_id = scope.get("user_id")
    if not str(requisition_id or "").isdigit() or not user_id:
        await send({"type": "websocket.close", "code": 4003})
        return
    if not await _can_watch(user_id, int(requisition_id)):
        logger.warning("User %s denied requisition WS %s", user_id, requisition_id)
        await send({"type": "websocket.close", "code": 4003})
        return

    await send({"type": "websocket.accept"})
    tasks = [
        asyncio.create_task(_listen_redis(send, requisition_channel(int(requisition_id)))),
        asyncio.create_task(_heartbeat(send)),
    ]
    try:
        while True:
            message = await receive()
            if message["type"] == "websocket.disconnect":
                break
    except Exception:
        logger.debug("Requisition WS disconnected (%s)", requisition_id, exc_info=True)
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
            if data.get("type") not in MESSAGE_TYPES:
                continue
            await send({"type": "websocket.send", "text": json.dumps(data)})
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.error("Redis subscription error (%s)", channel, exc_info=True)


register_route("ws/requisitions/{requisition_id}", requisition_live_handler)
