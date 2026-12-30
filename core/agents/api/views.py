"""HTTP views for operator and agent-facing lifecycle operations."""

from __future__ import annotations

import logging

from django.conf import settings
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from core.agents.api.authentication import AgentPrincipal, AgentSignatureAuthentication, IsAuthenticatedAgent
from core.agents.api.observation_authentication import ObservationSignatureAuthentication
from core.agents.application import (
    EnrollAgentInput,
    agent_write,
    create_enrollment_grant,
    enroll_agent,
    issue_grant_for_agent,
    record_agent_heartbeat,
    refuse_app_report,
    revoke_enrollment_grant,
    transition_agent_state,
)
from core.agents.contracts import CreateEnrollmentGrantInput
from core.agents.exceptions import (
    AgentEnrollmentConflict,
    AgentEquipmentNotFound,
    AgentProofInvalid,
    AgentRequestUnauthenticated,
    EnrollmentGrantInvalid,
)
from core.agents.features.commands.public import command_verify_keys, commands_enabled, pending_command_count
from core.agents.models import AgentIdentity, EnrollmentGrant
from core.agents.queries import agent_grants, agent_list
from core.common.api.correlation import get_request_id
from core.common.api.pagination import ResultsSetPagination
from core.labs.features.analytics.public import (
    RecordStorageQuotaBatchInput,
    StorageQuotaMeasurementItem,
    record_storage_quota_batch,
)
from core.labs.features.bench_bookings.public import (
    AgentBookingRefusal,
    AgentExtensionBenchNotFree,
    AgentExtensionNotAllowed,
    CheckAgentBookingLoginInput,
    CheckInAgentBookingInput,
    CompleteAgentBookingInput,
    ExtendAgentBookingInput,
    check_agent_booking_login,
    check_in_agent_booking,
    complete_agent_booking,
    extend_agent_booking,
)
from core.labs.features.equipment.public import (
    SyncComputingActivityInput,
    SyncComputingProfileInput,
    sync_computing_activity,
    sync_computing_profile,
)
from core.labs.features.lab_sessions.public import (
    RecordSessionLogInput,
    SessionLogConflict,
    SessionLogEquipmentUnavailable,
    SessionLogInvalid,
    record_session_log,
)
from core.labs.models import Equipment
from core.routing.api.serializers import ErrorEnvelopeSerializer
from core.users.public import LabsAccessPolicy, LabsPermission, lab_access_for_username

from .serializers import (
    AgentActivityDataSerializer,
    AgentActivityReportSerializer,
    AgentActivityResponseSerializer,
    AgentBookingCheckInDataSerializer,
    AgentBookingCheckInResponseSerializer,
    AgentBookingCompleteDataSerializer,
    AgentBookingCompleteResponseSerializer,
    AgentBookingExtendDataSerializer,
    AgentBookingExtendErrorSerializer,
    AgentBookingExtendRequestSerializer,
    AgentBookingExtendResponseSerializer,
    AgentBookingValidationDataSerializer,
    AgentBookingValidationRequestSerializer,
    AgentBookingValidationResponseSerializer,
    AgentComputingProfileDataSerializer,
    AgentComputingProfileReportSerializer,
    AgentComputingProfileResponseSerializer,
    AgentDetailResponseSerializer,
    AgentEnrollmentResponseSerializer,
    AgentHeartbeatRequestSerializer,
    AgentHeartbeatResponseSerializer,
    AgentIdentitySerializer,
    AgentInfoResponseSerializer,
    AgentListQuerySerializer,
    AgentListResponseSerializer,
    AgentSessionLogDataSerializer,
    AgentSessionLogReportSerializer,
    AgentSessionLogResponseSerializer,
    AgentStorageQuotaDataSerializer,
    AgentStorageQuotaReportSerializer,
    AgentStorageQuotaResponseSerializer,
    AgentUserAccessDataSerializer,
    AgentUserAccessRequestSerializer,
    AgentUserAccessResponseSerializer,
    CreateAgentGrantRequestSerializer,
    CreateGrantForAgentRequestSerializer,
    EnrollAgentRequestSerializer,
    EnrollmentGrantIssuedResponseSerializer,
    EnrollmentGrantListResponseSerializer,
    EnrollmentGrantResponseSerializer,
    EnrollmentGrantSerializer,
)

logger = logging.getLogger(__name__)


def _error_response(
    status_code: int, code: str, message: str, request: Request, details: list | None = None
) -> Response:
    req_id = get_request_id(request)
    return Response(
        {
            "error": {
                "code": code,
                "message": message,
                "details": details if details is not None else [],
                "request_id": req_id,
            }
        },
        status=status_code,
    )


def _command_endpoints() -> dict[str, str]:
    claim = reverse("agent-command-claim")
    return {
        "commands_claim": claim,
        "command_report": claim.removesuffix("actions/claim") + "{command_id}/actions/report",
        "command_keys": reverse("agent-command-keys"),
        "command_package_access": claim.removesuffix("actions/claim") + "{command_id}/actions/authorize-download",
        "software": reverse("agent-software-report"),
    }


# Agents: lab operators only (agent.manage), reads included (owner decision 2026-11-20, role-based-access-redesign.md F8).
AGENT_ACCESS = LabsAccessPolicy.of("AgentAccess", read=LabsPermission.AGENT_MANAGE, write=LabsPermission.AGENT_MANAGE)


