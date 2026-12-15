"""WS handler: live changes and presence of one requisition — ws/requisitions/{requisition_id}

Messages: `requisition.changed` (a change was committed: header, line, status, collaborators; clients refetch)
and `requisition.presence` (who has the requisition open and which cell each person is editing). Writes stay on
HTTP; this socket only listens. The server sends a heartbeat every 30 s.

Authorization (deny by default, object-scoped; the requisition must exist): active users who may read this
requisition over HTTP (`requisition_access(...).can_read`: owner, people it is shared with, storekeepers once
it left draft, its approvers, auditors). Access is checked again with every heartbeat, so a deactivated user,
a removed permission, an unshared requisition or a deleted one closes the socket (4003) within 30 s. The socket also closes when the access token expires (4001); the client refreshes and reconnects.
"""

import asyncio
import json
import logging
import time

from asgiref.sync import sync_to_async

from core.websocket import pubsub
from core.websocket.publish_service import requisition_channel
from core.websocket.router import register_route

logger = logging.getLogger(__name__)

HEARTBEAT_SECONDS = 30
CLOSE_FORBIDDEN = 4003
CLOSE_TOKEN_EXPIRED = 4001
MESSAGE_TYPES = frozenset({"requisition.changed", "requisition.presence"})


@sync_to_async
def _can_watch(user_id: int, requisition_id: int) -> bool:
    try:
        from django.contrib.auth import get_user_model

        from core.labs.features.procurement.public import requisition_access
        from core.labs.models import Requisition

        user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
        requisition = Requisition.objects.select_related("creator").filter(pk=requisition_id).first()
        if user is None or requisition is None:
            return False
        return requisition_access(requisition, user).can_read
    except Exception:
        logger.warning("Requisition WS authorization failed", exc_info=True)
        return False


async def requisition_live_handler(scope: dict, receive, send) -> None:
    requisition_id = scope.get("url_params", {}).get("requisition_id")
    user_id = scope.get("user_id")
    if not str(requisition_id or "").isdigit() or not user_id:
        await send({"type": "websocket.close", "code": CLOSE_FORBIDDEN})
        return
    if not await _can_watch(user_id, int(requisition_id)):
        logger.warning("User %s denied requisition WS %s", user_id, requisition_id)
        await send({"type": "websocket.close", "code": CLOSE_FORBIDDEN})
        return

    await send({"type": "websocket.accept"})
    listener = asyncio.create_task(_listen_redis(send, requisition_channel(int(requisition_id))))
    guard = asyncio.create_task(_guard(send, user_id, int(requisition_id), scope.get("token_expires_at")))
    client = asyncio.create_task(_until_disconnect(receive))
    try:
        # Ends when the client leaves or the guard closes the socket.
        await asyncio.wait({guard, client}, return_when=asyncio.FIRST_COMPLETED)
    except Exception:
        logger.debug("Requisition WS disconnected (%s)", requisition_id, exc_info=True)
    finally:
        for task in (listener, guard, client):
            task.cancel()
        for task in (listener, guard, client):
            try:
                await task
            except asyncio.CancelledError, Exception:
                pass


async def _until_disconnect(receive) -> None:
    while True:
        message = await receive()
        if message["type"] == "websocket.disconnect":
            return


async def _guard(send, user_id: int, requisition_id: int, token_expires_at: float | None, *, clock=time.time) -> None:
    """Heartbeat, and close the socket when access is lost or the token expires."""
    while True:
        wait = HEARTBEAT_SECONDS
        if token_expires_at is not None:
            wait = max(0.0, min(wait, token_expires_at - clock()))
        await asyncio.sleep(wait)
        if token_expires_at is not None and clock() >= token_expires_at:
            await send({"type": "websocket.close", "code": CLOSE_TOKEN_EXPIRED})
            return
        if not await _can_watch(user_id, requisition_id):
            logger.info("Requisition WS access lost (user %s, requisition %s)", user_id, requisition_id)
            await send({"type": "websocket.close", "code": CLOSE_FORBIDDEN})
            return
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
