"""HTTP views for the monitoring event feature."""
from __future__ import annotations

from drf_api_contracts import OperationContract, ResponseContract
from rest_framework.request import Request
from rest_framework.response import Response

from core.common.api.api_views import AppListAPIView
from core.labs.features.base import MONITORING_EVENT_ACCESS, CommandAPIView
from core.labs.features.monitoring import public
from core.labs.features.monitoring.api.serializers import (
    MonitoringEventCreateSerializer,
    MonitoringEventListQuerySerializer,
    MonitoringEventQuerySerializer,
    MonitoringEventSerializer,
)
from core.labs.features.monitoring.public import CreateMonitoringEventInput


def _event_filters(query) -> dict:
    """The validated list filters (``validate_query`` has allowlisted and parsed them) for the selector."""
    return {
        "computer_id": query.get("computing_id"),
        "computer_sku": query.get("computer_sku"),
        "action": query.get("action"),
        "subject_type": query.get("subject_type"),
        "bench_id": query.get("bench_id"),
        "occurred_at_gte": query.get("occurred_at_gte"),
        "occurred_at_lt": query.get("occurred_at_lt"),
    }


class MonitoringBaseAPIView(CommandAPIView):
    """Monitoring adapters inherit the API-key-or-user policy from ``FeatureAPIView``."""


class MonitoringEventListCreateAPIView(AppListAPIView, CommandAPIView):
    """List monitoring events with pagination.

    POST is closed to users: agents report events through the signed agent endpoints, and an event recorded
    by a person could pose as an agent's. Only an API key in an environment with API-key writes enabled
    (never production) can record one, and never an inventory snapshot.
    """

    schema_tags = ("Monitoring",)
    permission_classes = MONITORING_EVENT_ACCESS

    get_contract = OperationContract(
        query=MonitoringEventListQuerySerializer,
        success=ResponseContract.paginated("MonitoringEventList", MonitoringEventSerializer),
        bad_request=ResponseContract.bad_request(),
    )
    post_contract = OperationContract(
        request=MonitoringEventCreateSerializer,
        success=ResponseContract.created("MonitoringEvent", MonitoringEventSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: public.list_monitoring_events(**_event_filters(query)))

    def handle_post(self, request: Request, *args, **kwargs) -> Response:
        _, error = self.validate_query()  # unknown query keys are 400 before the body is read (QRY-1)
        if error is not None:
            return error
        serializer, error = self.validate_request(serializer_class=MonitoringEventCreateSerializer)
        if error is not None:
            return error
        command = CreateMonitoringEventInput(**serializer.validated_data)
        return self._execute(
            lambda: public.create_monitoring_event(command, actor=self.acting_user),
        )


class MonitoringEventDetailAPIView(MonitoringBaseAPIView):
    """Retrieve details of a single monitoring event."""

    schema_tags = ("Monitoring",)
    get_contract = OperationContract(
        success=ResponseContract.success("MonitoringEventDetail", MonitoringEventSerializer),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request: Request, pk: int, *args, **kwargs) -> Response:
        return self._execute(
            lambda: public.get_monitoring_event(event_id=pk),
        )


class MonitoringEventExportAPIView(MonitoringBaseAPIView):
    """Export the matching events for a spreadsheet, unpaginated.

    At most 10,000 events; a larger match is refused with 422 ``monitoring_export_too_large`` instead of being
    cut short, so narrow the period, computer or bench.
    """

    schema_tags = ("Monitoring",)
    get_contract = OperationContract(
        query=MonitoringEventQuerySerializer,
        success=ResponseContract.success("MonitoringEventExport", MonitoringEventSerializer, many=True),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(
            lambda: public.export_monitoring_events(**_event_filters(query)),
            project=lambda events: self.respond(events, many=True),
        )


__all__ = [
    "MonitoringEventDetailAPIView",
    "MonitoringEventExportAPIView",
    "MonitoringEventListCreateAPIView",
]
