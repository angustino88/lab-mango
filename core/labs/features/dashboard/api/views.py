"""HTTP API views for the laboratory dashboard feature domain."""

from __future__ import annotations

import re

from django.http import HttpResponse
from django.utils.http import content_disposition_header
from drf_api_contracts import OperationContract, ResponseContract
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view
from rest_framework.request import Request
from rest_framework.response import Response

from core.common.api.api_views import AppListAPIView
from core.common.api.pagination import PageNumberQuerySerializer
from core.labs.features.base import DASHBOARD_ACCESS, FeatureAPIView
from core.labs.features.equipment.public import rdp_file_content

from ..exceptions import DashboardResourceNotFound
from ..queries import (
    get_building_overview,
    get_dashboard_bench_detail,
    get_dashboard_computer_profile,
    get_dashboard_summary,
    list_building_overviews,
    list_dashboard_benches,
    list_dashboard_rooms,
)
from .serializers import (
    DashboardBenchDetailSerializer,
    DashboardBenchSerializer,
    DashboardBuildingDetailSerializer,
    DashboardBuildingSerializer,
    DashboardOperationalSummarySerializer,
    DashboardQueryFilterSerializer,
    DashboardRoomSerializer,
)


class DashboardOverviewAPIView(FeatureAPIView, AppListAPIView):
    """Operational dashboard bench listing with real-time telemetry and schedule data."""
    permission_classes = DASHBOARD_ACCESS

    schema_tags = ("Dashboard",)
    get_contract = OperationContract(
        query=DashboardQueryFilterSerializer,
        success=ResponseContract.paginated("DashboardBenchList", DashboardBenchSerializer),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        query_data, error = self.validate_query()
        if error is not None:
            return error

        filters = {
            k: v
            for k, v in (query_data or {}).items()
            if k not in ("page", "page_size") and v is not None
        }
        queryset = list_dashboard_benches(actor=request.user, **filters)
        return self.list_response_sync(queryset)


class DashboardRoomListAPIView(FeatureAPIView, AppListAPIView):
    """Rooms with their building and floor, for navigating the interactive dashboard."""

    permission_classes = DASHBOARD_ACCESS
    schema_tags = ("Dashboard",)
    get_contract = OperationContract(
        query=PageNumberQuerySerializer,
        success=ResponseContract.paginated("DashboardRoomList", DashboardRoomSerializer),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self.list_response_sync(list_dashboard_rooms())


class DashboardBuildingListAPIView(FeatureAPIView, AppListAPIView):
    """Buildings for the site map, each with the condition and capacity of its rooms together."""

    permission_classes = DASHBOARD_ACCESS
    schema_tags = ("Dashboard",)
    get_contract = OperationContract(
        query=PageNumberQuerySerializer,
        success=ResponseContract.paginated("DashboardBuildingList", DashboardBuildingSerializer),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self.list_response_sync(list_building_overviews())


class DashboardBuildingDetailAPIView(FeatureAPIView):
    """One building with its floors and rooms."""

    permission_classes = DASHBOARD_ACCESS
    schema_tags = ("Dashboard",)
    get_contract = OperationContract(
        success=ResponseContract.success("DashboardBuildingDetailData", DashboardBuildingDetailSerializer),
        not_found=ResponseContract.not_found(),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, building_id: int, *args, **kwargs) -> Response:
        return self.respond(get_building_overview(building_id=building_id))


class DashboardSummaryAPIView(FeatureAPIView):
    """Operational dashboard summary metrics and status distributions."""
    permission_classes = DASHBOARD_ACCESS

    schema_tags = ("Dashboard",)
    get_contract = OperationContract(
        success=ResponseContract.success(
            "DashboardOperationalSummaryData",
            DashboardOperationalSummarySerializer,
        ),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        data = get_dashboard_summary(actor=request.user)
        return self.respond_data(data)


class DashboardBenchDetailAPIView(FeatureAPIView):
    """Detailed operational view of an individual laboratory bench."""
    permission_classes = DASHBOARD_ACCESS

    schema_tags = ("Dashboard",)
    get_contract = OperationContract(
        success=ResponseContract.success(
            "DashboardBenchDetailData",
            DashboardBenchDetailSerializer,
        ),
        not_found=ResponseContract.not_found(),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, bench_id: int, *args, **kwargs) -> Response:
        return self.respond(get_dashboard_bench_detail(bench_id=bench_id, actor=request.user))


RDP_CONTENT_TYPE = "application/x-rdp"
# Characters Windows refuses in a file name; a SKU may hold any of them.
_UNSAFE_IN_FILENAME = re.compile(r'[\x00-\x1f<>:"/\\|?*;]')


@extend_schema_view(
    get=extend_schema(
        responses={
            (200, RDP_CONTENT_TYPE): OpenApiResponse(
                response=OpenApiTypes.BINARY, description="The .rdp file, as an attachment"
            ),
            400: ResponseContract.bad_request().schema,
            404: ResponseContract.not_found().schema,
        },
    ),
)
class DashboardComputerRdpFileAPIView(FeatureAPIView):
    """Download the remote desktop (.rdp) file of a computer on the dashboard.

    The file is built from the computer's current host name (its SKU without one) and technical user. It holds
    no password.
    """

    permission_classes = DASHBOARD_ACCESS

    schema_tags = ("Dashboard",)
    get_contract = OperationContract(
        success=ResponseContract.documented(200, OpenApiTypes.BINARY),
        not_found=ResponseContract.not_found(),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, equipment_id: int, *args, **kwargs) -> Response | HttpResponse:
        _, error = self.validate_query()
        if error is not None:
            return error
        profile = get_dashboard_computer_profile(equipment_id=equipment_id)
        # Built here rather than read from storage, where a file may be missing (uploads lost by an old deployment).
        content = rdp_file_content(profile)
        if content is None:
            raise DashboardResourceNotFound(f"Computer with ID {equipment_id} has neither host name nor SKU.")
        filename = _UNSAFE_IN_FILENAME.sub("_", f"{profile.equipment.sku or profile.pk}.rdp")
        return HttpResponse(
            content,
            content_type=RDP_CONTENT_TYPE,
            headers={
                "Content-Disposition": content_disposition_header(as_attachment=True, filename=filename),
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )


__all__ = (
    "DashboardBenchDetailAPIView",
    "DashboardBuildingDetailAPIView",
    "DashboardBuildingListAPIView",
    "DashboardComputerRdpFileAPIView",
    "DashboardOverviewAPIView",
    "DashboardSummaryAPIView",
)
