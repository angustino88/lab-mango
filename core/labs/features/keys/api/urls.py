from django.urls import path

from . import views

urlpatterns = [
    path("key-lockers", views.KeyLockerListCreateAPIView.as_view(), name="key-locker-list"),
    path("key-lockers/<int:locker_id>", views.KeyLockerBoardAPIView.as_view(), name="key-locker-detail"),
    path("lab-keys", views.LabKeyCreateAPIView.as_view(), name="lab-key-create"),
    path("lab-keys/<int:key_id>", views.LabKeyDetailAPIView.as_view(), name="lab-key-detail"),
    path("key-bookings", views.KeyBookingListCreateAPIView.as_view(), name="key-booking-list"),
    path("key-bookings/policy", views.KeyBookingPolicyAPIView.as_view(), name="key-booking-policy"),
    path("key-bookings/<int:booking_id>", views.KeyBookingDetailAPIView.as_view(), name="key-booking-detail"),
    path(
        "key-bookings/<int:booking_id>/actions/cancel",
        views.KeyBookingCancelActionAPIView.as_view(),
        name="key-booking-action-cancel",
    ),
    path("key-loans", views.KeyLoanListCreateAPIView.as_view(), name="key-loan-list"),
    path(
        "key-loans/<int:loan_id>/actions/return",
        views.KeyLoanReturnActionAPIView.as_view(),
        name="key-loan-action-return",
    ),
    path(
        "key-loans/<int:loan_id>/actions/mark-lost",
        views.KeyLoanMarkLostActionAPIView.as_view(),
        name="key-loan-action-mark-lost",
    ),
    path("key-events", views.KeyEventListAPIView.as_view(), name="key-event-list"),
    path("key-devices", views.KeyDeviceListAPIView.as_view(), name="key-device-list"),
    path(
        "key-devices/<int:device_id>/actions/report",
        views.KeyDeviceReportActionAPIView.as_view(),
        name="key-device-action-report",
    ),
    path(
        "key-device-observations",
        views.KeyDeviceObservationListAPIView.as_view(),
        name="key-device-observation-list",
    ),
    path(
        "key-device-observations/<int:observation_id>/actions/resolve",
        views.KeyDeviceObservationResolveActionAPIView.as_view(),
        name="key-device-observation-action-resolve",
    ),
]
