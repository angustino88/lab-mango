"""URL patterns for agent operator lifecycle and device API."""

from django.urls import path

from .app_key import AgentAppKeyAPIView
from .license_checks import AgentLicenseCheckReportAPIView, AgentLicenseChecksAPIView
from .observations import AgentDeviceObservationsAPIView, AgentMonitoringPolicyAPIView
from .telemetry import AgentTelemetryConfigAPIView, AgentTelemetryDiscoveriesAPIView, AgentTelemetrySamplesAPIView
from .views import (
    AgentActivityAPIView,
    AgentBookingCheckInAPIView,
    AgentBookingCompleteAPIView,
    AgentBookingExtendAPIView,
    AgentBookingValidationAPIView,
    AgentComputingProfileAPIView,
    AgentDecommissionActionAPIView,
    AgentDetailAPIView,
    AgentEnrollmentAPIView,
    AgentGrantCreateAPIView,
    AgentGrantRevokeActionAPIView,
    AgentHeartbeatAPIView,
    AgentInfoAPIView,
    AgentListCreateAPIView,
    AgentRevokeActionAPIView,
    AgentSessionLogAPIView,
    AgentStorageQuotaAPIView,
    AgentUserAccessAPIView,
)

urlpatterns = [
    path("agent/monitoring-policy", AgentMonitoringPolicyAPIView.as_view(), name="agent-monitoring-policy"),
    path("agent/telemetry/config", AgentTelemetryConfigAPIView.as_view(), name="agent-telemetry-config"),
    path(
        "agent/telemetry/discoveries", AgentTelemetryDiscoveriesAPIView.as_view(), name="agent-telemetry-discoveries"
    ),
    path("agent/telemetry/samples/bulk", AgentTelemetrySamplesAPIView.as_view(), name="agent-telemetry-samples"),
    path(
        "agent/device-observations/actions/report",
        AgentDeviceObservationsAPIView.as_view(),
        name="agent-device-observations",
    ),
    path("agent/license-checks", AgentLicenseChecksAPIView.as_view(), name="agent-license-checks"),
    path(
        "agent/license-checks/<slug:check_key>/actions/report",
        AgentLicenseCheckReportAPIView.as_view(),
        name="agent-license-check-report",
    ),
    path("api/agents", AgentListCreateAPIView.as_view(), name="agent-list-create"),
    path("api/agents/<int:pk>", AgentDetailAPIView.as_view(), name="agent-detail"),
    path("api/agents/<int:pk>/enrollment-grants", AgentGrantCreateAPIView.as_view(), name="agent-grant-create"),
    path(
        "api/agents/<int:pk>/enrollment-grants/<int:grant_id>/actions/revoke",
        AgentGrantRevokeActionAPIView.as_view(),
        name="agent-grant-revoke",
    ),
    path("api/agents/<int:pk>/actions/revoke", AgentRevokeActionAPIView.as_view(), name="agent-action-revoke"),
    path(
        "api/agents/<int:pk>/actions/decommission",
        AgentDecommissionActionAPIView.as_view(),
        name="agent-action-decommission",
    ),
    path("agent/app-key", AgentAppKeyAPIView.as_view(), name="agent-app-key"),
    path("agent/info", AgentInfoAPIView.as_view(), name="agent-info"),
    path("agent/enrollments", AgentEnrollmentAPIView.as_view(), name="agent-enrollment"),
    path("agent/heartbeat", AgentHeartbeatAPIView.as_view(), name="agent-heartbeat"),
    path(
        "agent/equipment/computing-profile",
        AgentComputingProfileAPIView.as_view(),
        name="agent-equipment-computing-profile",
    ),
    path("agent/equipment/activity", AgentActivityAPIView.as_view(), name="agent-equipment-activity"),
    path("agent/storage-quotas", AgentStorageQuotaAPIView.as_view(), name="agent-storage-quotas"),
    path("agent/session-logs", AgentSessionLogAPIView.as_view(), name="agent-session-logs"),
    path(
        "agent/bookings/actions/validate",
        AgentBookingValidationAPIView.as_view(),
        name="agent-booking-validation",
    ),
    path(
        "agent/bookings/actions/check-in",
        AgentBookingCheckInAPIView.as_view(),
        name="agent-booking-check-in",
    ),
    path(
        "agent/bookings/actions/complete",
        AgentBookingCompleteAPIView.as_view(),
        name="agent-booking-complete",
    ),
    path(
        "agent/users/actions/check-access",
        AgentUserAccessAPIView.as_view(),
        name="agent-user-access",
    ),
    path(
        "agent/bookings/actions/extend",
        AgentBookingExtendAPIView.as_view(),
        name="agent-booking-extend",
    ),
]
