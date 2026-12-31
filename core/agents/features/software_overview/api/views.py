"""The software overview, HTTP mapping only. Lab operators (``agent.manage``), users only, never an API key."""

from __future__ import annotations

from drf_api_contracts import OperationContract, ResponseContract

from core.common.api.command_views import CommandAPIView
from core.users.public import LabsAccessPolicy, LabsPermission

from .. import queries
from .serializers import SoftwareOverviewSerializer

SOFTWARE_OVERVIEW_ACCESS = LabsAccessPolicy.of(
    "SoftwareOverviewAccess", read=LabsPermission.AGENT_MANAGE, write=LabsPermission.AGENT_MANAGE
)


class SoftwareOverviewAPIView(CommandAPIView):
    """What all lab computers have, how much of it is out of date, and what needs somebody."""

    permission_classes = [SOFTWARE_OVERVIEW_ACCESS]
    schema_tags = ("Agents",)
    get_contract = OperationContract(
        success=ResponseContract.success("SoftwareOverviewDetail", SoftwareOverviewSerializer),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
    )

    def handle_get(self, request, **kwargs):
        _, error = self.validate_query()
        return error or self._execute(queries.get_software_overview)
