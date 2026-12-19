"""Service record HTTP mapping only; each handler calls one command or selector.

Access: ``LAB_OPERATIONS_ACCESS`` (lab operators read and write), inherited from the Labs command view, like downtime.
"""

import os

from django.http import FileResponse, Http404
from drf_api_contracts import ResponseContract
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.parsers import BaseParser, FormParser, MultiPartParser

from core.common.api.api_views import AppListAPIView
from core.common.api.pagination import PAGE_QUERY_PARAMS, with_page_query
from core.common.api.strict_json import StrictObjectJSONParser
from core.labs.features.base import CommandAPIView, operation
from core.labs.features.base.idempotency import IDEMPOTENCY_KEY, idempotent_create
from core.labs.features.maintenance import queries
from core.labs.features.maintenance.application import (
    CERTIFICATE_CONTENT_TYPES,
    AttachCertificateInput,
    RecordServiceInput,
    attach_certificate,
    record_service,
)

from .serializers import (
    ServiceRecordCertificateUploadSerializer,
    ServiceRecordCreateSerializer,
    ServiceRecordDueQuerySerializer,
    ServiceRecordListQuerySerializer,
    ServiceRecordSerializer,
)


class ServiceRecordAPIView(AppListAPIView, CommandAPIView):
    """JSON writes take one strict JSON object; the certificate upload keeps multipart."""

    schema_tags = ("Maintenance",)
    parser_classes: list[type[BaseParser]] = [StrictObjectJSONParser]


def _project(record):
    return queries.get_service_record(service_record_id=record.pk)


def _selector_filters(filters) -> dict:
    # ``page`` and ``page_size`` are validated with the query but belong to the paginator, not the selector.
    return {key: value for key, value in (filters or {}).items() if key not in PAGE_QUERY_PARAMS}


class ServiceRecordListCreateAPIView(ServiceRecordAPIView):
    """Service history (calibration, inspection, maintenance, safety test), newest first; record a new event."""

    get_contract = operation(
        "ServiceRecordList",
        ServiceRecordSerializer,
        query=with_page_query(ServiceRecordListQuerySerializer),
        many=True,
    )
    post_contract = operation(
        "ServiceRecordCreate",
        ServiceRecordSerializer,
        request=ServiceRecordCreateSerializer,
        created=True,
        parameters=[IDEMPOTENCY_KEY],
    )

    def handle_get(self, request, **kwargs):
        filters, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: queries.list_service_records(**_selector_filters(filters)))

    def handle_post(self, request, **kwargs):
        def create():
            serializer, error = self.validate_request()
            if error is not None:
                return error
            command = RecordServiceInput(**(serializer.validated_data if serializer is not None else {}))
            return self._execute(lambda: record_service(command, actor=self.acting_user), project=_project)

        return idempotent_create(request, create)


class ServiceRecordDueListAPIView(ServiceRecordAPIView):
    """The latest record per resource and kind that is overdue or due within ``within_days``, oldest due first."""

    get_contract = operation(
        "ServiceRecordDueList",
        ServiceRecordSerializer,
        query=with_page_query(ServiceRecordDueQuerySerializer),
        many=True,
    )

    def handle_get(self, request, **kwargs):
        filters, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: queries.list_due_service_records(**_selector_filters(filters)))


class ServiceRecordDetailAPIView(ServiceRecordAPIView):
    get_contract = operation("ServiceRecordDetail", ServiceRecordSerializer)

    def handle_get(self, request, service_record_id, **kwargs):
        return self._execute(lambda: queries.get_service_record(service_record_id=service_record_id))


class ServiceRecordCertificateAPIView(ServiceRecordAPIView):
    """Download the certificate of a service record."""

    @extend_schema(
        tags=["Maintenance"],
        operation_id="ServiceRecordCertificateDownload",
        responses={
            (200, "application/octet-stream"): OpenApiResponse(
                response=OpenApiTypes.BINARY, description="The certificate file, as an attachment"
            ),
            401: ResponseContract.unauthorized().schema,
            403: ResponseContract.problem(403).schema,
            404: ResponseContract.problem(404).schema,
        },
    )
    async def get(self, request, *args, **kwargs):
        return await super().get(request, *args, **kwargs)

    def handle_get(self, request, service_record_id, **kwargs):
        record = queries.get_service_record(service_record_id=service_record_id)
        if not record.certificate:
            raise Http404("This service record has no certificate.")
        extension = os.path.splitext(record.certificate.name or "")[1].lower()
        response = FileResponse(
            record.certificate.open("rb"),
            as_attachment=True,
            filename=f"service-record-{record.pk}-certificate{extension}",
            content_type=CERTIFICATE_CONTENT_TYPES.get(extension, "application/octet-stream"),
        )
        response["X-Content-Type-Options"] = "nosniff"
        return response


class ServiceRecordAttachCertificateAPIView(ServiceRecordAPIView):
    """Attach a certificate to a record that has none (multipart ``file``)."""

    parser_classes = [MultiPartParser, FormParser]
    post_contract = operation(
        "ServiceRecordCertificateAttach", ServiceRecordSerializer, request=ServiceRecordCertificateUploadSerializer
    )

    def handle_post(self, request, service_record_id, **kwargs):
        serializer, error = self.validate_request(serializer_class=ServiceRecordCertificateUploadSerializer)
        if error is not None or serializer is None:
            return error
        command = AttachCertificateInput(service_record_id=service_record_id, file=serializer.validated_data["file"])
        return self._execute(lambda: attach_certificate(command, actor=self.acting_user), project=_project)


__all__ = [
    "ServiceRecordAttachCertificateAPIView",
    "ServiceRecordCertificateAPIView",
    "ServiceRecordDetailAPIView",
    "ServiceRecordDueListAPIView",
    "ServiceRecordListCreateAPIView",
]
