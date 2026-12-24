"""Utilization over a date range: bench efficiency, projects, users and timeframes."""

from typing import ClassVar

from drf_api_contracts import OperationContract, ResponseContract
from rest_framework.request import Request
from rest_framework.response import Response

from core.labs.features.base.common import FeatureAPIView

from ...public import (
    get_bench_efficiency_rankings,
    get_project_utilization,
    get_timeframe_utilization,
    get_user_booking_compliance,
    get_user_utilization,
)
from .serializers import (
    DateRangeAnalysisQuerySerializer,
    LabEfficiencyQuerySerializer,
    LabEfficiencySerializer,
    LabUsageTimeframeSerializer,
    ProjectUsageSerializer,
    TimeframeQuerySerializer,
    UserBookingEfficiencySerializer,
    UserLabUsageSerializer,
)


class _DateRangeAPIView(FeatureAPIView):
    schema_tags = ("Analytics",)
    default_top: ClassVar[int | None] = 5
    ranked: ClassVar[bool] = True

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        assert query is not None
        window = {"window_start": query["ends_at_gte"], "window_end": query["starts_at_lt"]}
        if not self.ranked:
            return self.respond_data(self.query(**window))
        return self.respond_data(
            self.query(**window, sort_order=query["order"], top_n=query.get("top", self.default_top))
        )


class LabEfficiencyAPIView(_DateRangeAPIView):
    """Bench utilization: the share of the official working hours in the window that each bench was in use."""

    default_top = None
    query = staticmethod(get_bench_efficiency_rankings)
    get_contract = OperationContract(
        query=LabEfficiencyQuerySerializer,
        success=ResponseContract.success("LabEfficiency", LabEfficiencySerializer, many=True),
        bad_request=ResponseContract.bad_request(),
    )


class ProjectUsageAPIView(_DateRangeAPIView):
    """Aggregate duration and booking consumption grouped by project."""

    query = staticmethod(get_project_utilization)
    get_contract = OperationContract(
        query=DateRangeAnalysisQuerySerializer,
        success=ResponseContract.success("ProjectUsage", ProjectUsageSerializer, many=True),
        bad_request=ResponseContract.bad_request(),
    )


class UserLabUsageAPIView(_DateRangeAPIView):
    """Existing session usage report."""

    query = staticmethod(get_user_utilization)
    get_contract = OperationContract(
        query=DateRangeAnalysisQuerySerializer,
        success=ResponseContract.success("UserLabUsage", UserLabUsageSerializer, many=True),
        bad_request=ResponseContract.bad_request(),
    )


class UserBookingEfficiencyAPIView(_DateRangeAPIView):
    """Existing booking-duration report."""

    query = staticmethod(get_user_booking_compliance)
    get_contract = OperationContract(
        query=DateRangeAnalysisQuerySerializer,
        success=ResponseContract.success("UserBookingEfficiency", UserBookingEfficiencySerializer, many=True),
        bad_request=ResponseContract.bad_request(),
    )


class LabUsageTimeframeAPIView(_DateRangeAPIView):
    """Aggregate utilization partitioned across 12 daily 2-hour interval buckets."""

    ranked = False
    query = staticmethod(get_timeframe_utilization)
    get_contract = OperationContract(
        query=TimeframeQuerySerializer,
        success=ResponseContract.success("LabUsageTimeframe", LabUsageTimeframeSerializer, many=True),
        bad_request=ResponseContract.bad_request(),
    )