class AgentListCreateAPIView(APIView):
    """List agent identities or issue an initial enrollment grant."""

    # Reads: any authenticated user. Writes (grants, revoke, decommission): lab coordinators and admins.
    permission_classes = [AGENT_ACCESS]
    # An invalid payload is answered with 400 invalid_request, never 422.
    openapi_unreachable_problems = frozenset({"422"})

    @extend_schema(
        operation_id="list_agents",
        summary="List enrolled and pending agents",
        parameters=[
            OpenApiParameter(
                "page",
                {"type": "integer", "minimum": 1},
                OpenApiParameter.QUERY,
                required=False,
                description="Page number (>= 1)",
            ),
            OpenApiParameter(
                "page_size",
                {"type": "integer", "minimum": 1, "maximum": 100},
                OpenApiParameter.QUERY,
                required=False,
                description="Page size (1..100, default 25)",
            ),
            OpenApiParameter(
                "equipment",
                str,
                OpenApiParameter.QUERY,
                required=False,
                description="Comma-separated computing equipment ids (1..100); returns only their agents.",
            ),
            OpenApiParameter(
                "equipment_uid",
                {"type": "string", "format": "uuid"},
                OpenApiParameter.QUERY,
                required=False,
                description="Computing equipment UID; returns only its agents.",
            ),
            OpenApiParameter(
                "state",
                str,
                OpenApiParameter.QUERY,
                required=False,
                description="Comma-separated agent states: pending, active, revoked, decommissioned.",
            ),
        ],
        responses={
            200: OpenApiResponse(response=AgentListResponseSerializer, description="Page of agents"),
            400: OpenApiResponse(
                response=ErrorEnvelopeSerializer, description="Invalid page, page_size or filter value"
            ),
            404: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Page out of range"),
            401: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Unauthorized"),
        },
        tags=["Agents (Operator)"],
    )
    def get(self, request: Request) -> Response:
        query = AgentListQuerySerializer(data=request.query_params)
        if not query.is_valid():
            return _error_response(
                status.HTTP_400_BAD_REQUEST,
                "invalid_request",
                "Invalid agent filter.",
                request,
                details=[{"field": k, "message": str(v[0])} for k, v in query.errors.items()],
            )
        # COL-1: bounded page-number pagination; pk tie-breaker keeps pages stable.
        agents = agent_list(
            equipment_ids=query.validated_data.get("equipment", ()),
            equipment_uid=query.validated_data.get("equipment_uid"),
            states=query.validated_data.get("state", ()),
        )
        paginator = ResultsSetPagination()
        page = paginator.paginate_queryset(agents, request, view=self)
        return paginator.get_paginated_response(AgentIdentitySerializer(page, many=True).data)

    @extend_schema(
        operation_id="create_agent_grant",
        summary="Issue a one-time enrollment grant for computing equipment",
        request=CreateAgentGrantRequestSerializer,
        responses={
            201: OpenApiResponse(
                response=EnrollmentGrantIssuedResponseSerializer, description="Enrollment grant issued"
            ),
            400: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Invalid request"),
            401: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Unauthorized"),
            403: OpenApiResponse(
                response=ErrorEnvelopeSerializer, description="Caller is not a lab coordinator or admin"
            ),
            404: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Computing equipment not found"),
            409: OpenApiResponse(
                response=ErrorEnvelopeSerializer, description="Equipment already has pending or active agent"
            ),
        },
        tags=["Agents (Operator)"],
    )
    def post(self, request: Request) -> Response:
        req_serializer = CreateAgentGrantRequestSerializer(data=request.data)
        if not req_serializer.is_valid():
            return _error_response(
                status.HTTP_400_BAD_REQUEST,
                "invalid_request",
                "Invalid grant request parameters.",
                request,
                details=[{"field": k, "message": str(v[0])} for k, v in req_serializer.errors.items()],
            )

        cmd = CreateEnrollmentGrantInput(
            equipment_uid=req_serializer.validated_data["equipment_uid"],
            ttl_minutes=req_serializer.validated_data["ttl_minutes"],
        )
        try:
            issued = create_enrollment_grant(cmd, actor=request.user)
        except AgentEquipmentNotFound as exc:
            return _error_response(status.HTTP_404_NOT_FOUND, "equipment_not_found", str(exc), request)
        except AgentEnrollmentConflict as exc:
            return _error_response(status.HTTP_409_CONFLICT, "enrollment_conflict", str(exc), request)

        return Response(
            {
                "data": {
                    "agent_uid": str(issued.agent_uid),
                    "equipment_uid": str(issued.equipment_uid),
                    "grant": issued.grant,
                    "expires_at": issued.expires_at,
                }
            },
            status=status.HTTP_201_CREATED,
        )


class AgentDetailAPIView(APIView):
    """Retrieve detail of an enrolled agent."""

    # Reads: any authenticated user. Writes (grants, revoke, decommission): lab coordinators and admins.
    permission_classes = [AGENT_ACCESS]

    @extend_schema(
        operation_id="get_agent_detail",
        summary="Retrieve agent identity detail",
        responses={
            200: OpenApiResponse(response=AgentDetailResponseSerializer, description="Agent detail"),
            401: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Unauthorized"),
            404: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Agent not found"),
        },
        tags=["Agents (Operator)"],
    )
    def get(self, request: Request, pk: int) -> Response:
        agent = get_object_or_404(AgentIdentity.objects.select_related("equipment"), pk=pk)
        return Response({"data": AgentIdentitySerializer(agent).data}, status=status.HTTP_200_OK)


class AgentGrantCreateAPIView(APIView):
    """List an agent's enrollment grants, or issue a new or recovery grant for it."""

    # Reads: any authenticated user. Writes (grants, revoke, decommission): lab coordinators and admins.
    permission_classes = [AGENT_ACCESS]
    # An invalid payload is answered with 400 invalid_request, never 422.
    openapi_unreachable_problems = frozenset({"422"})

    @extend_schema(
        operation_id="list_agent_grants",
        summary="List an agent's enrollment grants (metadata only)",
        description="Newest first. The clear grant is returned only once, by the call that issues it.",
        parameters=[
            OpenApiParameter(
                "page",
                {"type": "integer", "minimum": 1},
                OpenApiParameter.QUERY,
                required=False,
                description="Page number (>= 1)",
            ),
            OpenApiParameter(
                "page_size",
                {"type": "integer", "minimum": 1, "maximum": 100},
                OpenApiParameter.QUERY,
                required=False,
                description="Page size (1..100, default 25)",
            ),
        ],
        responses={
            200: OpenApiResponse(response=EnrollmentGrantListResponseSerializer, description="Page of grants"),
            400: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Invalid page or page_size"),
            401: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Unauthorized"),
            404: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Agent not found or page out of range"),
        },
        tags=["Agents (Operator)"],
    )
    def get(self, request: Request, pk: int) -> Response:
        agent = get_object_or_404(AgentIdentity, pk=pk)
        paginator = ResultsSetPagination()
        page = paginator.paginate_queryset(agent_grants(agent.pk), request, view=self)
        return paginator.get_paginated_response(EnrollmentGrantSerializer(page, many=True).data)

    @extend_schema(
        operation_id="create_agent_recovery_grant",
        summary="Issue a recovery enrollment grant for an agent's equipment",
        request=CreateGrantForAgentRequestSerializer,
        responses={
            201: OpenApiResponse(response=EnrollmentGrantIssuedResponseSerializer, description="Grant issued"),
            400: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Invalid request"),
            401: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Unauthorized"),
            403: OpenApiResponse(
                response=ErrorEnvelopeSerializer, description="Caller is not a lab coordinator or admin"
            ),
            404: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Agent not found"),
            409: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Enrollment conflict"),
        },
        tags=["Agents (Operator)"],
    )
    def post(self, request: Request, pk: int) -> Response:
        agent = get_object_or_404(AgentIdentity.objects.select_related("equipment"), pk=pk)
        req_serializer = CreateGrantForAgentRequestSerializer(data=request.data)
        if not req_serializer.is_valid():
            return _error_response(
                status.HTTP_400_BAD_REQUEST,
                "invalid_request",
                "Invalid parameters.",
                request,
            )

        try:
            ttl = req_serializer.validated_data.get("ttl_minutes", 15)
            issued = issue_grant_for_agent(agent.pk, ttl, actor=request.user)
        except AgentEnrollmentConflict as exc:
            return _error_response(status.HTTP_409_CONFLICT, "enrollment_conflict", str(exc), request)

        return Response(
            {
                "data": {
                    "agent_uid": str(issued.agent_uid),
                    "equipment_uid": str(issued.equipment_uid),
                    "grant": issued.grant,
                    "expires_at": issued.expires_at,
                }
            },
            status=status.HTTP_201_CREATED,
        )


