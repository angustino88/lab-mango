from django.urls import path

from . import calendar_views, series_views, views
from .reference_data import urlpatterns as reference_urlpatterns

urlpatterns = [
    path("bench-bookings", views.BenchBookingCreateAPIView.as_view(), name="bench-booking-create"),
    path(
        "bench-bookings/actions/check",
        views.BenchBookingCheckActionAPIView.as_view(),
        name="bench-booking-action-check",
    ),
    path("bench-bookings/policy", views.BenchBookingPolicyAPIView.as_view(), name="bench-booking-policy"),
    path(
        "bench-bookings/calendar-feed",
        calendar_views.BenchBookingCalendarFeedDetailAPIView.as_view(),
        name="bench-booking-calendar-feed",
    ),
    path(
        "bench-bookings/calendar-feed/actions/reset",
        calendar_views.BenchBookingCalendarFeedResetActionAPIView.as_view(),
        name="bench-booking-calendar-feed-action-reset",
    ),
    path(
        "bench-bookings/calendar-feed/actions/disable",
        calendar_views.BenchBookingCalendarFeedDisableActionAPIView.as_view(),
        name="bench-booking-calendar-feed-action-disable",
    ),
    path(
        "bench-bookings/<int:booking_id>",
        views.BenchBookingDetailAPIView.as_view(),
        name="bench-booking-detail",
    ),
    path(
        "bench-bookings/<int:booking_id>/actions/cancel",
        views.BenchBookingCancelActionAPIView.as_view(),
        name="bench-booking-action-cancel",
    ),
    path(
        "bench-bookings/<int:booking_id>/actions/approve",
        views.BenchBookingApproveActionAPIView.as_view(),
        name="bench-booking-action-approve",
    ),
    path(
        "bench-bookings/<int:booking_id>/actions/reject",
        views.BenchBookingRejectActionAPIView.as_view(),
        name="bench-booking-action-reject",
    ),
    path(
        "bench-bookings/<int:booking_id>/actions/complete",
        views.BenchBookingCompleteActionAPIView.as_view(),
        name="bench-booking-action-complete",
    ),
    path(
        "bench-bookings/code/<str:booking_code>",
        views.BenchBookingCodeDetailAPIView.as_view(),
        name="bench-booking-code-detail",
    ),
    path(
        "bench-bookings/code/<str:booking_code>/actions/cancel",
        views.BenchBookingCancelByCodeActionAPIView.as_view(),
        name="bench-booking-code-action-cancel",
    ),
    path(
        "bench-bookings/<int:booking_id>/actions/follow",
        views.BenchBookingFollowActionAPIView.as_view(),
        name="bench-booking-action-follow",
    ),
    path(
        "bench-booking-series",
        series_views.BenchBookingSeriesCreateAPIView.as_view(),
        name="bench-booking-series-create",
    ),
    path(
        "bench-booking-series/actions/check",
        series_views.BenchBookingSeriesCheckActionAPIView.as_view(),
        name="bench-booking-series-action-check",
    ),
    path(
        "bench-booking-series/<int:series_id>",
        series_views.BenchBookingSeriesDetailAPIView.as_view(),
        name="bench-booking-series-detail",
    ),
    path(
        "bench-booking-series/<int:series_id>/actions/cancel",
        series_views.BenchBookingSeriesCancelActionAPIView.as_view(),
        name="bench-booking-series-action-cancel",
    ),
    path("benches/availability", views.BenchAvailabilityAPIView.as_view(), name="bench-availability"),
    path("benches/downtimes", views.BenchDowntimeListAPIView.as_view(), name="bench-downtimes"),
    path("bench-slot-watches", views.BenchSlotWatchListCreateAPIView.as_view(), name="bench-slot-watch-list"),
    path(
        "bench-slot-watches/<int:watch_id>",
        views.BenchSlotWatchDetailAPIView.as_view(),
        name="bench-slot-watch-detail",
    ),
    path(
        "bench-slot-watches/<int:watch_id>/actions/cancel",
        views.BenchSlotWatchCancelActionAPIView.as_view(),
        name="bench-slot-watch-action-cancel",
    ),
    path("lab-projects", views.LabProjectListAPIView.as_view(), name="lab-project-list"),
    path("lab-projects/options", views.LabProjectOptionsAPIView.as_view(), name="lab-project-options"),
    path("lab-projects/<int:project_id>", views.LabProjectDetailAPIView.as_view(), name="lab-project-detail"),
]
urlpatterns += reference_urlpatterns
