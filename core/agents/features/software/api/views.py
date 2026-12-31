"""Software, HTTP mapping only: the repository's packages, what a computer has, and the agent's report.

Installing and removing are agent commands (``install_software``, ``remove_software``), so there is no write route for
operators here. Reading needs ``agent.manage``, as the commands do: lab operators, users only, never an API key.
"""

from __future__ import annotations

from typing import Any

from drf_api_contracts import OperationContract, ResponseContract

from core.agents.api.authentication import IsAgentService
from core.agents.api.observation_authentication import ObservationSignatureAuthentication
from core.common.api.api_views import AppListAPIView
from core.common.api.command_views import CommandAPIView
from core.common.api.operations import operation
from core.users.public import LabsAccessPolicy, LabsPermission

from .. import application, queries
from ..contracts import RecordAgentSoftwareInput, ReportedPackage
from .serializers import (
    AgentSoftwareReportResultSerializer,
    AgentSoftwareReportSerializer,
    AgentSoftwareSerializer,
    ComparedPackageSerializer,
    SoftwareCatalogStatusSerializer,
    SoftwareComputerQuerySerializer,
    SoftwareComputerSerializer,
    SoftwarePackageQuerySerializer,
    SoftwarePackageSerializer,
)

SOFTWARE_ACCESS = LabsAccessPolicy.of(
    "SoftwareAccess", read=LabsPermission.AGENT_MANAGE, write=LabsPermission.AGENT_MANAGE
)


def _read(name: str, payload: Any) -> OperationContract:
    """A read with no query parameters: any query key is refused with 400 (QRY-1)."""
    return OperationContract(
        success=ResponseContract.success(name, payload),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
    )


class _OperatorView(CommandAPIView):
    permission_classes = [SOFTWARE_ACCESS]
    schema_tags = ("Agents",)


class SoftwarePackageListAPIView(AppListAPIView, _OperatorView):
    """Packages in the repository that can be installed, by name, optionally compared with some computers."""

    get_contract = operation(
        "SoftwarePackageList",
        ComparedPackageSerializer,
        query=SoftwarePackageQuerySerializer,
        many=True,
        forbidden=True,
    )

    def handle_get(self, request, **kwargs):
        query, error = self.validate_query()
        if error is not None:
            return error
        assert query is not None
        return self._execute(
            lambda: queries.compare_software_packages(
                agent_ids=query.get("agent_ids", ()),
                presence=query.get("presence", ""),
                search=query.get("search", ""),
            )
        )


class SoftwareComputerListAPIView(AppListAPIView, _OperatorView):
    """Computers with an active agent, by name, and whether software can be installed on them."""

    get_contract = operation(
        "SoftwareComputerList",
        SoftwareComputerSerializer,
        query=SoftwareComputerQuerySerializer,
        many=True,
        forbidden=True,
    )

    def handle_get(self, request, **kwargs):
        query, error = self.validate_query()
        if error is not None:
            return error
        assert query is not None
        return self._execute(
            lambda: queries.compare_software_computers(
                agent_ids=query.get("agent_ids", ()),
                search=query.get("search", ""),
                availability=query.get("availability", ""),
                package_ids=query.get("package_ids", ()),
                is_outdated=query.get("is_outdated"),
            )
        )


class SoftwareCatalogAPIView(_OperatorView):
    """How fresh the package list is, and why the last read of the repository failed."""

    get_contract = _read("SoftwareCatalogDetail", SoftwareCatalogStatusSerializer)

    def handle_get(self, request, **kwargs):
        _, error = self.validate_query()
        return error or self._execute(queries.catalog_status)


class SoftwarePackageDetailAPIView(_OperatorView):
    """One package with the versions that can be installed, newest first."""

    get_contract = _read("SoftwarePackageDetail", SoftwarePackageSerializer)

    def handle_get(self, request, pk: int, **kwargs):
        _, error = self.validate_query()
        return error or self._execute(lambda: queries.get_software_package(pk))


class AgentSoftwareAPIView(_OperatorView):
    """What the agent last said is installed on its computer, compared with the repository."""

    get_contract = _read("AgentSoftwareDetail", AgentSoftwareSerializer)

    def handle_get(self, request, agent_id: int, **kwargs):
        _, error = self.validate_query()
        return error or self._execute(lambda: queries.get_agent_software(agent_id))


class AgentSoftwareReportAPIView(CommandAPIView):
    """Report the complete list of installed Chocolatey packages (PUT /agent/software).

    Each report replaces the one before it. Only the enrolled key may send it: every user of the computer can read
    the desktop app's key.
    """

    authentication_classes = [ObservationSignatureAuthentication]
    permission_classes = [IsAgentService]
    schema_tags = ("Agents",)
    put_contract = operation(
        "AgentSoftwareReport",
        AgentSoftwareReportResultSerializer,
        request=AgentSoftwareReportSerializer,
        forbidden=True,
    )

    def handle_put(self, request, **kwargs):
        serializer, error = self.validate_request()
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        report = RecordAgentSoftwareInput(
            packages=tuple(ReportedPackage(item["name"], item["version"]) for item in data["packages"]),
            chocolatey_version=data["chocolatey_version"],
            not_ready_reason=data["not_ready_reason"],
        )
        return self._execute(lambda: application.record_agent_software(request.user.identity, report))