class AgentGrantRevokeActionAPIView(APIView):
    """Revoke one unredeemed enrollment grant of an agent."""

    # Reads: any authenticated user. Writes (grants, revoke, decommission): lab coordinators and admins.
    permission_classes = [AGENT_ACCESS]

    @extend_schema(
        operation_id="revoke_agent_grant",
        summary="Revoke an unredeemed enrollment grant",
        description=(
            "Idempotent: revoking a revoked grant returns it unchanged. When a pending agent is left "
            "with no usable grant it becomes revoked, freeing the computer for a new enrollment."
        ),
        request=None,
        responses={
            200: OpenApiResponse(response=EnrollmentGrantResponseSerializer, description="Grant revoked"),
            401: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Unauthorized"),
            403: OpenApiResponse(
                response=ErrorEnvelopeSerializer, description="Caller is not a lab coordinator or admin"
            ),
            404: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Agent or grant not found"),
            409: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Grant was already redeemed"),
        },
        tags=["Agents (Operator)"],
    )
    def post(self, request: Request, pk: int, grant_id: int) -> Response:
        # A grant's agent never changes, so this ownership check cannot race the revoke below.
        get_object_or_404(EnrollmentGrant, pk=grant_id, agent_id=pk)
        try:
            revoke_enrollment_grant(grant_id, actor=request.user)
        except EnrollmentGrantInvalid as exc:
            return _error_response(status.HTTP_409_CONFLICT, "grant_redeemed", str(exc), request)
        grant = EnrollmentGrant.objects.select_related("creator").get(pk=grant_id)
        return Response({"data": EnrollmentGrantSerializer(grant).data}, status=status.HTTP_200_OK)


class AgentRevokeActionAPIView(APIView):
    """Revoke an active agent identity."""

    # Reads: any authenticated user. Writes (grants, revoke, decommission): lab coordinators and admins.
    permission_classes = [AGENT_ACCESS]

    @extend_schema(
        operation_id="revoke_agent",
        request=None,  # the action takes no body
        summary="Revoke an agent identity",
        responses={
            200: OpenApiResponse(response=AgentDetailResponseSerializer, description="Agent revoked"),
            401: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Unauthorized"),
            403: OpenApiResponse(
                response=ErrorEnvelopeSerializer, description="Caller is not a lab coordinator or admin"
            ),
            404: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Agent not found"),
            409: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Conflict"),
        },
        tags=["Agents (Operator)"],
    )
    def post(self, request: Request, pk: int) -> Response:
        agent = get_object_or_404(AgentIdentity, pk=pk)
        try:
            updated = transition_agent_state(agent.agent_uid, AgentIdentity.State.REVOKED, actor=request.user)
        except AgentEnrollmentConflict as exc:
            return _error_response(status.HTTP_409_CONFLICT, "conflict", str(exc), request)

        return Response({"data": AgentIdentitySerializer(updated).data}, status=status.HTTP_200_OK)


class AgentDecommissionActionAPIView(APIView):
    """Decommission an active agent identity."""

    # Reads: any authenticated user. Writes (grants, revoke, decommission): lab coordinators and admins.
    permission_classes = [AGENT_ACCESS]

    @extend_schema(
        operation_id="decommission_agent",
        request=None,  # the action takes no body
        summary="Decommission an agent identity",
        responses={
            200: OpenApiResponse(response=AgentDetailResponseSerializer, description="Agent decommissioned"),
            401: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Unauthorized"),
            403: OpenApiResponse(
                response=ErrorEnvelopeSerializer, description="Caller is not a lab coordinator or admin"
            ),
            404: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Agent not found"),
            409: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Conflict"),
        },
        tags=["Agents (Operator)"],
    )
    def post(self, request: Request, pk: int) -> Response:
        agent = get_object_or_404(AgentIdentity, pk=pk)
        try:
            updated = transition_agent_state(agent.agent_uid, AgentIdentity.State.DECOMMISSIONED, actor=request.user)
        except AgentEnrollmentConflict as exc:
            return _error_response(status.HTTP_409_CONFLICT, "conflict", str(exc), request)

        return Response({"data": AgentIdentitySerializer(updated).data}, status=status.HTTP_200_OK)


class AgentEnrollmentAPIView(APIView):
    """Redeem an enrollment grant with agent proof (POST /agent/enrollments)."""

    permission_classes = [AllowAny]
    # An invalid payload is answered with 400 invalid_request, never 422.
    openapi_unreachable_problems = frozenset({"422"})

    @extend_schema(
        operation_id="enroll_agent",
        summary="Redeem one-time grant with agent private key proof",
        request=EnrollAgentRequestSerializer,
        responses={
            201: OpenApiResponse(
                response=AgentEnrollmentResponseSerializer, description="Agent successfully enrolled"
            ),
            400: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Invalid grant or proof"),
            409: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Enrollment conflict"),
        },
        tags=["Agents"],
    )
    def post(self, request: Request) -> Response:
        req_serializer = EnrollAgentRequestSerializer(data=request.data)
        if not req_serializer.is_valid():
            return _error_response(
                status.HTTP_400_BAD_REQUEST,
                "invalid_request",
                "Invalid enrollment payload.",
                request,
                details=[{"field": k, "message": str(v[0])} for k, v in req_serializer.errors.items()],
            )

        cmd = EnrollAgentInput(
            grant=req_serializer.validated_data["grant"],
            public_key=req_serializer.validated_data["public_key"],
            key_storage=req_serializer.validated_data["key_storage"],
            fingerprint=req_serializer.validated_data.get("fingerprint", ""),
            agent_version=req_serializer.validated_data["agent_version"],
            proof=req_serializer.validated_data["proof"],
        )
        try:
            identity = enroll_agent(cmd)
        except EnrollmentGrantInvalid as exc:
            return _error_response(status.HTTP_400_BAD_REQUEST, "invalid_grant", str(exc), request)
        except AgentProofInvalid as exc:
            return _error_response(status.HTTP_400_BAD_REQUEST, "invalid_proof", str(exc), request)
        except AgentEnrollmentConflict as exc:
            return _error_response(status.HTTP_409_CONFLICT, "enrollment_conflict", str(exc), request)
        except ValueError as exc:
            # Raised only with fixed, client-safe messages by enroll_agent's metadata checks.
            return _error_response(status.HTTP_400_BAD_REQUEST, "invalid_request", str(exc), request)

        return Response(
            {"data": {**AgentIdentitySerializer(identity).data, "command_verify_keys": command_verify_keys()}},
            status=status.HTTP_201_CREATED,
        )


