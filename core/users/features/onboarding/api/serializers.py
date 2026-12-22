from rest_framework import serializers

from core.common.api.summary_serializers import choice_field
from core.users.models import UserOnboardingTrack


class OnboardingTrackSerializer(serializers.Serializer):
    track_key = choice_field(UserOnboardingTrack.TrackKey.choices)
    status = choice_field(UserOnboardingTrack.Status.choices)
    completed_steps = serializers.ListField(
        child=serializers.CharField(),
        read_only=True,
        help_text="Keys of the guide's modules this person finished, in the order they finished them.",
    )
    rules_acknowledged_at = serializers.DateTimeField(read_only=True, allow_null=True)
    completed_at = serializers.DateTimeField(read_only=True, allow_null=True)
    updated_at = serializers.DateTimeField(
        read_only=True, allow_null=True, help_text="Null while the person has never started this track."
    )


class OnboardingSerializer(serializers.Serializer):
    is_new_user = serializers.BooleanField(
        read_only=True,
        help_text="The account is new enough for the app to open the welcome on its own.",
    )
    tracks = OnboardingTrackSerializer(
        many=True,
        read_only=True,
        help_text="Every guide track this person's permissions open, in guide order.",
    )


class OnboardingStepCompleteSerializer(serializers.Serializer):
    step_key = serializers.CharField(
        max_length=64,
        help_text="Stable key of the finished module: lowercase letters, digits and hyphens.",
    )


class OnboardingActionSerializer(serializers.Serializer):
    """Actions on a track take no fields; an unknown field is refused (req BDY-6)."""
