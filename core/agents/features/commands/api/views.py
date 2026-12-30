"""Agent commands, HTTP mapping only: each handler calls one command or selector.

Operators (``agent.manage``, owner decision D1) queue, read and cancel commands. Agents claim their signed commands
and report progress through signed requests; an agent only ever sees its own commands.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from drf_api_contracts import OperationContract, ResponseContract
from drf_spectacular.utils import OpenApiParameter

from core.agents.api.authentication import AgentSignatureAuthentication, IsAgentService
from core.common.api.api_views import AppListAPIView
from core.common.api.command_views import CommandAPIView
from core.common.api.operations import operation
from core.common.api.pagination import PageNumberQuerySerializer
from core.users.public import LabsAccessPolicy, LabsPermission

from .. import application as commands
from .. import queries
from ..contracts import CommandReportInput, QueueCommandInput
from .serializers import (
    AgentCommandCreateSerializer,
    AgentCommandEnvelopeSerializer,
    AgentCommandKeySerializer,
    AgentCommandReportResultSerializer,
    AgentCommandReportSerializer,
    AgentCommandSerializer,
    AgentCommandSummarySerializer,
    CommandOverviewSerializer,
    CommandQuerySerializer,
    PackageAccessSerializer,
)

AGENT_COMMAND_ACCESS = LabsAccessPolicy.of(
    "AgentCommandAccess", read=LabsPermission.AGENT_MANAGE, write=LabsPermission.AGENT_MANAGE
)


LOCATION_HEADER = OpenApiParameter(
    "Location",
    str,
    OpenApiParameter.HEADER,
    response=[201],
    description="URL of the created command (HTTP-4).",
)


def _without_query(name: str, payload: Any, *, many: bool = False, **problems: ResponseContract) -> OperationContract:
    """An operation with no body and no query parameters: any query key is refused with 400 (QRY-1)."""
    success = ResponseContract.success(name, payload, many=many)
    return OperationContract(
        success=success,
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
        **problems,
    )


class _OperatorView(CommandAPIView):
    permission_classes = [AGENT_COMMAND_ACCESS]
    schema_tags = ("Agents",)


class AgentCommandListCreateAPIView(AppListAPIView, _OperatorView):
    get_contract = operation(
        "AgentCommandList", AgentCommandSummarySerializer, query=PageNumberQuerySerializer, many=True, forbidden=True
    )
    post_contract = operation(
        "AgentCommandCreate",
        AgentCommandSerializer,
        request=AgentCommandCreateSerializer,
        created=True,
        forbidden=True,
        idempotency="required",
        parameters=[LOCATION_HEADER],
    )

    def handle_get(self, request, agent_id: int, **kwargs):
        _, error = self.validate_query()
        return error or self._execute(lambda: queries.list_agent_commands(agent_id=agent_id))

    def handle_post(self, request, agent_id: int, **kwargs):
        return self.idempotent(lambda: self._queue(agent_id), authorize=lambda: queries.require_agent(agent_id))

    def _queue(self, agent_id: int):
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        params = data.get("params") or {}
        command = QueueCommandInput(
            agent_id=agent_id,
            action=data["action"],
            delay_seconds=params.get("delay_seconds"),
            notify_message=params.get("notify_message"),
            lines=params.get("lines"),
            shell=params.get("shell"),
            command_line=params.get("command_line"),
            timeout_seconds=params.get("timeout_seconds"),
            package_name=params.get("package_name"),
            version=params.get("version"),
            ttl_seconds=data["ttl_seconds"],
            override_active_session=data["override_active_session"],
            reason=data["reason"],
        )
        return self._execute(lambda: commands.queue_command(command, actor=self.acting_user))


class CommandListAPIView(AppListAPIView, _OperatorView):
    """Commands of all agents, newest first. The software jobs page filters it by action."""

    get_contract = operation(
        "AgentCommandOverviewList", CommandOverviewSerializer, query=CommandQuerySerializer, many=True, forbidden=True
    )

    def handle_get(self, request, **kwargs):
        query, error = self.validate_query()
        if error is not None:
            return error
        assert query is not None
        return self._execute(
            lambda: queries.list_commands(
                actions=query.get("action", ()), statuses=query.get("status", ()), agent_id=query.get("agent_id")
            )
        )


class AgentCommandDetailAPIView(_OperatorView):
    get_contract = _without_query("AgentCommandDetail", AgentCommandSerializer)

    def handle_get(self, request, agent_id: int, command_id: UUID, **kwargs):
        _, error = self.validate_query()
        return error or self._execute(lambda: queries.get_agent_command(agent_id=agent_id, command_id=command_id))


class AgentCommandCancelAPIView(_OperatorView):
    post_contract = _without_query("AgentCommandCancel", AgentCommandSerializer)

    def handle_post(self, request, agent_id: int, command_id: UUID, **kwargs):
        _, error = self.validate_query()
        return error or self._execute(
            lambda: commands.cancel_command(agent_id=agent_id, command_id=command_id, actor=self.acting_user),
            project=lambda command: queries.get_agent_command(agent_id=agent_id, command_id=command.pk),
        )


class _AgentView(CommandAPIView):
    authentication_classes = [AgentSignatureAuthentication]
    permission_classes = [IsAgentService]
    schema_tags = ("Agents",)

    @property
    def identity(self):
        return self.request.user.identity


class AgentCommandClaimAPIView(_AgentView):
    """Claim this agent's signed, unexpired commands (POST /agent/commands/actions/claim).

    A queued command becomes dispatched for a 120-second lease; claiming again within the lease returns the same
    envelope. Verify each envelope against a pinned key, then report ``acked`` and wait for it to be accepted
    before acting.
    """

    post_contract = _without_query("AgentCommandClaim", AgentCommandEnvelopeSerializer, many=True)

    def handle_post(self, request, **kwargs):
        _, error = self.validate_query()
        return error or self._execute(lambda: commands.dispatch_pending_commands(self.identity))


class AgentCommandReportAPIView(_AgentView):
    """Report progress on one of this agent's commands. Repeating the current status is a no-op."""

    post_contract = operation(
        "AgentCommandReport",
        AgentCommandReportResultSerializer,
        request=AgentCommandReportSerializer,
        forbidden=True,
        idempotency="optional",
    )

    def handle_post(self, request, command_id: UUID, **kwargs):
        return self.idempotent(lambda: self._report(command_id))

    def _report(self, command_id: UUID):
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        report = CommandReportInput(
            command_id=command_id,
            status=data["status"],
            boot_time=data.get("boot_time"),
            result_code=data["result_code"],
            detail=data["detail"],
            result=data.get("result"),
        )
        return self._execute(lambda: commands.report_command(self.identity, report))


class PackageAccessAPIView(_AgentView):
    """Addresses and repository credential for an installation this agent has acknowledged and not finished.

    Any other command is ``404`` or ``409``. The answer is never cached, stored or logged.
    """

    post_contract = _without_query(
        "AgentPackageAccess", PackageAccessSerializer, unavailable=ResponseContract.problem(503)
    )

    def handle_post(self, request, command_id: UUID, **kwargs):
        _, error = self.validate_query()
        response = error or self._execute(lambda: commands.authorize_package_download(self.identity, command_id))
        response["Cache-Control"] = "no-store"
        return response


class AgentCommandKeysAPIView(_AgentView):
    """Public keys that sign this backend's commands. Pin them only over a verified TLS connection."""

    get_contract = _without_query("AgentCommandKeys", AgentCommandKeySerializer, many=True)

    def handle_get(self, request, **kwargs):
        _, error = self.validate_query()
        return error or self._execute(queries.command_verify_keys)
