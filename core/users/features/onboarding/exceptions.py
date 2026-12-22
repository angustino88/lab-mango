"""Stable onboarding business errors. No HTTP concepts."""

from core.common.domain.errors import NotFound, ValidationFailed


class OnboardingTrackNotFound(NotFound):
    """The track does not exist, or the caller's permissions do not open it."""

    code = "onboarding_track_not_found"
    default_message = "This guide track does not exist or is not available to you."


class OnboardingStepInvalid(ValidationFailed):
    """The step key is malformed, or the track already holds the most steps it keeps."""

    code = "onboarding_step_invalid"
    default_message = "The step could not be recorded."
