from django.urls import path

from . import views

TRACK = "users/me/onboarding/tracks/<str:track_key>"

urlpatterns = [
    path("users/me/onboarding", views.OnboardingDetailAPIView.as_view(), name="user-onboarding"),
    path(
        f"{TRACK}/actions/complete-step",
        views.OnboardingTrackStepCompleteActionAPIView.as_view(),
        name="user-onboarding-track-action-complete-step",
    ),
    path(
        f"{TRACK}/actions/complete",
        views.OnboardingTrackCompleteActionAPIView.as_view(),
        name="user-onboarding-track-action-complete",
    ),
    path(
        f"{TRACK}/actions/dismiss",
        views.OnboardingTrackDismissActionAPIView.as_view(),
        name="user-onboarding-track-action-dismiss",
    ),
    path(
        f"{TRACK}/actions/reset",
        views.OnboardingTrackResetActionAPIView.as_view(),
        name="user-onboarding-track-action-reset",
    ),
    path(
        f"{TRACK}/actions/acknowledge-rules",
        views.OnboardingTrackRulesAcknowledgeActionAPIView.as_view(),
        name="user-onboarding-track-action-acknowledge-rules",
    ),
]