class AgentHeartbeatAPIView(APIView):
    """Update agent liveness (POST /agent/heartbeat) for a request signed by the agent's enrolled key."""

    authentication_classes = [AgentSignatureAuthentication]
    permission_classes = [IsAuthenticatedAgent]
    # An invalid payload is answered with 400 invalid_request, never 422.
    openapi_unreachable_problems = frozenset({"422"})

    @extend_schema(
        operation_id="agent_heartbeat",
        summary="Record agent heartbeat",
        description=(
            "Requires the X-Agent-Id, X-Agent-Timestamp, X-Agent-Nonce and X-Agent-Signature headers "
            "(see the agentSignatureAuth security scheme); the signed X-Agent-Id identifies the agent."
        ),
        request=AgentHeartbeatRequestSerializer,
        responses={
            200: OpenApiResponse(response=AgentHeartbeatResponseSerializer, description="Heartbeat acknowledged"),
            400: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Invalid request"),
            401: OpenApiResponse(
                response=ErrorEnvelopeSerializer,
                description="Missing, invalid, stale or replayed signature, or agent not active",
            ),
            429: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Request rate exceeded"),
        },
        tags=["Agents"],
    )
    def post(self, request: Request) -> Response:
        req_serializer = AgentHeartbeatRequestSerializer(data=request.data)
        if not req_serializer.is_valid():
            return _error_response(
                status.HTTP_400_BAD_REQUEST, "invalid_request", "Invalid heartbeat payload.", request
            )

        principal = request.user
        if not isinstance(principal, AgentPrincipal):  # guaranteed by IsAuthenticatedAgent
            raise AuthenticationFailed("Agent request authentication failed.")
        identity = principal.identity
        try:
            seen_at = record_agent_heartbeat(
                identity,
                agent_version=req_serializer.validated_data.get("agent_version"),
                is_app=principal.is_app,
            )
        except AgentRequestUnauthenticated:
            raise AuthenticationFailed("Agent request authentication failed.") from None
        return Response(
            {"data": {"status": "ok", "last_seen_at": seen_at, "pending_commands": pending_command_count(identity)}},
            status=status.HTTP_200_OK,
        )


class AgentActivityAPIView(APIView):
    """Report the live activity of the agent's own computer (PATCH /agent/equipment/activity).

    The computer is the one the signing agent is enrolled for (``AgentIdentity.equipment``); the
    request never names equipment. Race guard and idempotency come from the equipment command
    (activity row lock; repeating a report changes nothing but the report time).
    """

    authentication_classes = [AgentSignatureAuthentication]
    permission_classes = [IsAuthenticatedAgent]

    @extend_schema(
        operation_id="agent_report_activity",
        summary="Report live activity of the agent's computer",
        description=(
            "Requires the X-Agent-Id, X-Agent-Timestamp, X-Agent-Nonce and X-Agent-Signature headers "
            "(see the agentSignatureAuth security scheme). Send only the fields that changed."
        ),
        request=AgentActivityReportSerializer,
        responses={
            200: OpenApiResponse(response=AgentActivityResponseSerializer, description="Activity recorded"),
            400: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Body is not a JSON object"),
            401: OpenApiResponse(
                response=ErrorEnvelopeSerializer,
                description="Missing, invalid, stale or replayed signature, or agent not active",
            ),
            409: OpenApiResponse(
                response=ErrorEnvelopeSerializer,
                description="The agent's computer was deleted or is no longer computing equipment",
            ),
            422: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Unknown field or invalid value"),
            429: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Request rate exceeded"),
        },
        tags=["Agents"],
    )
    def patch(self, request: Request) -> Response:
        if not isinstance(request.data, dict):
            return _error_response(status.HTTP_400_BAD_REQUEST, "invalid_request", "Send a JSON object.", request)
        req_serializer = AgentActivityReportSerializer(data=request.data)
        unknown = sorted(set(request.data) - set(req_serializer.fields))
        if unknown or not req_serializer.is_valid():
            details = [{"field": name, "message": "Unknown or read-only field."} for name in unknown]
            if not unknown:
                details = [{"field": k, "message": str(v[0])} for k, v in req_serializer.errors.items()]
            return _error_response(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "validation_failed", "Invalid activity report.", request, details
            )
        principal = request.user
        if not isinstance(principal, AgentPrincipal):  # guaranteed by IsAuthenticatedAgent
            raise AuthenticationFailed("Agent request authentication failed.")
        try:
            with agent_write(principal.identity):
                activity = sync_computing_activity(
                    SyncComputingActivityInput(
                        computing_id=principal.identity.equipment_id,
                        fields=tuple(req_serializer.validated_data.items()),
                    ),
                    actor=None,  # an agent report: refreshes last_agent_report_at
                )
        except Equipment.DoesNotExist:
            return _error_response(
                status.HTTP_409_CONFLICT,
                "equipment_unavailable",
                "The computer this agent is enrolled for is deleted or no longer computing equipment.",
                request,
            )
        except ValidationError as error:
            details = [{"field": k, "message": str(v[0])} for k, v in error.message_dict.items()]
            return _error_response(
                status.HTTP_422_UNPROCESSABLE_ENTITY, "validation_failed", "Invalid activity report.", request, details
            )
        return Response({"data": AgentActivityDataSerializer(activity).data}, status=status.HTTP_200_OK)


def _flatten_serializer_errors(errors, prefix: str = "") -> list[dict[str, str]]:
    details: list[dict[str, str]] = []
    if isinstance(errors, dict):
        for key, value in errors.items():
            field = f"{prefix}.{key}" if prefix else str(key)
            details.extend(_flatten_serializer_errors(value, field))
    elif isinstance(errors, list):
        for index, item in enumerate(errors):
            if isinstance(item, (dict, list)):
                field = f"{prefix}[{index}]" if prefix else f"[{index}]"
                details.extend(_flatten_serializer_errors(item, field))
            else:
                entry: dict[str, str] = {"message": str(item)}
                if prefix and prefix != "non_field_errors":
                    entry["field"] = prefix
                details.append(entry)
    else:
        entry = {"message": str(errors)}
        if prefix and prefix != "non_field_errors":
            entry["field"] = prefix
        details.append(entry)
    return details[:100]


def _validation_details(serializer, unknown: list[str]) -> list[dict[str, str]]:
    if unknown:
        return [{"field": name, "message": "Unknown or read-only field."} for name in unknown]
    return _flatten_serializer_errors(serializer.errors)


def _signing_identity(request: Request) -> AgentIdentity:
    principal = request.user
    if not isinstance(principal, AgentPrincipal):  # guaranteed by IsAuthenticatedAgent
        raise AuthenticationFailed("Agent request authentication failed.")
    return principal.identity


