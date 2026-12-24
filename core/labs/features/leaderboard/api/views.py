"""HTTP API views for the leaderboard and operational dashboard feature domain."""
from __future__ import annotations

from datetime import timedelta

from django.utils import timezone
from drf_api_contracts import OperationContract, ResponseContract
from rest_framework.exceptions import ValidationError as DRFValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from core.common.api.permissions import HasAPIKeyAccess
from core.common.domain.errors import InvalidQuery
from core.labs.features.base import LEADERBOARD_ACCESS, FeatureAPIView
from core.users.public import LabsPermission, has_permission

from ..helpers import parse_date_range
from ..public import (
    AssessmentAccessDenied,
    compute_leaderboard_lab,
    compute_leaderboard_persona,
    get_all_time_window,
    get_bench_assessment,
    get_dashboard_labs,
    get_dashboard_summary,
    get_lab_profile,
    get_lab_weekly_usage,
    get_user_assessment,
    get_user_profile,
    get_user_weekly_usage,
)
from .serializers import (
    AssessmentSerializer,
    DashboardPaginatedResponseSerializer,
    DashboardSummaryDataSerializer,
    DashboardUnpaginatedResponseSerializer,
    LabProfileSerializer,
    LeaderboardDateRangeQuerySerializer,
    LeaderboardExportQuerySerializer,
    LeaderboardLabSerializer,
    LeaderboardPersonaSerializer,
    UserProfileSerializer,
    WeeklyUsageSlotSerializer,
)


def _date_window(query) -> tuple:
    """The window ``[date_gte, date_lt)`` from the validated query (default: the last 30 days), or all time.

    ``validate_query`` has already allowlisted the keys and parsed the bounds (QRY-1, QRY-3); only the span limit is
    checked here, as a 400 ``invalid_query`` on the bound that breaks it.
    """
    if query.get("all_time"):
        return get_all_time_window()
    try:
        return parse_date_range(query.get("date_gte"), query.get("date_lt"), timezone.now() - timedelta(days=30))
    except DRFValidationError as error:
        details = error.detail if isinstance(error.detail, dict) else {"date_lt": error.detail}
        raise InvalidQuery("Invalid date window.", code="invalid_query", details=details) from error


