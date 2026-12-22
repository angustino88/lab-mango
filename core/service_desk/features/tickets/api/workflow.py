"""HTTP mapping for templates, approvals, the repair workflow, the agent workspace and reports."""

from typing import Any

from drf_api_contracts import OperationContract, ResponseContract
from drf_spectacular.utils import OpenApiParameter
from rest_framework.request import Request
from rest_framework.response import Response

from core.common.api.pagination import PageNumberQuerySerializer
from core.service_desk.features.tickets.api.base import ServiceDeskAPIView, operation
from core.service_desk.features.tickets.api.permissions import IsServiceDeskAgent
from core.service_desk.features.tickets.api.serializers import TicketDetailSerializer
from core.service_desk.features.tickets.api.workflow_serializers import (
    ApprovalDecisionRequestSerializer,
    BulkTicketRequestSerializer,
    BulkTicketResponseSerializer,
    CancelOutageRequestSerializer,
    ChecklistItemUpdateRequestSerializer,
    PresenceRequestSerializer,
    RecordRepairRequestSerializer,
    ReportQuerySerializer,
    RequestTemplateSerializer,
    SavedViewCreateRequestSerializer,
    SavedViewSerializer,
    ServiceDeskReportSerializer,
    StartOutageRequestSerializer,
    TicketChecklistItemSerializer,
    TicketPresenceSerializer,
    VerifyRepairRequestSerializer,
)
from core.service_desk.features.tickets.application.approvals import DecideApprovalInput, decide_approval
from core.service_desk.features.tickets.application.outages import (
    CancelOutageInput,
    RecordRepairInput,
    StartOutageInput,
    VerifyRepairInput,
    cancel_outage,
    record_repair,
    start_outage,
    verify_repair,
)
from core.service_desk.features.tickets.application.request_templates import SetChecklistItemInput, set_checklist_item
from core.service_desk.features.tickets.application.workspace import (
    BulkOperation,
    bulk_change_tickets,
    create_saved_view,
    delete_saved_view,
    record_presence,
)
from core.service_desk.features.tickets.queries.get_ticket import get_ticket_by_key
from core.service_desk.features.tickets.queries.reports import get_service_desk_report
from core.service_desk.features.tickets.queries.workspace import (
    get_saved_view,
    list_request_templates,
    list_saved_views,
)

_LOCATION_HEADER = OpenApiParameter(
    "Location", str, OpenApiParameter.HEADER, response=[201], description="URL of the created resource."
)


class _WorkflowAPIView(ServiceDeskAPIView):
    """A write reads its query before its body: an unknown query key is a 400 there too (QRY-1)."""

    def validate_request(self, **kwargs: Any) -> tuple[Any | None, Response | None]:
        _, error = self.validate_query()
        return (None, error) if error is not None else super().validate_request(**kwargs)


class _TicketActionAPIView(_WorkflowAPIView):
    """An action on a ticket that answers with the full ticket."""

    def run(self, key: str, command: Any) -> Response:
        user = self.request.user
        return self._execute(command, project=lambda _: get_ticket_by_key(key, viewer=user, include_workflow=True))