class AgentComputingProfileAPIView(APIView):
    """Report the hardware/OS/IP/disk profile of the agent's computer (PATCH /agent/equipment/computing-profile).

    The computer is derived from the signing agent identity; the body never names equipment and
    cannot modify operational ``hostname``, ``rdp_file``, or ``technical_user``. Race guard and
    idempotency come from ``equipment.sync_computing_profile`` (row locks; repeating unchanged values
    is a no-op).
    """

    authentication_classes = [ObservationSignatureAuthentication]
    permission_classes = [IsAuthenticatedAgent]

    @extend_schema(
        operation_id="agent_report_computing_profile",
        summary="Report hardware, OS, IP address and disk usage profile of the agent's computer",
        description=(
            "Requires the X-Agent-Id, X-Agent-Timestamp, X-Agent-Nonce and X-Agent-Signature headers "
            "(see the observationSignatureAuth security scheme). Updates only agent-owned computing "
            "profile fields (ip_address, os_name, disk_usage, system_info). Operational hostname and RDP "
            "files remain manually managed and are refused here."
        ),
        request=AgentComputingProfileReportSerializer,
        responses={
            200: OpenApiResponse(
                response=AgentComputingProfileResponseSerializer, description="Computing profile recorded"
            ),
            400: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Body is not a JSON object"),
            401: OpenApiResponse(
                response=ErrorEnvelopeSerializer,
                description="Missing, invalid, stale or replayed signature, or agent not active",
            ),
            403: OpenApiResponse(
                response=ErrorEnvelopeSerializer,
                description="Signed with the desktop app's key while the computer's service reports this itself",
            ),
            409: OpenApiResponse(
                response=ErrorEnvelopeSerializer,
                description="The agent's computer was deleted or is no longer computing equipment",
            ),
            413: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Snapshot exceeds 256 KiB"),
            422: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Unknown field or invalid value"),
            429: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Request rate exceeded"),
        },
        tags=["Agents"],
    )
    def patch(self, request: Request) -> Response:
        if not isinstance(request.data, dict):
            return _error_response(status.HTTP_400_BAD_REQUEST, "invalid_request", "Send a JSON object.", request)
        serializer = AgentComputingProfileReportSerializer(data=request.data)
        unknown = sorted(set(request.data) - set(serializer.fields))
        if unknown or not serializer.is_valid():
            return _error_response(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "validation_failed",
                "Invalid computing profile report.",
                request,
                _validation_details(serializer, unknown),
            )
        identity = _signing_identity(request)
        if getattr(request.user, "is_app", False):
            refuse_app_report(identity)
        try:
            with agent_write(identity):
                profile = sync_computing_profile(
                    SyncComputingProfileInput(
                        computing_id=identity.equipment_id,
                        fields=tuple(serializer.validated_data.items()),
                    ),
                    actor=None,
                )
        except Equipment.DoesNotExist:
            return _error_response(
                status.HTTP_409_CONFLICT,
                "equipment_unavailable",
                "The computer this agent is enrolled for is deleted or no longer computing equipment.",
                request,
            )
        except ValidationError as error:
            details = [{"field": k, "message": str(v[0])} for k, v in error.message_dict.items()]
            return _error_response(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "validation_failed",
                "Invalid computing profile report.",
                request,
                details,
            )
        return Response({"data": AgentComputingProfileDataSerializer(profile).data}, status=status.HTTP_200_OK)


class AgentStorageQuotaAPIView(APIView):
    """Report shared-drive user storage quota measurements (POST /agent/storage-quotas).

    The computer identifier is derived server-side from the signing agent's equipment. Retrying
    with the same ``measured_at`` is idempotent via ``labs_storage_measurement_identity_uniq``.
    """

    authentication_classes = [ObservationSignatureAuthentication]
    permission_classes = [IsAuthenticatedAgent]

    @extend_schema(
        operation_id="agent_report_storage_quotas",
        summary="Report per-user shared-drive storage quota measurements from the agent's computer",
        description=(
            "Requires the X-Agent-Id, X-Agent-Timestamp, X-Agent-Nonce and X-Agent-Signature headers "
            "(see the observationSignatureAuth security scheme). Safe to retry with the same "
            "measured_at timestamp; existing rows for the same computer, account and timestamp are "
            "counted as duplicates."
        ),
        request=AgentStorageQuotaReportSerializer,
        responses={
            200: OpenApiResponse(response=AgentStorageQuotaResponseSerializer, description="Storage quotas processed"),
            400: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Body is not a JSON object"),
            401: OpenApiResponse(
                response=ErrorEnvelopeSerializer,
                description="Missing, invalid, stale or replayed signature, or agent not active",
            ),
            409: OpenApiResponse(
                response=ErrorEnvelopeSerializer,
                description="The agent's computer was deleted or is no longer computing equipment",
            ),
            413: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Report exceeds 256 KiB"),
            422: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Unknown field or invalid value"),
            429: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Request rate exceeded"),
        },
        tags=["Agents"],
    )
    def post(self, request: Request) -> Response:
        if not isinstance(request.data, dict):
            return _error_response(status.HTTP_400_BAD_REQUEST, "invalid_request", "Send a JSON object.", request)
        serializer = AgentStorageQuotaReportSerializer(data=request.data)
        unknown = sorted(set(request.data) - set(serializer.fields))
        if unknown or not serializer.is_valid():
            return _error_response(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "validation_failed",
                "Invalid storage quota report.",
                request,
                _validation_details(serializer, unknown),
            )
        identity = _signing_identity(request)
        equipment = (
            Equipment.objects.select_related("computing_profile")
            .filter(pk=identity.equipment_id, deleted_at__isnull=True, computing_profile__isnull=False)
            .first()
        )
        if equipment is None:
            return _error_response(
                status.HTTP_409_CONFLICT,
                "equipment_unavailable",
                "The computer this agent is enrolled for is deleted or no longer computing equipment.",
                request,
            )
        computer_identifier = (equipment.sku or equipment.computing_profile.hostname or str(equipment.uid)).strip()
        validated = serializer.validated_data
        items = tuple(
            StorageQuotaMeasurementItem(
                account_identifier=entry["account_identifier"],
                account_display_name=entry.get("account_display_name", ""),
                used_gibibytes=entry["used_gibibytes"],
                quota_gibibytes=entry["quota_gibibytes"],
                source_account_identifier=entry.get("source_account_identifier", ""),
            )
            for entry in validated["measurements"]
        )
        with agent_write(identity):
            result = record_storage_quota_batch(
                RecordStorageQuotaBatchInput(
                    computer_identifier=computer_identifier,
                    measured_at=validated["measured_at"],
                    measurements=items,
                ),
                actor=None,
            )
        return Response({"data": AgentStorageQuotaDataSerializer(result).data}, status=status.HTTP_200_OK)


