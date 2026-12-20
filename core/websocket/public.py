"""What other apps may use from ``core.websocket``: queue a Microsoft Teams message.

``queue_teams_message`` writes outbox rows in the caller's transaction (a rolled-back change sends nothing);
``features/teams_delivery`` posts them to the shared Power Automate flow (``NOTIFICATIONS_TEAMS_WORKFLOW_URL``).
The backend builds the finished Adaptive Card, so the flow only posts ``card``. Contract:
``core/websocket/features/teams_delivery/docs/power-automate.md``.
"""

import logging
import uuid
from collections.abc import Iterable, Sequence
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.utils import timezone

from core.common.notifications import compute_dedupe_key
from core.infrastructure.teams.cards import adaptive_card
from core.websocket.contracts import TeamsAudience, TeamsChannel
from core.websocket.models import TeamsMessage

logger = logging.getLogger(__name__)

MAX_RECIPIENTS = 200
DEFAULT_LIFETIME = timedelta(days=1)


def teams_enabled() -> bool:
    return bool(getattr(settings, "NOTIFICATIONS_TEAMS_WORKFLOW_URL", ""))


def app_link(path: str | None) -> str | None:
    """Absolute web link for an in-app path (``/licenses``), or ``None`` without ``NOTIFICATIONS_APP_URL``."""
    base = getattr(settings, "NOTIFICATIONS_APP_URL", "") or ""
    if not path or not base or not path.startswith("/"):
        return None
    return f"{base}{path}"


def queue_teams_message(
    *,
    event_type: str,
    title: str,
    summary: str = "",
    tone: str = "info",
    facts: Iterable[tuple[str, Any]] = (),
    note: str = "",
    action: tuple[str, str] | None = None,
    data: dict[str, Any] | None = None,
    recipient_ids: Iterable[int | None] = (),
    channel: TeamsChannel | None = None,
    event_key: str | None = None,
    lifetime: timedelta = DEFAULT_LIFETIME,
) -> int:
    """Queue one Teams message per recipient (private chat) and/or one for ``channel``; return new rows.

    ``event_type`` is a dotted name such as ``license.expiring``. ``action`` is ``(button label, in-app path)``.
    ``data`` is the structured, JSON-safe facts behind the card. ``event_key`` makes the event idempotent: the
    same type and key never queue twice for the same destination (omit it for one-off events). Does nothing when
    the Teams flow is not configured. At most ``MAX_RECIPIENTS`` private chats per call (lowest user ids; a
    warning is logged when more were given). Call it inside the transaction that records the event.
    """
    if not teams_enabled():
        return 0
    event_id = (
        uuid.uuid5(uuid.NAMESPACE_URL, f"labmango:teams:{event_type}:{event_key}") if event_key else uuid.uuid4()
    )
    link = app_link(action[1]) if action else None
    body = {
        "title": title,
        "summary": summary,
        "tone": tone,
        "link": link,
        "data": data or {},
        "card": adaptive_card(
            title=title,
            summary=summary,
            tone=tone,
            facts=facts,
            note=note,
            actions=[(action[0], link)] if action else (),
        ),
    }
    now = timezone.now()
    common = {
        "event_id": event_id,
        "event_type": event_type,
        "body": body,
        "created_at": now,
        "available_at": now,
        "expires_at": now + lifetime,
    }
    user_ids = sorted({pk for pk in recipient_ids if pk is not None})
    if len(user_ids) > MAX_RECIPIENTS:
        logger.warning(
            "teams_recipients_truncated event_type=%s recipients=%d kept=%d", event_type, len(user_ids), MAX_RECIPIENTS
        )
    rows = [
        TeamsMessage(
            dedupe_key=compute_dedupe_key(event_id, TeamsAudience.USER.value, user_id),
            audience=TeamsAudience.USER.value,
            recipient_id=user_id,
            **common,
        )
        for user_id in user_ids[:MAX_RECIPIENTS]
    ]
    if channel is not None:
        rows.append(
            TeamsMessage(
                dedupe_key=compute_dedupe_key(event_id, TeamsAudience.CHANNEL.value, channel.value),
                audience=TeamsAudience.CHANNEL.value,
                channel=channel.value,
                **common,
            )
        )
    if not rows:
        return 0
    keys = [row.dedupe_key for row in rows]
    existing = set(TeamsMessage.objects.filter(dedupe_key__in=keys).values_list("dedupe_key", flat=True))
    TeamsMessage.objects.bulk_create(rows, ignore_conflicts=True)
    return len(set(keys) - existing)


__all__: Sequence[str] = ("app_link", "queue_teams_message", "teams_enabled")
