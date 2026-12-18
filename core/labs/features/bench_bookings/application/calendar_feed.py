"""The caller's private booking calendar feed (P2.2): create or reset its secret URL, or turn it off.

Race guard: the feed row is one-to-one with the user (unique ``user_id``) and is written under a row lock on
the existing row. Two concurrent resets both succeed and the later one's token is the valid one; a repeated
disable is a no-op.
"""

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from django.db import transaction

from core.labs.models import BookingCalendarFeed


@dataclass(frozen=True, slots=True)
class CalendarFeedState:
    is_enabled: bool
    created_at: datetime | None = None
    token: str | None = None  # only right after a reset


def hash_feed_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def get_calendar_feed_state(*, actor: Any) -> CalendarFeedState:
    feed = BookingCalendarFeed.objects.filter(user_id=actor.pk).first()
    return CalendarFeedState(is_enabled=feed is not None, created_at=feed.created_at if feed else None)


def reset_calendar_feed(*, actor: Any) -> CalendarFeedState:
    """Issue a new secret token; the previous URL stops working at once."""
    token = secrets.token_urlsafe(32)
    with transaction.atomic():
        BookingCalendarFeed.objects.select_for_update().filter(user_id=actor.pk).delete()
        feed = BookingCalendarFeed.objects.create(user_id=actor.pk, token_hash=hash_feed_token(token))
    return CalendarFeedState(is_enabled=True, created_at=feed.created_at, token=token)


def disable_calendar_feed(*, actor: Any) -> CalendarFeedState:
    BookingCalendarFeed.objects.filter(user_id=actor.pk).delete()
    return CalendarFeedState(is_enabled=False)
