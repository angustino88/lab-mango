"""A person's private calendar feed of their bench bookings (P2.2).

Only a SHA-256 hash of the secret token is stored; the token itself is shown once, when the feed is created or
reset. Anyone holding the URL can read the feed, so it carries no booking code and no free text.
"""

from django.conf import settings
from django.db import models


class BookingCalendarFeed(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, related_name="booking_calendar_feed", on_delete=models.CASCADE
    )
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"Calendar feed of user {self.user_id}"

    class Meta:
        app_label = "labs"