class AgentSessionLogAPIView(APIView):
    """Store one completed remote session (POST /agent/session-logs), pushed once after logout.

    The computer is the one the signing agent is enrolled for. Race guard and idempotency come from
    ``lab_sessions.record_session_log`` (unique computer, agent and event id).
    """

    authentication_classes = [AgentSignatureAuthentication]
    permission_classes = [IsAuthenticatedAgent]

    @extend_schema(
        operation_id="agent_record_session_log",
        summary="Record a completed remote session",
        description=(
            "Requires the X-Agent-Id, X-Agent-Timestamp, X-Agent-Nonce and X-Agent-Signature headers "
            "(see the agentSignatureAuth security scheme). Send once after logout. Repeat the same "
            "event_id when retrying: identical values return 200 with the stored record. Rejected when "
            "logout is more than 5 minutes ahead of server time, login is more than 7 days old, or active "
            "time exceeds the time between login and logout."
        ),
        request=AgentSessionLogReportSerializer,
        responses={
            201: OpenApiResponse(response=AgentSessionLogResponseSerializer, description="Session stored"),
            200: OpenApiResponse(
                response=AgentSessionLogResponseSerializer, description="Same event already stored; no change"
            ),
            400: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Body is not a JSON object"),
            401: OpenApiResponse(
                response=ErrorEnvelopeSerializer,
                description="Missing, invalid, stale or replayed signature, or agent not active",
            ),
            409: OpenApiResponse(
                response=ErrorEnvelopeSerializer,
                description="Event id stored with different values, or the agent's computer is deleted",
            ),
            422: OpenApiResponse(
                response=ErrorEnvelopeSerializer, description="Unknown field, invalid value or limit exceeded"
            ),
            429: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Request rate exceeded"),
        },
        tags=["Agents"],
    )
    def post(self, request: Request) -> Response:
        if not isinstance(request.data, dict):
            return _error_response(status.HTTP_400_BAD_REQUEST, "invalid_request", "Send a JSON object.", request)
        serializer = AgentSessionLogReportSerializer(data=request.data)
        unknown = sorted(set(request.data) - set(serializer.fields))
        if unknown or not serializer.is_valid():
            return _error_response(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "validation_failed",
                "Invalid session log.",
                request,
                _validation_details(serializer, unknown),
            )
        identity = _signing_identity(request)
        values = serializer.validated_data
        try:
            with agent_write(identity):
                record = record_session_log(
                    RecordSessionLogInput(
                        equipment_id=identity.equipment_id,
                        agent_id=str(identity.agent_uid),
                        event_id=values["event_id"],
                        login_time=values["login_time"],
                        logout_time=values["logout_time"],
                        active_duration_seconds=values["active_duration_seconds"],
                        remote_user=values["remote_user"],
                        remote_ip=values.get("remote_ip"),
                        remote_host=values.get("remote_host"),
                        booking_code=values.get("booking_code"),
                        agent_version=values.get("agent_version", ""),
                    ),
                    actor=None,  # an agent report, not a user action
                )
        except SessionLogInvalid as error:
            # ERR-6: name the request field, not the stored column.
            wire = {"event_id": "event_key", "login_time": "login_at", "logout_time": "logout_at"}
            details = [{"field": wire.get(k, k), "message": str(v)} for k, v in (error.details or {}).items()]
            return _error_response(
                status.HTTP_422_UNPROCESSABLE_ENTITY, error.code, "Invalid session log.", request, details
            )
        except (SessionLogConflict, SessionLogEquipmentUnavailable) as error:
            return _error_response(status.HTTP_409_CONFLICT, error.code, error.message, request)
        return Response(
            {"data": AgentSessionLogDataSerializer(record).data},
            status=status.HTTP_201_CREATED if record.created else status.HTTP_200_OK,
        )


def _refusal_body(refusal: AgentBookingRefusal) -> dict:
    """The ``refusal`` object of a booking validate / check-in answer; booking times only when set."""
    body: dict = {"code": refusal.reason, "message": refusal.message}
    if refusal.starts_at is not None:
        body["starts_at"] = serializers.DateTimeField().to_representation(refusal.starts_at)
    if refusal.ends_at is not None:
        body["ends_at"] = serializers.DateTimeField().to_representation(refusal.ends_at)
    return body


class AgentBookingValidationAPIView(APIView):
    """Check a booking code before login (POST /agent/bookings/actions/validate). Read-only.

    Eligible only for an approved booking on the bench of the agent's own computer, inside its usable
    window. Otherwise ``is_eligible: false`` with a ``refusal`` naming why, so the agent can tell the
    user what to do. A code on another bench is only ``wrong_computer``, with no booking details.
    """

    authentication_classes = [AgentSignatureAuthentication]
    permission_classes = [IsAuthenticatedAgent]

    @extend_schema(
        operation_id="agent_validate_booking",
        summary="Check whether a booking code may be used to log in on this computer now",
        description=(
            "Requires the X-Agent-Id, X-Agent-Timestamp, X-Agent-Nonce and X-Agent-Signature headers "
            "(see the agentSignatureAuth security scheme). Does not check in or change the booking. "
            "A code that cannot be used returns is_eligible: false and a refusal with its reason code "
            "and a readable message; booking times are included only for a booking on this computer's "
            "bench."
        ),
        request=AgentBookingValidationRequestSerializer,
        responses={
            200: OpenApiResponse(response=AgentBookingValidationResponseSerializer, description="Eligibility"),
            400: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Body is not a JSON object"),
            401: OpenApiResponse(
                response=ErrorEnvelopeSerializer,
                description="Missing, invalid, stale or replayed signature, or agent not active",
            ),
            422: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Unknown field or invalid code"),
            429: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Request rate exceeded"),
        },
        tags=["Agents"],
    )
    def post(self, request: Request) -> Response:
        if not isinstance(request.data, dict):
            return _error_response(status.HTTP_400_BAD_REQUEST, "invalid_request", "Send a JSON object.", request)
        serializer = AgentBookingValidationRequestSerializer(data=request.data)
        unknown = sorted(set(request.data) - set(serializer.fields))
        if unknown or not serializer.is_valid():
            return _error_response(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "validation_failed",
                "Invalid booking validation request.",
                request,
                _validation_details(serializer, unknown),
            )
        identity = _signing_identity(request)
        login = check_agent_booking_login(
            CheckAgentBookingLoginInput(
                equipment_id=identity.equipment_id,
                booking_code=serializer.validated_data["booking_code"],
            )
        )
        if isinstance(login, AgentBookingRefusal):
            return Response(
                {"data": {"is_eligible": False, "refusal": _refusal_body(login)}}, status=status.HTTP_200_OK
            )
        data = {
            "is_eligible": True,
            "booking_code": login.booking_code,
            "starts_at": login.starts_at,
            "ends_at": login.ends_at,
            "booked_for": login.booked_for,
        }
        return Response({"data": AgentBookingValidationDataSerializer(data).data}, status=status.HTTP_200_OK)


