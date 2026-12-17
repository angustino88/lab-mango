"""No-show report (P2.3). Lab operators only (default Labs access): it names people."""

from drf_api_contracts import OperationContract, ResponseContract
from rest_framework.request import Request
from rest_framework.response import Response

from core.labs.features.base.common import FeatureAPIView

from ...public import get_no_show_report
from .serializers import NoShowQuerySerializer, NoShowReportSerializer


class NoShowReportAPIView(FeatureAPIView):
    """Approved bench bookings nobody checked in to, per person or per bench, for a date window."""

    schema_tags = ("Analytics",)
    get_contract = OperationContract(
        query=NoShowQuerySerializer,
        success=ResponseContract.success("NoShowReport", NoShowReportSerializer),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        filters, error = self.validate_query()
        if error is not None:
            return error
        assert filters is not None
        return self.respond(get_no_show_report(**filters))
