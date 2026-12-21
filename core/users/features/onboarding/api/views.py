"""HTTP adapters for the caller's own Get Started guide. Each handler calls one command or query."""

from drf_api_contracts import OperationContract, ResponseContract
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from core.common.api.command_views import CommandAPIView
from core.common.api.operations import operation
from core.users.access import effective_permissions
from core.users.features.onboarding.application import (
    CompleteStepInput,
    TrackInput,
    acknowledge_onboarding_rules,
    complete_onboarding_step,
    complete_onboarding_track,
    dismiss_onboarding_track,
    reset_onboarding_track,
)
from core.users.features.onboarding.contracts import ActorContext
from core.users.features.onboarding.queries import get_onboarding

from .serializers import (
    OnboardingActionSerializer,
    OnboardingSerializer,
    OnboardingStepCompleteSerializer,
    OnboardingTrackSerializer,
)


def actor_context(request: Request) -> ActorContext:
    user_id = request.user.pk
    assert user_id is not None  # IsAuthenticated admits signed-in users only.
    return ActorContext(user_id=user_id, permissions=frozenset(effective_permissions(request.user)))


class OnboardingAPIView(CommandAPIView):
    # A guide belongs to a person: API-key callers have none, so only signed-in users reach these routes.
    permission_classes = [IsAuthenticated]
    schema_tags = ("User Profiles",)


class OnboardingDetailAPIView(OnboardingAPIView):
    """The caller's Get Started guide: whether the account is new, and every track their permissions open."""

    get_contract = OperationContract(
        success=ResponseContract.success("Onboarding", OnboardingSerializer),
        bad_request=ResponseContract.bad_request(),
        unauthorized=ResponseContract.unauthorized(),
        # The contract gate requires 403 on every signed-in operation (DOC-2, SEC-16).
        forbidden=ResponseContract.forbidden(),
    )

    def handle_get(self, request: Request, **kwargs) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: get_onboarding(actor=actor_context(request)))


class OnboardingTrackStepCompleteActionAPIView(OnboardingAPIView):
    """Record one finished module of a track. Running it again changes nothing."""

    post_contract = operation(
        "OnboardingTrack", OnboardingTrackSerializer, request=OnboardingStepCompleteSerializer
    )

    def handle_post(self, request: Request, track_key: str, **kwargs) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        data = CompleteStepInput(track_key=track_key, step_key=serializer.validated_data["step_key"])
        return self._execute(lambda: complete_onboarding_step(actor=actor_context(request), data=data))


class _TrackActionAPIView(OnboardingAPIView):
    command = staticmethod(complete_onboarding_track)

    def handle_post(self, request: Request, track_key: str, **kwargs) -> Response:
        _, error = self.validate_query()
        if error is None:
            _, error = self.validate_request()
        if error is not None:
            return error
        command = type(self).command
        return self._execute(lambda: command(actor=actor_context(request), data=TrackInput(track_key=track_key)))


def _track_action(name: str):
    return operation(name, OnboardingTrackSerializer, request=OnboardingActionSerializer)


class OnboardingTrackCompleteActionAPIView(_TrackActionAPIView):
    """Mark the track finished; the first finish time is kept."""

    post_contract = _track_action("OnboardingTrackComplete")
    command = staticmethod(complete_onboarding_track)


class OnboardingTrackDismissActionAPIView(_TrackActionAPIView):
    """Skip the track for now. A finished track stays finished."""

    post_contract = _track_action("OnboardingTrackDismiss")
    command = staticmethod(dismiss_onboarding_track)


class OnboardingTrackResetActionAPIView(_TrackActionAPIView):
    """Start the track over, to replay the guide."""

    post_contract = _track_action("OnboardingTrackReset")
    command = staticmethod(reset_onboarding_track)


class OnboardingTrackRulesAcknowledgeActionAPIView(_TrackActionAPIView):
    """Record that the caller read the lab rules at the end of the track; the first time is kept."""

    post_contract = _track_action("OnboardingTrackRulesAcknowledge")
    command = staticmethod(acknowledge_onboarding_rules)