class AgentBookingCheckInAPIView(APIView):
    """Check a user in with a booking code (POST /agent/bookings/actions/check-in).

    Same eligibility as validation. A reserved booking becomes in progress; checking in again on an
    in-progress booking succeeds without change. A failure is ``is_checked_in: false`` with a ``refusal``
    naming why, as in validation.
    """

    authentication_classes = [AgentSignatureAuthentication]
    permission_classes = [IsAuthenticatedAgent]

    @extend_schema(
        operation_id="agent_check_in_booking",
        summary="Check a user in with a booking code; the booking becomes in progress",
        description=(
            "Requires the X-Agent-Id, X-Agent-Timestamp, X-Agent-Nonce and X-Agent-Signature headers "
            "(see the agentSignatureAuth security scheme). Call when the user enters a booking code at "
            "login. Eligible only for an approved booking on this computer's bench, from its start until "
            "10 minutes later (reserved) or until it ends (in progress). Repeating a check-in is safe. "
            "A failure returns is_checked_in: false and a refusal with its reason code and message, "
            "as in validation."
        ),
        request=AgentBookingValidationRequestSerializer,
        responses={
            200: OpenApiResponse(response=AgentBookingCheckInResponseSerializer, description="Check-in result"),
            400: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Body is not a JSON object"),
            401: OpenApiResponse(
                response=ErrorEnvelopeSerializer,
                description="Missing, invalid, stale or replayed signature, or agent not active",
            ),
            422: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Unknown field or invalid code"),
            429: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Request rate exceeded"),
        },
        tags=["Agents"],
    )
    def post(self, request: Request) -> Response:
        if not isinstance(request.data, dict):
            return _error_response(status.HTTP_400_BAD_REQUEST, "invalid_request", "Send a JSON object.", request)
        serializer = AgentBookingValidationRequestSerializer(data=request.data)
        unknown = sorted(set(request.data) - set(serializer.fields))
        if unknown or not serializer.is_valid():
            return _error_response(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "validation_failed",
                "Invalid booking check-in request.",
                request,
                _validation_details(serializer, unknown),
            )
        identity = _signing_identity(request)
        with agent_write(identity):
            check_in = check_in_agent_booking(
                CheckInAgentBookingInput(
                    agent_uid=identity.agent_uid,
                    booking_code=serializer.validated_data["booking_code"],
                ),
                actor=None,  # an agent action, not a user action
            )
        if isinstance(check_in, AgentBookingRefusal):
            return Response(
                {"data": {"is_checked_in": False, "refusal": _refusal_body(check_in)}}, status=status.HTTP_200_OK
            )
        data = {
            "is_checked_in": True,
            "booking_code": check_in.booking_code,
            "starts_at": check_in.starts_at,
            "ends_at": check_in.ends_at,
            "booked_for": check_in.booked_for,
        }
        return Response({"data": AgentBookingCheckInDataSerializer(data).data}, status=status.HTTP_200_OK)


class AgentBookingCompleteAPIView(APIView):
    """End a booking at the user's request (POST /agent/bookings/actions/complete).

    Only an in-progress booking on the agent's own bench can be ended; ending it again succeeds
    without change. Bookings nobody ends are completed at their end time by the scheduled job.
    Every failure gets the same ``completed: false``.
    """

    authentication_classes = [AgentSignatureAuthentication]
    permission_classes = [IsAuthenticatedAgent]

    @extend_schema(
        operation_id="agent_complete_booking",
        summary="End a booking at the user's request; the booking becomes completed",
        description=(
            "Requires the X-Agent-Id, X-Agent-Timestamp, X-Agent-Nonce and X-Agent-Signature headers "
            "(see the agentSignatureAuth security scheme). Call only when the user chooses to end the "
            "booking, not at every logout. Only an approved, in-progress booking on this computer's bench "
            "can be ended; repeating the call is safe. The booked end time is not changed. Every failure "
            "returns completed: false with no other fields."
        ),
        request=AgentBookingValidationRequestSerializer,
        responses={
            200: OpenApiResponse(response=AgentBookingCompleteResponseSerializer, description="End result"),
            400: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Body is not a JSON object"),
            401: OpenApiResponse(
                response=ErrorEnvelopeSerializer,
                description="Missing, invalid, stale or replayed signature, or agent not active",
            ),
            422: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Unknown field or invalid code"),
            429: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Request rate exceeded"),
        },
        tags=["Agents"],
    )
    def post(self, request: Request) -> Response:
        if not isinstance(request.data, dict):
            return _error_response(status.HTTP_400_BAD_REQUEST, "invalid_request", "Send a JSON object.", request)
        serializer = AgentBookingValidationRequestSerializer(data=request.data)
        unknown = sorted(set(request.data) - set(serializer.fields))
        if unknown or not serializer.is_valid():
            return _error_response(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "validation_failed",
                "Invalid booking end request.",
                request,
                _validation_details(serializer, unknown),
            )
        identity = _signing_identity(request)
        with agent_write(identity):
            ended = complete_agent_booking(
                CompleteAgentBookingInput(
                    agent_uid=identity.agent_uid,
                    booking_code=serializer.validated_data["booking_code"],
                ),
                actor=None,  # an agent action on the user's request, not a user session
            )
        if ended is None:
            # A fixed body, not serialized: the same bytes for every failure, with no null fields.
            return Response({"data": {"is_completed": False}}, status=status.HTTP_200_OK)
        data = {
            "is_completed": True,
            "booking_code": ended.booking_code,
            "starts_at": ended.starts_at,
            "ends_at": ended.ends_at,
        }
        return Response({"data": AgentBookingCompleteDataSerializer(data).data}, status=status.HTTP_200_OK)


def _extension_refusal(request: Request, status_code: int, code: str, message: str, reason: str, limit) -> Response:
    detail = {
        "field": "ends_at",
        "code": reason,
        "message": message,
        "limit_at": serializers.DateTimeField().to_representation(limit) if limit is not None else None,
    }
    return _error_response(status_code, code, message, request, [detail])


