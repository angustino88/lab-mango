"""Public calendar feed route (P2.2), outside ``/api/labs/``: calendar apps fetch it without a session."""

from django.urls import path

from ..api.calendar_views import BenchBookingCalendarFeedIcsView

urlpatterns = [
    path(
        "bench-bookings/<str:token>.ics",
        BenchBookingCalendarFeedIcsView.as_view(),
        name="bench-booking-calendar-feed-ics",
    ),
]