class LeaderboardPersonaAPIView(FeatureAPIView):
    """User performance rankings and operational metrics."""
    permission_classes = LEADERBOARD_ACCESS

    schema_tags = ("Leaderboard",)
    get_contract = OperationContract(
        query=LeaderboardDateRangeQuerySerializer,
        success=ResponseContract.success("LeaderboardPersona", LeaderboardPersonaSerializer, many=True),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        window_start, window_end = _date_window(query)
        data = compute_leaderboard_persona(window_start, window_end)
        return self.respond(data)


class LeaderboardLabAPIView(FeatureAPIView):
    """Laboratory and bench utilization rankings."""
    permission_classes = LEADERBOARD_ACCESS

    schema_tags = ("Leaderboard",)
    get_contract = OperationContract(
        query=LeaderboardDateRangeQuerySerializer,
        success=ResponseContract.success("LeaderboardLab", LeaderboardLabSerializer, many=True),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        window_start, window_end = _date_window(query)
        data = compute_leaderboard_lab(window_start, window_end)
        return self.respond(data)


class LeaderboardExportAPIView(FeatureAPIView):
    """Export leaderboard performance data."""
    permission_classes = LEADERBOARD_ACCESS

    schema_tags = ("Leaderboard",)
    get_contract = OperationContract(
        query=LeaderboardExportQuerySerializer,
        success=ResponseContract.success("LeaderboardExport", LeaderboardPersonaSerializer, many=True),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        window_start, window_end = _date_window(query)
        export_type = query["type"]
        # Serialize with the row type's own serializer so the wire keys match the schema (NAM-3).
        if export_type == "lab":
            rows = LeaderboardLabSerializer(compute_leaderboard_lab(window_start, window_end), many=True).data
        else:
            rows = LeaderboardPersonaSerializer(compute_leaderboard_persona(window_start, window_end), many=True).data
        return Response({"data": rows})


class LabProfileAPIView(FeatureAPIView):
    """Retrieve laboratory bench performance profile."""
    permission_classes = LEADERBOARD_ACCESS

    schema_tags = ("Leaderboard",)
    get_contract = OperationContract(
        query=LeaderboardDateRangeQuerySerializer,
        success=ResponseContract.success("LabProfile", LabProfileSerializer),
        not_found=ResponseContract.not_found(),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, pk: int, *args, **kwargs) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        window_start, window_end = _date_window(query)
        return self.respond_data(get_lab_profile(pk, window_start, window_end))


class LabWeeklyUsageHeatmapAPIView(FeatureAPIView):
    """Session minutes on a bench per weekday and hour over the date range (default: last 30 days)."""
    permission_classes = LEADERBOARD_ACCESS

    schema_tags = ("Leaderboard",)
    get_contract = OperationContract(
        query=LeaderboardDateRangeQuerySerializer,
        success=ResponseContract.success("LabWeeklyUsage", WeeklyUsageSlotSerializer, many=True),
        not_found=ResponseContract.not_found(),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, pk: int, *args, **kwargs) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        window_start, window_end = _date_window(query)
        return self.respond_data(get_lab_weekly_usage(pk, window_start, window_end))


class UserProfileAPIView(FeatureAPIView):
    """User profile ranking and session summary."""
    permission_classes = LEADERBOARD_ACCESS

    schema_tags = ("Leaderboard",)
    get_contract = OperationContract(
        query=LeaderboardDateRangeQuerySerializer,
        success=ResponseContract.success("UserProfile", UserProfileSerializer),
        not_found=ResponseContract.not_found(),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, pk: int, *args, **kwargs) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        window_start, window_end = _date_window(query)
        return self.respond_data(get_user_profile(pk, window_start, window_end))


class UserWeeklyUsageHeatmapAPIView(FeatureAPIView):
    """Session minutes of a user per weekday and hour over the date range (default: last 30 days)."""
    permission_classes = LEADERBOARD_ACCESS

    schema_tags = ("Leaderboard",)
    get_contract = OperationContract(
        query=LeaderboardDateRangeQuerySerializer,
        success=ResponseContract.success("UserWeeklyUsage", WeeklyUsageSlotSerializer, many=True),
        not_found=ResponseContract.not_found(),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, pk: int, *args, **kwargs) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        window_start, window_end = _date_window(query)
        return self.respond_data(get_user_weekly_usage(pk, window_start, window_end))


def _may_read_any_assessment(request: Request, view) -> bool:
    """Holders of ``assessment.read_any`` (lab operators) and API keys read every assessment."""
    return has_permission(request.user, LabsPermission.ASSESSMENT_READ_ANY) or HasAPIKeyAccess().has_permission(
        request, view
    )


class UserAssessmentAPIView(FeatureAPIView):
    """KPI assessment of one user: scorecard, rating, strengths, development areas and trend.

    Holders of ``assessment.read_any`` (lab operators) read anyone's; a Lab Member reads only their own. The route
    follows the leaderboard policy (lab members read); the subject is checked per request.
    """

    permission_classes = LEADERBOARD_ACCESS
    schema_tags = ("Leaderboard",)
    get_contract = OperationContract(
        query=LeaderboardDateRangeQuerySerializer,
        success=ResponseContract.success("UserAssessment", AssessmentSerializer),
        not_found=ResponseContract.not_found(),
        forbidden=ResponseContract.forbidden(),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, pk: int, *args, **kwargs) -> Response:
        if not _may_read_any_assessment(request, self) and pk != getattr(request.user, "pk", None):
            raise AssessmentAccessDenied("You can see your own assessment only.")
        query, error = self.validate_query()
        if error is not None:
            return error
        window_start, window_end = _date_window(query)
        # All time has no earlier period to compare with.
        with_previous = not query.get("all_time")
        return self.respond_data(get_user_assessment(pk, window_start, window_end, with_previous=with_previous))


class BenchAssessmentAPIView(FeatureAPIView):
    """KPI assessment of one bench. Lab coordinators and administrators only (checked per request; the
    route follows the leaderboard policy)."""

    permission_classes = LEADERBOARD_ACCESS
    schema_tags = ("Leaderboard",)
    get_contract = OperationContract(
        query=LeaderboardDateRangeQuerySerializer,
        success=ResponseContract.success("BenchAssessment", AssessmentSerializer),
        not_found=ResponseContract.not_found(),
        forbidden=ResponseContract.forbidden(),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, pk: int, *args, **kwargs) -> Response:
        if not _may_read_any_assessment(request, self):
            raise AssessmentAccessDenied()
        query, error = self.validate_query()
        if error is not None:
            return error
        window_start, window_end = _date_window(query)
        # All time has no earlier period to compare with.
        with_previous = not query.get("all_time")
        return self.respond_data(get_bench_assessment(pk, window_start, window_end, with_previous=with_previous))


class DashboardSummaryAPIView(FeatureAPIView):
    """High-level asset count and status distribution summary."""
    permission_classes = LEADERBOARD_ACCESS

    schema_tags = ("Leaderboard",)
    get_contract = OperationContract(
        success=ResponseContract.success("DashboardSummary", DashboardSummaryDataSerializer),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        data = get_dashboard_summary()
        return self.respond_data(data)


class LabDashboardAPIView(FeatureAPIView):
    """Laboratory dashboard overview with polymorphic paginated or unpaginated list."""
    permission_classes = LEADERBOARD_ACCESS

    schema_tags = ("Leaderboard",)
    get_contract = OperationContract(
        success=ResponseContract.polymorphic(
            "LabDashboardResponse",
            [
                DashboardUnpaginatedResponseSerializer,
                DashboardPaginatedResponseSerializer,
            ],
        ),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        data = get_dashboard_labs()
        return self.respond_data(data)


__all__ = [
    "DashboardSummaryAPIView",
    "LabDashboardAPIView",
    "LabProfileAPIView",
    "LabWeeklyUsageHeatmapAPIView",
    "LeaderboardExportAPIView",
    "LeaderboardLabAPIView",
    "LeaderboardPersonaAPIView",
    "UserProfileAPIView",
    "UserWeeklyUsageHeatmapAPIView",
]