class AgentBookingExtendAPIView(APIView):
    """Extend a running booking at the user's request (POST /agent/bookings/actions/extend).

    Only an approved in-progress booking on the agent's own bench can be extended, by at least
    10 minutes, up to 4 hours in total. Unknown or foreign bookings get ``extended: false``; a refused
    extension of the agent's own booking says why, so the agent can offer an alternative.
    """

    authentication_classes = [AgentSignatureAuthentication]
    permission_classes = [IsAuthenticatedAgent]

    @extend_schema(
        operation_id="agent_extend_booking",
        summary="Extend a running booking at the user's request",
        description=(
            "Requires the X-Agent-Id, X-Agent-Timestamp, X-Agent-Nonce and X-Agent-Signature headers "
            "(see the agentSignatureAuth security scheme). Only an approved, in-progress booking on this "
            "computer's bench can be extended: at least 10 minutes later than the current end, before the "
            "current end has passed, without overlapping the next booking, and at most 4 hours from the "
            "start (longer bookings need approval in the web app). Seconds are dropped. Repeating the "
            "same end time is safe. An unknown or foreign booking returns extended: false with no other "
            "fields."
        ),
        request=AgentBookingExtendRequestSerializer,
        responses={
            200: OpenApiResponse(response=AgentBookingExtendResponseSerializer, description="Extension result"),
            400: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Body is not a JSON object"),
            401: OpenApiResponse(
                response=ErrorEnvelopeSerializer,
                description="Missing, invalid, stale or replayed signature, or agent not active",
            ),
            409: OpenApiResponse(
                response=AgentBookingExtendErrorSerializer,
                description="bench_not_free: another booking starts at details[0].limit_at",
            ),
            422: OpenApiResponse(
                # DOC-4: one envelope; its details items are a refusal or a validation item.
                response=AgentBookingExtendErrorSerializer,
                description=(
                    "validation_failed: unknown field or invalid value (generic error envelope); "
                    "extension_not_allowed: details[0].code says why (already_ended, not_later, too_short, "
                    "needs_approval, bench_not_in_service, bench_unavailable) and details[0].limit_at gives the bound"
                ),
            ),
            429: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Request rate exceeded"),
        },
        tags=["Agents"],
    )
    def post(self, request: Request) -> Response:
        if not isinstance(request.data, dict):
            return _error_response(status.HTTP_400_BAD_REQUEST, "invalid_request", "Send a JSON object.", request)
        serializer = AgentBookingExtendRequestSerializer(data=request.data)
        unknown = sorted(set(request.data) - set(serializer.fields))
        if unknown or not serializer.is_valid():
            return _error_response(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "validation_failed",
                "Invalid booking extension request.",
                request,
                _validation_details(serializer, unknown),
            )
        identity = _signing_identity(request)
        try:
            with agent_write(identity):
                extended = extend_agent_booking(
                    ExtendAgentBookingInput(
                        agent_uid=identity.agent_uid,
                        booking_code=serializer.validated_data["booking_code"],
                        ends_at=serializer.validated_data["ends_at"],
                    ),
                    actor=None,  # an agent action on the user's request, not a user session
                )
        except AgentExtensionNotAllowed as error:
            details = error.details or {}
            return _extension_refusal(
                request,
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                error.code,
                error.message,
                details.get("reason", ""),
                details.get("limit"),
            )
        except AgentExtensionBenchNotFree as error:
            return _extension_refusal(
                request,
                status.HTTP_409_CONFLICT,
                error.code,
                error.message,
                error.code,
                (error.details or {}).get("available_until"),
            )
        if extended is None:
            # A fixed body, not serialized: the same bytes for every failure, with no null fields.
            return Response({"data": {"is_extended": False}}, status=status.HTTP_200_OK)
        data = {
            "is_extended": True,
            "booking_code": extended.booking_code,
            "starts_at": extended.starts_at,
            "ends_at": extended.ends_at,
        }
        return Response({"data": AgentBookingExtendDataSerializer(data).data}, status=status.HTTP_200_OK)


class AgentUserAccessAPIView(APIView):
    """Tell the agent whether the person signing in is a lab operator (POST /agent/users/actions/check-access).

    Read-only. The agent enables its operator-only screens from this answer instead of a local list, so
    role changes in Lab Mango reach every computer. It is a display gate on the computer only: every
    backend action still checks the person's own permissions.
    """

    authentication_classes = [AgentSignatureAuthentication]
    permission_classes = [IsAuthenticatedAgent]

    @extend_schema(
        operation_id="agent_check_user_access",
        summary="Whether a person signing in on this computer is a lab operator",
        description=(
            "Requires the X-Agent-Id, X-Agent-Timestamp, X-Agent-Nonce and X-Agent-Signature headers "
            "(see the agentSignatureAuth security scheme). Matches the username case-insensitively. "
            "An unknown username returns is_known: false; a deactivated account returns is_active: false; "
            "both return is_lab_operator: false."
        ),
        request=AgentUserAccessRequestSerializer,
        responses={
            200: OpenApiResponse(response=AgentUserAccessResponseSerializer, description="Access summary"),
            400: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Body is not a JSON object"),
            401: OpenApiResponse(
                response=ErrorEnvelopeSerializer,
                description="Missing, invalid, stale or replayed signature, or agent not active",
            ),
            422: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Unknown field or invalid username"),
            429: OpenApiResponse(response=ErrorEnvelopeSerializer, description="Request rate exceeded"),
        },
        tags=["Agents"],
    )
    def post(self, request: Request) -> Response:
        if not isinstance(request.data, dict):
            return _error_response(status.HTTP_400_BAD_REQUEST, "invalid_request", "Send a JSON object.", request)
        serializer = AgentUserAccessRequestSerializer(data=request.data)
        unknown = sorted(set(request.data) - set(serializer.fields))
        if unknown or not serializer.is_valid():
            return _error_response(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "validation_failed",
                "Invalid user access request.",
                request,
                _validation_details(serializer, unknown),
            )
        access = lab_access_for_username(serializer.validated_data["username"])
        data = {
            "username": access.username,
            "is_known": access.is_known,
            "is_active": access.is_active,
            "is_lab_operator": access.is_lab_operator,
        }
        return Response({"data": AgentUserAccessDataSerializer(data).data}, status=status.HTTP_200_OK)


class AgentInfoAPIView(APIView):
    """Discover agent capabilities and backend metadata (GET /agent/info)."""

    permission_classes = [AllowAny]

    @extend_schema(
        operation_id="get_agent_info",
        summary="Discover agent API capabilities and server identity",
        responses={
            200: OpenApiResponse(response=AgentInfoResponseSerializer, description="Server agent metadata"),
            401: OpenApiResponse(
                response=ErrorEnvelopeSerializer, description="Supplied bearer credentials are invalid"
            ),
            429: OpenApiResponse(
                response=ErrorEnvelopeSerializer, description="Anonymous or user request rate exceeded"
            ),
        },
        tags=["Agents"],
    )
    def get(self, request: Request) -> Response:
        backend_id = getattr(settings, "BACKEND_ID", "workspace_a")
        return Response(
            {
                "data": {
                    "backend_key": backend_id,
                    "server_time": timezone.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "capabilities": [
                        "enrollment",
                        "heartbeat",
                        "reporting",
                        "computing_profile",
                        "activity",
                        "storage_quotas",
                        "device_observations",
                        "request_signature_v1",
                        "session_logs",
                        "booking_validation",
                        "booking_check_in",
                        "booking_complete",
                        "booking_extend",
                        "license_checks",
                        "booking_refusal_reasons",
                        "user_access",
                        "app_key",
                        *(["commands_v1", "software_v1"] if commands_enabled() else []),
                    ],
                    "endpoints": {
                        "enrollments": reverse("agent-enrollment"),
                        "heartbeat": reverse("agent-heartbeat"),
                        "computing_profile": reverse("agent-equipment-computing-profile"),
                        "activity": reverse("agent-equipment-activity"),
                        "storage_quotas": reverse("agent-storage-quotas"),
                        "monitoring_policy": reverse("agent-monitoring-policy"),
                        "device_observations": reverse("agent-device-observations"),
                        "session_logs": reverse("agent-session-logs"),
                        "booking_validation": reverse("agent-booking-validation"),
                        "booking_check_in": reverse("agent-booking-check-in"),
                        "booking_complete": reverse("agent-booking-complete"),
                        "booking_extend": reverse("agent-booking-extend"),
                        "license_checks": reverse("agent-license-checks"),
                        "user_access": reverse("agent-user-access"),
                        "app_key": reverse("agent-app-key"),
                        **(_command_endpoints() if commands_enabled() else {}),
                    },
                }
            },
            status=status.HTTP_200_OK,
        )
