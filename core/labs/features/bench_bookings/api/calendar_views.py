"""Booking calendar feed (P2.2): manage the caller's secret feed URL, and serve the feed itself."""

from django.http import Http404, HttpResponse
from django.urls import reverse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from core.labs.features.base import BENCH_BOOKING_ACCESS, CommandAPIView, operation
from core.labs.features.bench_bookings.application.calendar_feed import (
    CalendarFeedState,
    disable_calendar_feed,
    get_calendar_feed_state,
    hash_feed_token,
    reset_calendar_feed,
)
from core.labs.features.bench_bookings.integrations.calendar import booking_feed
from core.labs.features.bench_bookings.queries import list_calendar_feed_bookings

from .serializers import BenchBookingCalendarFeedSerializer


class BenchBookingCalendarFeedAPIView(CommandAPIView):
    permission_classes = BENCH_BOOKING_ACCESS
    schema_tags = ("Bench Bookings",)

    def project_state(self, state: CalendarFeedState) -> dict:
        url = None
        if state.token:
            path = reverse("api:bench-booking-calendar-feed-ics", kwargs={"token": state.token})
            url = self.request.build_absolute_uri(path)
        return {"is_enabled": state.is_enabled, "created_at": state.created_at, "url": url}


class BenchBookingCalendarFeedDetailAPIView(BenchBookingCalendarFeedAPIView):
    """Whether the caller's feed is on. The URL is never shown again after a reset."""

    get_contract = operation("BenchBookingCalendarFeed", BenchBookingCalendarFeedSerializer)

    def handle_get(self, request: Request, **kwargs) -> Response:
        if not getattr(request.user, "is_authenticated", False):
            raise Http404
        return self._execute(lambda: get_calendar_feed_state(actor=request.user), project=self.project_state)


class BenchBookingCalendarFeedResetActionAPIView(BenchBookingCalendarFeedAPIView):
    """Turn the feed on with a new secret URL; an earlier URL stops working."""

    post_contract = operation("BenchBookingCalendarFeedReset", BenchBookingCalendarFeedSerializer)

    def handle_post(self, request: Request, **kwargs) -> Response:
        if not getattr(request.user, "is_authenticated", False):
            raise Http404
        response = self._execute(lambda: reset_calendar_feed(actor=request.user), project=self.project_state)
        # The body carries the secret feed URL, the feed's only credential: no browser or proxy may keep it.
        response["Cache-Control"] = "no-store"
        return response


class BenchBookingCalendarFeedDisableActionAPIView(BenchBookingCalendarFeedAPIView):
    post_contract = operation("BenchBookingCalendarFeedDisable", BenchBookingCalendarFeedSerializer)

    def handle_post(self, request: Request, **kwargs) -> Response:
        if not getattr(request.user, "is_authenticated", False):
            raise Http404
        return self._execute(lambda: disable_calendar_feed(actor=request.user), project=self.project_state)


class BenchBookingCalendarFeedIcsView(APIView):
    """The feed for calendar apps. The secret in the URL is the only credential; unknown secrets get 404."""

    permission_classes = [AllowAny]
    authentication_classes: list = []

    @extend_schema(
        tags=["Bench Bookings"],
        operation_id="bench_booking_calendar_feed_ics",
        summary="Personal bench booking calendar (iCalendar)",
        responses={
            200: OpenApiResponse(OpenApiTypes.BINARY, description="text/calendar"),
            404: OpenApiResponse(description="Unknown or reset feed."),
        },
    )
    def get(self, request: Request, token: str) -> HttpResponse:
        if len(token) > 128:
            raise Http404
        bookings = list_calendar_feed_bookings(token_hash=hash_feed_token(token), now=timezone.now())
        if bookings is None:
            raise Http404
        response = HttpResponse(booking_feed(bookings), content_type="text/calendar; charset=utf-8")
        response["Cache-Control"] = "private, max-age=900"
        response["X-Content-Type-Options"] = "nosniff"
        response["Referrer-Policy"] = "no-referrer"
        return response
