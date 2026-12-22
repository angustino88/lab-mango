"""Signed agent route: register the desktop app's own key (PUT /agent/app-key)."""

from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed

from core.agents.api.authentication import IsAgentService
from core.agents.api.observation_authentication import ObservationSignatureAuthentication
from core.agents.application import set_app_key
from core.agents.exceptions import AgentRequestUnauthenticated
from core.common.api.command_views import CommandAPIView
from core.common.api.operations import operation


class AgentAppKeySerializer(serializers.Serializer):
    public_key = serializers.CharField(max_length=256, help_text="base64url DER SubjectPublicKeyInfo, Ed25519.")


class AgentAppKeyResultSerializer(serializers.Serializer):
    agent_uid = serializers.UUIDField()
    app_public_key_sha256 = serializers.CharField()


class AgentAppKeyAPIView(CommandAPIView):
    """Set the key the desktop app signs with; the enrolled key signs this request.

    The app's key works on every agent route except this one, the command routes and the telemetry routes (`403`). A new
    key replaces the earlier one; enrolling again removes it.
    """

    authentication_classes = [ObservationSignatureAuthentication]
    permission_classes = [IsAgentService]
    schema_tags = ("Agents",)
    put_contract = operation(
        "AgentAppKeySet", AgentAppKeyResultSerializer, request=AgentAppKeySerializer, forbidden=True
    )

    def handle_put(self, request, **kwargs):
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        try:
            return self._execute(
                lambda: set_app_key(request.user.identity, public_key=serializer.validated_data["public_key"])
            )
        except AgentRequestUnauthenticated:
            raise AuthenticationFailed("Agent request authentication failed.") from None