class _ApprovalDecisionAPIView(_TicketActionAPIView):
    is_approved: bool

    def handle_post(self, request: Request, key: str, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = DecideApprovalInput(key, is_approved=self.is_approved, **serializer.validated_data)
        return self.run(key, lambda: decide_approval(cmd, actor=request.user))


class TicketApproveAPIView(_ApprovalDecisionAPIView):
    """Approve a request so that work can start (its approvers and service desk administrators)."""

    is_approved = True
    post_contract = operation("TicketApprove", TicketDetailSerializer, request=ApprovalDecisionRequestSerializer)


class TicketRejectAPIView(_ApprovalDecisionAPIView):
    """Reject a request; a comment for the requester is required."""

    is_approved = False
    post_contract = operation("TicketReject", TicketDetailSerializer, request=ApprovalDecisionRequestSerializer)


class TicketChecklistItemAPIView(_WorkflowAPIView):
    """Tick or untick a fulfilment step (agents)."""

    patch_contract = operation(
        "TicketChecklistItemUpdate", TicketChecklistItemSerializer, request=ChecklistItemUpdateRequestSerializer
    )

    def handle_patch(self, request: Request, key: str, item_id: int, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        data = serializer.validated_data
        if "is_done" not in data:
            return self.respond_problem(
                self._validation_problem_name(),
                code="validation_failed",
                errors={"is_done": ["This field is required."]},
            )
        cmd = SetChecklistItemInput(key, item_id, data["is_done"])
        return self._execute(lambda: set_checklist_item(cmd, actor=request.user))


class TicketStartOutageAPIView(_TicketActionAPIView):
    """Take a linked room, station, bench or equipment unit out of service (lab coordinators)."""

    post_contract = operation("TicketStartOutage", TicketDetailSerializer, request=StartOutageRequestSerializer)

    def handle_post(self, request: Request, key: str, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = StartOutageInput(ticket_key=key, **serializer.validated_data)
        return self.run(key, lambda: start_outage(cmd, actor=request.user))


class TicketOutageRecordRepairAPIView(_TicketActionAPIView):
    """Record that the repair is finished; the resource stays out of service until it is verified."""

    post_contract = operation(
        "TicketOutageRecordRepair", TicketDetailSerializer, request=RecordRepairRequestSerializer
    )

    def handle_post(self, request: Request, key: str, outage_id: int, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = RecordRepairInput(key, outage_id, **serializer.validated_data)
        return self.run(key, lambda: record_repair(cmd, actor=request.user))


class TicketOutageVerifyAPIView(_TicketActionAPIView):
    """Verify a repair. Passed: a service record is written and the resource is back in use. Failed: still out."""

    post_contract = operation("TicketOutageVerify", TicketDetailSerializer, request=VerifyRepairRequestSerializer)

    def handle_post(self, request: Request, key: str, outage_id: int, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = VerifyRepairInput(key, outage_id, **serializer.validated_data)
        return self.run(key, lambda: verify_repair(cmd, actor=request.user))


class TicketOutageCancelAPIView(_TicketActionAPIView):
    """End an outage that was recorded by mistake, without a repair record."""

    post_contract = operation("TicketOutageCancel", TicketDetailSerializer, request=CancelOutageRequestSerializer)

    def handle_post(self, request: Request, key: str, outage_id: int, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = CancelOutageInput(key, outage_id, **serializer.validated_data)
        return self.run(key, lambda: cancel_outage(cmd, actor=request.user))


class RequestTemplateListAPIView(ServiceDeskAPIView):
    """Request forms a user can file. Administrators manage them in Django admin."""

    get_contract = operation(
        "RequestTemplateList", RequestTemplateSerializer, query=PageNumberQuerySerializer, many=True
    )

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(list_request_templates)


class TicketPresenceAPIView(_WorkflowAPIView):
    """Say "I have this ticket open" and read who else does (agents). Idempotent; repeat it every 20 seconds."""

    permission_classes = [IsServiceDeskAgent]
    put_contract = operation("TicketPresence", TicketPresenceSerializer, request=PresenceRequestSerializer)

    def handle_put(self, request: Request, key: str, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        is_replying = serializer.validated_data["is_replying"]
        return self._execute(
            lambda: record_presence(key, is_replying=is_replying, actor=request.user),
            project=lambda viewers: {"viewers": viewers},
        )


class SavedViewListCreateAPIView(_WorkflowAPIView):
    """The calling agent's own saved queue filters."""

    permission_classes = [IsServiceDeskAgent]
    get_contract = operation("SavedViewList", SavedViewSerializer, query=PageNumberQuerySerializer, many=True)
    post_contract = operation(
        "SavedViewCreate",
        SavedViewSerializer,
        request=SavedViewCreateRequestSerializer,
        created=True,
        parameters=[_LOCATION_HEADER],
    )

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: list_saved_views(viewer=request.user))

    def handle_post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        return self._execute(lambda: create_saved_view(**serializer.validated_data, actor=request.user))


class SavedViewDetailAPIView(ServiceDeskAPIView):
    """Read or delete one of the caller's own saved views."""

    permission_classes = [IsServiceDeskAgent]
    # Declared directly: ``operation`` documents a 400 only for a body or a list, and both read the query here (QRY-1).
    get_contract = OperationContract(
        success=ResponseContract.success("SavedViewDetail", SavedViewSerializer),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
    )
    delete_contract = OperationContract(
        success=ResponseContract.no_content(),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request: Request, view_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: get_saved_view(view_id, viewer=request.user))

    def handle_delete(self, request: Request, view_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: delete_saved_view(view_id, actor=request.user), delete=True)


class TicketBulkAPIView(_WorkflowAPIView):
    """Change up to 100 tickets in one request (agents): assign, update or transition."""

    permission_classes = [IsServiceDeskAgent]
    post_contract = operation("TicketBulk", BulkTicketResponseSerializer, request=BulkTicketRequestSerializer)

    def handle_post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        data = serializer.validated_data
        operations = [BulkOperation(row["id"], row["action"], row["data"]) for row in data["operations"]]
        return self._execute(
            lambda: bulk_change_tickets(operations, is_atomic=data["mode"] == "atomic", actor=request.user),
            project=lambda results: {
                "applied_count": sum(result.is_applied for result in results),
                "failed_count": sum(not result.is_applied for result in results),
                "results": results,
            },
        )


class ServiceDeskReportAPIView(ServiceDeskAPIView):
    """Management report for agents: SLA compliance, reopen rate, backlog age and problem resources."""

    permission_classes = [IsServiceDeskAgent]
    get_contract = operation("ServiceDeskReport", ServiceDeskReportSerializer, query=ReportQuerySerializer)

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: get_service_desk_report(**(query or {})))
