import json

from django.http import FileResponse, HttpResponse
from django.utils import timezone
from drf_api_contracts import OperationContract, ResponseContract
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import SAFE_METHODS
from rest_framework.request import Request
from rest_framework.response import Response

from core.common.api.api_views import AppListAPIView
from core.common.api.correlation import get_request_id
from core.common.api.pagination import PageNumberQuerySerializer, with_page_query
from core.common.api.strict_json import StrictObjectJSONParser
from core.common.api.summary_serializers import UserReferenceSerializer, user_display_name
from core.labs.features.base import CommandAPIView, FeatureAPIView
from core.labs.features.base.access import PROCUREMENT_ACCESS, REQUISITION_CREATE_ACCESS
from core.labs.features.base.contract_docs import DocumentedProblemsMixin
from core.labs.features.base.declared_query import DeclaredQueryMixin
from core.labs.features.base.idempotency import OPTIONAL_IDEMPOTENCY_KEY, IdempotentCreateMixin
from core.labs.features.procurement import public
from core.labs.features.procurement.api.pdf_records import (
    render_goods_receipt_pdf,
    render_requisition_pdf,
    request_number,
)
from core.labs.features.procurement.api.serializers import (
    AmendOrderInputSerializer,
    ApprovalDecisionInputSerializer,
    CloseRemainingInputSerializer,
    DeliveryInputSerializer,
    DeliveryUploadSerializer,
    DraftLineChangesInputSerializer,
    DraftLineChangesResultSerializer,
    DraftLineInputSerializer,
    DraftLinePatchInputSerializer,
    DuplicateRequisitionInputSerializer,
    GoodsReceiptInputSerializer,
    GoodsReceiptRegisterQuerySerializer,
    GoodsReceiptRegisterSerializer,
    GoodsReceiptSerializer,
    LineCellChangeSerializer,
    LoanReturnInputSerializer,
    OutstandingLineQuerySerializer,
    OutstandingLineSerializer,
    ReplaceLineInputSerializer,
    RequestApprovalInputSerializer,
    RequisitionApproverCandidateSerializer,
    RequisitionAuditEventSerializer,
    RequisitionAuditIntegritySerializer,
    RequisitionCollaboratorCandidateQuerySerializer,
    RequisitionCollaboratorCandidateSerializer,
    RequisitionCollaboratorInputSerializer,
    RequisitionCollaboratorListSerializer,
    RequisitionCollaboratorSerializer,
    RequisitionCorrectionInputSerializer,
    RequisitionDetailSerializer,
    RequisitionDocumentSerializer,
    RequisitionDocumentUploadSerializer,
    RequisitionDraftHeaderInputSerializer,
    RequisitionDraftHeaderOutputSerializer,
    RequisitionItemDetailSerializer,
    RequisitionItemReadSerializer,
    RequisitionItemResourceCreateSerializer,
    RequisitionItemResourceSerializer,
    RequisitionItemSerializer,
    RequisitionListQuerySerializer,
    RequisitionPresenceInputSerializer,
    RequisitionPresenceSerializer,
    RequisitionPriceRevisionInputSerializer,
    RequisitionPriorityOptionSerializer,
    RequisitionPriorityQuerySerializer,
    RequisitionReferencesInputSerializer,
    RequisitionRegisterSummaryQuerySerializer,
    RequisitionRegisterSummarySerializer,
    RequisitionSerializer,
    RequisitionStatusTransitionInputSerializer,
    RequisitionTransactionSerializer,
    RequisitionTransactionWriteSerializer,
    RequisitionVoidInputSerializer,
    SourcePeopleQuerySerializer,
    SourceUnitOptionSerializer,
    register_summary_payload,
)
from core.labs.features.procurement.exceptions import (
    RequisitionDraftValidationFailed,
    RequisitionETagRequired,
    RequisitionMachineWriteForbidden,
)
from core.labs.features.procurement.public import (
    AmendLineInput,
    AmendOrderInput,
    Capability,
    CloseRemainingInput,
    CreateDraftLineInput,
    CreateRequisitionInput,
    CreateRequisitionItemInput,
    CreateRequisitionItemResourceInput,
    CreateRequisitionTransactionInput,
    DecideApprovalInput,
    DeleteDraftLineInput,
    DeliveryPartInput,
    DeliveryProofInput,
    DraftLineInput,
    DuplicateRequisitionInput,
    LinePriceInput,
    ReceiptLineInput,
    RecordDeliveryInput,
    RecordGoodsReceiptInput,
    RecordLoanReturnInput,
    ReleaseAllocationInput,
    RemoveCollaboratorInput,
    ReplaceLineInput,
    RequestApprovalInput,
    RequisitionLineInput,
    ReviseRequisitionPricingInput,
    SetCollaboratorInput,
    TransitionRequisitionStatusInput,
    UpdateDraftLineInput,
    UpdateRequisitionDraftInput,
    UpdateRequisitionReferencesInput,
    UploadRequisitionDocumentInput,
    VoidGoodsReceiptInput,
    VoidRequisitionDocumentInput,
)


class _MergePatchJSONParser(StrictObjectJSONParser):
    media_type = "application/merge-patch+json"


# JSON writes take one strict JSON object (request standard SAF-3, TRN-2, HDR-1, BDY; audit E-02): form-encoded and
# multipart bodies are 415, and duplicate keys, a bare array, NaN, over-deep nesting or a non-UTF-8 charset are 400.
# Evidence uploads and record-delivery keep their multipart parsers.
JSON_OBJECT_PARSERS = [StrictObjectJSONParser, _MergePatchJSONParser]


class ProcurementAPIView(DeclaredQueryMixin, DocumentedProblemsMixin, AppListAPIView, CommandAPIView):
    """Requisitions are private: every route that names a requisition (or one of its lines) checks the caller's
    access to that requisition before the handler runs. Unreadable ones answer 404, so their existence does not
    leak; readable ones the caller may not change answer 403. Lists filter on the server the same way."""

    # Who reaches procurement at all: requesters, storekeepers and auditors (and API keys, when enabled).
    permission_classes = PROCUREMENT_ACCESS
    parser_classes = JSON_OBJECT_PARSERS
    #: What a write (POST, PUT, PATCH, DELETE) needs on the requisition in the URL; reads need ``READ``.
    requisition_write_capability = Capability.ACT

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        requisition_id = kwargs.get("requisition_id")
        requisition_item_id = kwargs.get("requisition_item_id")
        if requisition_id is None and requisition_item_id is None:
            return
        requisition = public.requisition_for_access(
            requisition_id=requisition_id, requisition_item_id=requisition_item_id
        )
        capability = Capability.READ if request.method in SAFE_METHODS else self.requisition_write_capability
        public.require_requisition_capability(requisition, self.acting_user, capability)


class RequisitionPriorityOptionsAPIView(DeclaredQueryMixin, DocumentedProblemsMixin, FeatureAPIView):
    schema_tags = ("Procurement",)
    permission_classes = PROCUREMENT_ACCESS
    get_contract = OperationContract(
        query=RequisitionPriorityQuerySerializer,
        success=ResponseContract.success("RequisitionPriorityOptions", RequisitionPriorityOptionSerializer, many=True),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request, *args, **kwargs):
        query = RequisitionPriorityQuerySerializer(data=request.query_params, context={"request": request})
        if not query.is_valid():
            return self.respond_problem("bad_request", code="invalid_query", errors=query.errors)
        include_inactive = query.validated_data.get("include_inactive") == "true"
        return self.respond(
            RequisitionPriorityOptionSerializer(
                public.list_requisition_priorities(include_inactive=include_inactive), many=True
            ).data
        )


class RequisitionSourceUnitOptionsAPIView(DeclaredQueryMixin, DocumentedProblemsMixin, FeatureAPIView):
    """Active departments with their active groups: where an internal transfer can come from."""

    schema_tags = ("Procurement",)
    permission_classes = PROCUREMENT_ACCESS
    get_contract = OperationContract(
        success=ResponseContract.success("RequisitionSourceUnitOptions", SourceUnitOptionSerializer, many=True),
        forbidden=ResponseContract.forbidden(),
    )

    def handle_get(self, request, *args, **kwargs):
        return self.respond(public.list_source_units())


class RequisitionSourcePeopleAPIView(DeclaredQueryMixin, DocumentedProblemsMixin, FeatureAPIView):
    """Active Lab Mango users an internal transfer can come from (by name; at most 20)."""

    schema_tags = ("Procurement",)
    permission_classes = PROCUREMENT_ACCESS
    get_contract = OperationContract(
        query=SourcePeopleQuerySerializer,
        success=ResponseContract.success("RequisitionSourcePeople", UserReferenceSerializer, many=True),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
    )

    def handle_get(self, request, *args, **kwargs):
        query = SourcePeopleQuerySerializer(data=request.query_params, context={"request": request})
        if not query.is_valid():
            return self.respond_problem("bad_request", code="invalid_query", errors=query.errors)
        # Users; the response serializer renders each as the standard user relation.
        return self.respond(public.list_source_people(search=query.validated_data.get("q", "")))


class RequisitionDetailAPIView(ProcurementAPIView):
    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        success=ResponseContract.success("RequisitionDetail", RequisitionDetailSerializer),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request, requisition_id: int, *args, **kwargs):
        return self._execute(
            lambda: public.get_requisition(requisition_id=requisition_id),
            project=lambda requisition: self._detail_response(requisition),
        )

    def _detail_response(self, requisition):
        response = self.respond(requisition)
        response["ETag"] = public.requisition_etag(requisition)
        return response


class RequisitionDraftHeaderAPIView(ProcurementAPIView):
    if_match_methods = ("patch",)

    # The command itself checks who may do this (draft editors, the owner, chosen approvers).
    requisition_write_capability = Capability.READ
    schema_tags = ("Procurement",)
    patch_contract = OperationContract(
        request=RequisitionDraftHeaderInputSerializer,
        success=ResponseContract.success("RequisitionDraftHeader", RequisitionDraftHeaderOutputSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_patch(self, request, requisition_id: int, *args, **kwargs):
        self._require_user_write()
        if "If-Match" not in request.headers:
            raise RequisitionETagRequired("If-Match is required for this operation.")
        serializer, error = self.validate_request(serializer_class=RequisitionDraftHeaderInputSerializer, partial=True)
        if error is not None:
            return error
        result = self._execute(
            lambda: public.update_requisition_draft(
                UpdateRequisitionDraftInput(
                    requisition_id=requisition_id,
                    if_match=request.headers.get("If-Match"),
                    changes=serializer.validated_data,
                    request_id=get_request_id(request),
                ),
                actor=self.acting_user,
            ),
            project=lambda requisition: self._draft_response(requisition),
        )
        return result

    def _draft_response(self, requisition):
        response = self.respond(requisition)
        response["ETag"] = public.requisition_etag(requisition)
        return response

    def _require_user_write(self):
        if self.acting_user is None:
            raise RequisitionMachineWriteForbidden("API-key writes are not enabled for requisition drafts.")


class RequisitionDraftLineListCreateAPIView(ProcurementAPIView):
    if_match_methods = ("post",)

    # The command itself checks who may do this (draft editors, the owner, chosen approvers).
    requisition_write_capability = Capability.READ
    pagination_class = None
    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        success=ResponseContract.success("RequisitionDraftLineList", RequisitionItemDetailSerializer, many=True),
        not_found=ResponseContract.not_found(),
    )
    post_contract = OperationContract(
        request=DraftLineInputSerializer,
        success=ResponseContract.created("RequisitionDraftLine", RequisitionItemDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_get(self, request, requisition_id: int, *args, **kwargs):
        # Every line: no path lets a requisition exceed MAX_REQUISITION_LINES, so this slice never truncates.
        return self._execute(
            lambda: list(public.list_requisition_items(requisition_id=requisition_id)[: public.MAX_REQUISITION_LINES])
        )

    def handle_post(self, request, requisition_id: int, *args, **kwargs):
        self._require_user_write()
        serializer, error = self.validate_request(serializer_class=DraftLineInputSerializer)
        if error is not None:
            return error
        command = CreateDraftLineInput(
            requisition_id=requisition_id,
            if_match=None,
            line=DraftLineInput(**serializer.validated_data),
            request_id=get_request_id(request),
        )
        return self._execute(
            lambda: public.create_draft_line(command, actor=self.acting_user),
            project=lambda item: self._item_response(item),
        )

    def _require_user_write(self):
        if self.acting_user is None:
            raise RequisitionMachineWriteForbidden("API-key writes are not enabled for requisition drafts.")

    def _item_response(self, item):
        response = self.respond(item)
        response.status_code = status.HTTP_201_CREATED
        response["ETag"] = public.item_etag(item)
        response["Location"] = f"/api/labs/requisitions/{item.requisition_id}/items/{item.pk}"
        return response


class RequisitionDraftLineDetailAPIView(ProcurementAPIView):
    if_match_methods = ("patch", "delete")

    # The command itself checks who may do this (draft editors, the owner, chosen approvers).
    requisition_write_capability = Capability.READ
    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        success=ResponseContract.success("RequisitionDraftLine", RequisitionItemDetailSerializer),
        not_found=ResponseContract.not_found(),
    )
    patch_contract = OperationContract(
        request=DraftLinePatchInputSerializer,
        success=ResponseContract.success("RequisitionDraftLine", RequisitionItemDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )
    delete_contract = OperationContract(
        success=ResponseContract.empty("RequisitionDraftLineDeleted", status_code=204),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_get(self, request, requisition_id: int, item_id: int, *args, **kwargs):
        return self._execute(
            lambda: public.get_requisition_item(requisition_id=requisition_id, item_id=item_id),
            project=lambda item: self._detail_response(item),
        )

    def handle_patch(self, request, requisition_id: int, item_id: int, *args, **kwargs):
        self._require_user_write()
        if "If-Match" not in request.headers:
            raise RequisitionETagRequired("If-Match is required for this operation.")
        serializer, error = self.validate_request(serializer_class=DraftLinePatchInputSerializer, partial=True)
        if error is not None:
            return error
        return self._execute(
            lambda: public.update_draft_line(
                UpdateDraftLineInput(
                    requisition_id=requisition_id,
                    item_id=item_id,
                    if_match=request.headers.get("If-Match"),
                    changes=serializer.validated_data,
                    request_id=get_request_id(request),
                ),
                actor=self.acting_user,
            ),
            project=lambda item: self._detail_response(item),
        )

    def handle_delete(self, request, requisition_id: int, item_id: int, *args, **kwargs):
        self._require_user_write()
        if "If-Match" not in request.headers:
            raise RequisitionETagRequired("If-Match is required for this operation.")
        response = self._execute(
            lambda: public.delete_draft_line(
                DeleteDraftLineInput(
                    requisition_id=requisition_id,
                    item_id=item_id,
                    if_match=request.headers.get("If-Match"),
                    request_id=get_request_id(request),
                ),
                actor=self.acting_user,
            ),
            delete=True,
        )
        return response

    def _require_user_write(self):
        if self.acting_user is None:
            raise RequisitionMachineWriteForbidden("API-key writes are not enabled for requisition drafts.")

    def _detail_response(self, item):
        response = self.respond(item)
        response["ETag"] = public.item_etag(item)
        return response


class RequisitionListCreateAPIView(IdempotentCreateMixin, ProcurementAPIView):
    """List and create requisitions. Storekeepers and auditors read the register; only requesters create."""

    permission_classes = REQUISITION_CREATE_ACCESS
    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        query=RequisitionListQuerySerializer,
        success=ResponseContract.paginated("RequisitionList", RequisitionSerializer),
        bad_request=ResponseContract.bad_request(),
    )
    post_contract = OperationContract(
        request=RequisitionSerializer,
        success=ResponseContract.created("Requisition", RequisitionSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        conflict=ResponseContract.conflict(),
        parameters=[OPTIONAL_IDEMPOTENCY_KEY],
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        filters = query or {}
        shared_with = self.acting_user if filters.get("shared_with_me") == "true" else None
        if shared_with is None and filters.get("shared_with_me") == "true":
            # API keys have no identity to share with.
            return self._execute(lambda: public.list_requisitions(actor=None).none())
        return self._execute(
            lambda: public.list_requisitions(
                actor=self.acting_user,
                shared_with=shared_with,
                status=filters.get("status"),
                search=filters.get("q", ""),
                overdue=filters.get("overdue") == "true",
                ordering=filters.get("ordering", "-request_date"),
                source_department=filters.get("source_department"),
                source_group=filters.get("source_group"),
                source_user=filters.get("source_user"),
                request_date_after=filters.get("request_date_after"),
                request_date_before=filters.get("request_date_before"),
                needed_by_date_after=filters.get("needed_by_date_after"),
                needed_by_date_before=filters.get("needed_by_date_before"),
            )
        )

    def handle_post(self, request: Request, *args, **kwargs) -> Response:
        serializer, error = self.validate_request(serializer_class=RequisitionSerializer)
        if error is not None:
            return error
        values = serializer.validated_data
        command = CreateRequisitionInput(
            **{key: value for key, value in values.items() if key != "items"},
            items=tuple(RequisitionLineInput(**item) for item in values.get("items", ())),
            request_id=get_request_id(request),
        )
        return self._execute(lambda: public.create_requisition(command, actor=self.acting_user))


class RequisitionItemListCreateAPIView(IdempotentCreateMixin, ProcurementAPIView):
    """List and create allocated requisition cost lines."""

    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        query=PageNumberQuerySerializer,
        success=ResponseContract.paginated("RequisitionItemList", RequisitionItemReadSerializer),
    )
    post_contract = OperationContract(
        request=RequisitionItemSerializer,
        success=ResponseContract.created("RequisitionItem", RequisitionItemReadSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
        parameters=[OPTIONAL_IDEMPOTENCY_KEY],
    )

    def handle_get(self, request: Request, requisition_id: int, *args, **kwargs) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: public.list_requisition_items(requisition_id=requisition_id))

    def handle_post(self, request: Request, requisition_id: int, *args, **kwargs) -> Response:
        serializer, error = self.validate_request(serializer_class=RequisitionItemSerializer)
        if error is not None:
            return error
        command = CreateRequisitionItemInput(
            requisition_id=requisition_id, **serializer.validated_data, request_id=get_request_id(request)
        )
        return self._execute(lambda: public.create_requisition_item(command, actor=self.acting_user))


class RequisitionItemResourceListCreateAPIView(IdempotentCreateMixin, ProcurementAPIView):
    """List and allocate physical resources to a requisition line."""

    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        query=PageNumberQuerySerializer,
        success=ResponseContract.paginated(
            "RequisitionItemResourceList",
            RequisitionItemResourceSerializer,
        ),
    )
    post_contract = OperationContract(
        request=RequisitionItemResourceCreateSerializer,
        success=ResponseContract.created("RequisitionItemResource", RequisitionItemResourceSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
        parameters=[OPTIONAL_IDEMPOTENCY_KEY],
    )

    def handle_post(self, request: Request, requisition_item_id: int, *args, **kwargs) -> Response:
        serializer, error = self.validate_request(serializer_class=RequisitionItemResourceCreateSerializer)
        if error is not None:
            return error

        values = serializer.validated_data
        command = CreateRequisitionItemResourceInput(
            requisition_item_id=requisition_item_id,
            resource_type_id=values["resource_type_id"],
            resource_id=values["resource_id"],
            acquisition_price=values["acquisition_price"],
            currency=values.get("currency"),
            request_id=get_request_id(request),
        )
        return self._execute(lambda: public.create_requisition_item_resource(command, actor=self.acting_user))

    def handle_get(self, request: Request, requisition_item_id: int, *args, **kwargs) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: public.list_requisition_item_resources(requisition_item_id=requisition_item_id))


class RequisitionTransactionListCreateAPIView(IdempotentCreateMixin, ProcurementAPIView):
    """List and create requisition payments or refunds."""

    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        query=PageNumberQuerySerializer,
        success=ResponseContract.paginated("RequisitionTransactionList", RequisitionTransactionSerializer),
    )
    post_contract = OperationContract(
        request=RequisitionTransactionWriteSerializer,
        success=ResponseContract.created("RequisitionTransaction", RequisitionTransactionSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
        parameters=[OPTIONAL_IDEMPOTENCY_KEY],
    )

    def handle_get(self, request: Request, requisition_id: int, *args, **kwargs) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: public.list_requisition_transactions(requisition_id=requisition_id))

    def handle_post(self, request: Request, requisition_id: int, *args, **kwargs) -> Response:
        serializer, error = self.validate_request(serializer_class=RequisitionTransactionWriteSerializer)
        if error is not None:
            return error
        command = CreateRequisitionTransactionInput(
            requisition_id=requisition_id,
            **serializer.validated_data,
            request_id=get_request_id(request),
        )
        return self._execute(lambda: public.create_requisition_transaction(command, actor=self.acting_user))


# --- Lifecycle, goods receipts, evidence documents, price revisions and audit -------------------------------


class _RequisitionEvidenceAPIView(ProcurementAPIView):
    """Evidence-bearing writes need an attributable person; machine credentials are rejected (as for drafts)."""

    def _require_user_write(self):
        if self.acting_user is None:
            raise RequisitionMachineWriteForbidden(
                "API-key writes are not enabled for requisition evidence and lifecycle."
            )

    def _require_if_match(self, request):
        if "If-Match" not in request.headers:
            raise RequisitionETagRequired("If-Match is required for this operation.")
        return request.headers.get("If-Match")

    def _requisition_response(self, requisition):
        response = self.respond(public.get_requisition(requisition_id=requisition.pk))
        response["ETag"] = public.requisition_etag(requisition)
        return response


class RequisitionStatusTransitionAPIView(_RequisitionEvidenceAPIView):
    """Move a requisition through its lifecycle: draft -> ordered, or cancel with a reason."""

    if_match_methods = ("post",)

    schema_tags = ("Procurement",)
    post_contract = OperationContract(
        request=RequisitionStatusTransitionInputSerializer,
        success=ResponseContract.success("RequisitionDetail", RequisitionDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_post(self, request, requisition_id: int, *args, **kwargs):
        self._require_user_write()
        if_match = self._require_if_match(request)
        serializer, error = self.validate_request(serializer_class=RequisitionStatusTransitionInputSerializer)
        if error is not None:
            return error
        command = TransitionRequisitionStatusInput(
            requisition_id=requisition_id,
            if_match=if_match,
            request_id=get_request_id(request),
            **serializer.validated_data,
        )
        return self._execute(
            lambda: public.transition_requisition_status(command, actor=self.acting_user),
            project=self._requisition_response,
        )


class RequisitionReferencesAPIView(_RequisitionEvidenceAPIView):
    """Record company-side references (request/ticket number, PO number, vendor) once the request was sent."""

    if_match_methods = ("post",)

    schema_tags = ("Procurement",)
    post_contract = OperationContract(
        request=RequisitionReferencesInputSerializer,
        success=ResponseContract.success("RequisitionDetail", RequisitionDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_post(self, request, requisition_id: int, *args, **kwargs):
        self._require_user_write()
        if_match = self._require_if_match(request)
        serializer, error = self.validate_request(serializer_class=RequisitionReferencesInputSerializer)
        if error is not None:
            return error
        command = UpdateRequisitionReferencesInput(
            requisition_id=requisition_id,
            if_match=if_match,
            request_id=get_request_id(request),
            **serializer.validated_data,
        )
        return self._execute(
            lambda: public.update_requisition_references(command, actor=self.acting_user),
            project=self._requisition_response,
        )


class RequisitionDocumentListCreateAPIView(_RequisitionEvidenceAPIView):
    """List (including voided) and upload evidence documents of a requisition."""

    # Storekeepers receive deliveries and their evidence too.
    requisition_write_capability = Capability.RECEIVE

    parser_classes = [MultiPartParser, FormParser]
    schema_tags = ("Procurement",)
    # Paged, never silently cut (audit E-29).
    get_contract = OperationContract(
        query=PageNumberQuerySerializer,
        success=ResponseContract.paginated("RequisitionDocumentList", RequisitionDocumentSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )
    post_contract = OperationContract(
        request=RequisitionDocumentUploadSerializer,
        success=ResponseContract.created("RequisitionDocument", RequisitionDocumentSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_get(self, request, requisition_id: int, *args, **kwargs):
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: public.list_requisition_documents(requisition_id=requisition_id))

    def handle_post(self, request, requisition_id: int, *args, **kwargs):
        self._require_user_write()
        serializer, error = self.validate_request(
            serializer_class=RequisitionDocumentUploadSerializer, data=_typed_upload_fields(request.data)
        )
        if error is not None:
            return error
        values = serializer.validated_data
        upload = values["file"]
        command = UploadRequisitionDocumentInput(
            requisition_id=requisition_id,
            document_type=values["document_type"],
            filename=upload.name,
            content_type=getattr(upload, "content_type", "") or "application/octet-stream",
            file=upload,
            reference_number=values.get("reference_number", ""),
            document_date=values.get("document_date"),
            description=values.get("description", ""),
            receipt_id=values.get("receipt_id"),
            request_id=get_request_id(request),
        )
        return self._execute(
            lambda: public.upload_requisition_document(command, actor=self.acting_user),
        )


def _candidate(user) -> dict[str, int | str]:
    """A person offered in a picker (approver or collaborator candidate): a list item, not a relation."""
    return {"id": user.pk, "name": user_display_name(user), "username": user.get_username()}


def _typed_upload_fields(data):
    """Multipart sends every field as text; give ``receipt_id`` its JSON type so strict typing (TYP) applies."""
    payload = {key: data.get(key) for key in data}
    raw = payload.get("receipt_id")
    if isinstance(raw, str):
        payload["receipt_id"] = int(raw) if raw.strip().isdigit() else (None if not raw.strip() else raw)
    return payload


@extend_schema_view(
    get=extend_schema(
        tags=["Procurement"],
        responses={
            (200, "application/octet-stream"): OpenApiResponse(
                response=OpenApiTypes.BINARY, description="Original document binary, verified against its SHA-256"
            ),
            401: ResponseContract.unauthorized().schema,
            403: ResponseContract.problem(403).schema,
            404: ResponseContract.problem(404).schema,
            409: OpenApiResponse(
                response=ResponseContract.problem(409).schema,
                description="The stored binary is missing or does not match its recorded fingerprint",
            ),
        },
    ),
)
class RequisitionDocumentDownloadAPIView(ProcurementAPIView):
    """Download an evidence document (voided documents stay downloadable for audit)."""

    def handle_get(self, request, requisition_id: int, document_id: int, *args, **kwargs):
        document, handle = public.open_verified_requisition_document(
            requisition_id=requisition_id, document_id=document_id
        )
        # Always served as an opaque attachment (the documented media type), never rendered inline; evidence
        # files are private to the requisition, so no shared cache may keep them (E-04).
        response = FileResponse(
            handle, as_attachment=True, filename=document.original_filename, content_type="application/octet-stream"
        )
        response["X-Content-SHA256"] = document.sha256
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, no-store"
        return response


class RequisitionDocumentVoidAPIView(_RequisitionEvidenceAPIView):
    """Void (never delete) a document recorded by mistake; a reason is mandatory."""

    # Storekeepers receive deliveries and their evidence too.
    requisition_write_capability = Capability.RECEIVE

    schema_tags = ("Procurement",)
    post_contract = OperationContract(
        request=RequisitionVoidInputSerializer,
        success=ResponseContract.success("RequisitionDocument", RequisitionDocumentSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_post(self, request, requisition_id: int, document_id: int, *args, **kwargs):
        self._require_user_write()
        serializer, error = self.validate_request(serializer_class=RequisitionVoidInputSerializer)
        if error is not None:
            return error
        command = VoidRequisitionDocumentInput(
            requisition_id=requisition_id,
            document_id=document_id,
            reason=serializer.validated_data["reason"],
            document_ids=tuple(serializer.validated_data["document_ids"]),
            request_id=get_request_id(request),
        )
        return self._execute(
            lambda: public.void_requisition_document(command, actor=self.acting_user),
        )


class GoodsReceiptRegisterAPIView(ProcurementAPIView):
    """Goods receipts across all requisitions (Receiving Management), newest delivery first."""

    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        query=with_page_query(GoodsReceiptRegisterQuerySerializer),
        success=ResponseContract.paginated("GoodsReceiptRegister", GoodsReceiptRegisterSerializer),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        filters = query or {}
        return self._execute(
            lambda: public.list_all_goods_receipts(
                actor=self.acting_user,
                state=filters.get("state"),
                search=filters.get("q", ""),
                receivable=filters.get("receivable") == "true",
                received_at_after=filters.get("received_at_after"),
                received_at_before=filters.get("received_at_before"),
            )
        )


class GoodsReceiptListCreateAPIView(_RequisitionEvidenceAPIView):
    """List goods receipts (GRN) and record a delivery against the requisition."""

    if_match_methods = ("post",)

    # Storekeepers receive deliveries and their evidence too.
    requisition_write_capability = Capability.RECEIVE

    schema_tags = ("Procurement",)
    # Paged, never silently cut (audit E-29).
    get_contract = OperationContract(
        query=PageNumberQuerySerializer,
        success=ResponseContract.paginated("GoodsReceiptList", GoodsReceiptSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )
    post_contract = OperationContract(
        request=GoodsReceiptInputSerializer,
        success=ResponseContract.created("GoodsReceipt", GoodsReceiptSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_get(self, request, requisition_id: int, *args, **kwargs):
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: public.list_goods_receipts(requisition_id=requisition_id))

    def handle_post(self, request, requisition_id: int, *args, **kwargs):
        self._require_user_write()
        if_match = self._require_if_match(request)
        serializer, error = self.validate_request(serializer_class=GoodsReceiptInputSerializer)
        if error is not None:
            return error
        values = serializer.validated_data
        command = RecordGoodsReceiptInput(
            requisition_id=requisition_id,
            if_match=if_match,
            received_at=values["received_at"],
            lines=_receipt_lines(values["lines"]),
            document_ids=tuple(values["document_ids"]),
            received_by_name=values.get("received_by_name", ""),
            carrier=values.get("carrier", ""),
            delivery_note_number=values.get("delivery_note_number", ""),
            notes=values.get("notes", ""),
            request_id=get_request_id(request),
        )
        return self._execute(
            lambda: public.record_goods_receipt(command, actor=self.acting_user),
            project=self._receipt_response,
        )

    def _receipt_response(self, receipt):
        fresh = public.get_goods_receipt(requisition_id=receipt.requisition_id, receipt_id=receipt.pk)
        response = self.respond(fresh)
        response["ETag"] = public.requisition_etag(receipt.requisition)
        return response


def _receipt_lines(lines) -> tuple[ReceiptLineInput, ...]:
    return tuple(
        ReceiptLineInput(
            item_id=line["item_id"],
            quantity_accepted=line["quantity_accepted"],
            quantity_rejected=line.get("quantity_rejected", 0),
            serial_numbers=tuple(line.get("serial_numbers", ())),
            condition_notes=line.get("condition_notes", ""),
            discrepancy=line.get("discrepancy", "none"),
            received_description=line.get("received_description", ""),
        )
        for line in lines
    )


class GoodsReceiptDetailAPIView(ProcurementAPIView):
    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        success=ResponseContract.success("GoodsReceipt", GoodsReceiptSerializer),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request, requisition_id: int, receipt_id: int, *args, **kwargs):
        return self._execute(
            lambda: public.get_goods_receipt(requisition_id=requisition_id, receipt_id=receipt_id),
        )


@extend_schema_view(
    get=extend_schema(
        tags=["Procurement"],
        responses={
            (200, "application/pdf"): OpenApiResponse(
                response=OpenApiTypes.BINARY,
                description="Bilingual goods-receipt record for signature; every page shows the record fingerprint",
            ),
            401: ResponseContract.unauthorized().schema,
            403: ResponseContract.problem(403).schema,
            404: ResponseContract.problem(404).schema,
        },
    ),
)
class GoodsReceiptRecordAPIView(ProcurementAPIView):
    """Printable goods-receipt record (PDF) for the delivering and receiving parties to sign."""

    # Storekeepers receive deliveries and their evidence too.
    requisition_write_capability = Capability.RECEIVE

    def handle_get(self, request, requisition_id: int, receipt_id: int, *args, **kwargs):
        receipt = public.get_goods_receipt(requisition_id=requisition_id, receipt_id=receipt_id)
        content = render_goods_receipt_pdf(
            receipt=receipt,
            fingerprint=public.receipt_fingerprint(receipt),
            signed_count=public.signed_record_count(receipt),
            generated_by=self.acting_user,
        )
        response = HttpResponse(content, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{receipt.receipt_number}.pdf"'
        response["X-Record-Fingerprint"] = public.receipt_fingerprint(receipt)
        response["Cache-Control"] = "no-store"
        return response


@extend_schema_view(
    get=extend_schema(
        tags=["Procurement"],
        responses={
            (200, "application/pdf"): OpenApiResponse(
                response=OpenApiTypes.BINARY,
                description="Bilingual requisition form to send to company procurement",
            ),
            401: ResponseContract.unauthorized().schema,
            403: ResponseContract.problem(403).schema,
            404: ResponseContract.problem(404).schema,
        },
    ),
)
class RequisitionRequestFormAPIView(ProcurementAPIView):
    """Printable requisition (phiếu đề nghị mua hàng) the lab sends to the company's procurement."""

    def handle_get(self, request, requisition_id: int, *args, **kwargs):
        requisition = public.get_requisition(requisition_id=requisition_id)
        lines = public.list_requisition_lines(requisition)
        fingerprint = public.requisition_fingerprint(requisition, lines)
        content = render_requisition_pdf(
            requisition=requisition, items=lines, fingerprint=fingerprint, generated_by=self.acting_user
        )
        response = HttpResponse(content, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{request_number(requisition)}.pdf"'
        response["X-Record-Fingerprint"] = fingerprint
        response["Cache-Control"] = "no-store"
        return response


class GoodsReceiptVoidAPIView(_RequisitionEvidenceAPIView):
    """Reverse a goods receipt recorded by mistake (a reason is mandatory; the receipt stays on record)."""

    if_match_methods = ("post",)

    # Storekeepers receive deliveries and their evidence too.
    requisition_write_capability = Capability.RECEIVE

    schema_tags = ("Procurement",)
    post_contract = OperationContract(
        request=RequisitionVoidInputSerializer,
        success=ResponseContract.success("GoodsReceipt", GoodsReceiptSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_post(self, request, requisition_id: int, receipt_id: int, *args, **kwargs):
        self._require_user_write()
        if_match = self._require_if_match(request)
        serializer, error = self.validate_request(serializer_class=RequisitionVoidInputSerializer)
        if error is not None:
            return error
        command = VoidGoodsReceiptInput(
            requisition_id=requisition_id,
            receipt_id=receipt_id,
            if_match=if_match,
            reason=serializer.validated_data["reason"],
            document_ids=tuple(serializer.validated_data["document_ids"]),
            request_id=get_request_id(request),
        )
        return self._execute(
            lambda: public.void_goods_receipt(command, actor=self.acting_user),
            project=self._void_response,
        )

    def _void_response(self, receipt):
        fresh = public.get_goods_receipt(requisition_id=receipt.requisition_id, receipt_id=receipt.pk)
        response = self.respond(fresh)
        response["ETag"] = public.requisition_etag(receipt.requisition)
        return response


class RequisitionPriceRevisionAPIView(_RequisitionEvidenceAPIView):
    """Record prices that became known after ordering (e.g. from the invoice); a reason is mandatory."""

    if_match_methods = ("post",)

    schema_tags = ("Procurement",)
    post_contract = OperationContract(
        request=RequisitionPriceRevisionInputSerializer,
        success=ResponseContract.success("RequisitionDetail", RequisitionDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_post(self, request, requisition_id: int, *args, **kwargs):
        self._require_user_write()
        if_match = self._require_if_match(request)
        serializer, error = self.validate_request(serializer_class=RequisitionPriceRevisionInputSerializer)
        if error is not None:
            return error
        values = serializer.validated_data
        command = ReviseRequisitionPricingInput(
            requisition_id=requisition_id,
            if_match=if_match,
            reason=values["reason"],
            total_amount=values.get("total_amount"),
            currency=values.get("currency"),
            lines=tuple(
                LinePriceInput(item_id=line["item_id"], unit_price=line["unit_price"], currency=line.get("currency"))
                for line in values.get("lines", ())
            ),
            document_ids=tuple(values["document_ids"]),
            request_id=get_request_id(request),
        )
        return self._execute(
            lambda: public.revise_requisition_pricing(command, actor=self.acting_user),
            project=self._requisition_response,
        )


class RequisitionAuditEventListAPIView(ProcurementAPIView):
    """Hash-chained audit trail of every change to the requisition, newest first and paged (audit E-07).

    ``audit-integrity`` verifies the whole chain in order; this list is for reading it.
    """

    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        query=PageNumberQuerySerializer,
        success=ResponseContract.paginated("RequisitionAuditEventList", RequisitionAuditEventSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request, requisition_id: int, *args, **kwargs):
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(
            lambda: public.list_requisition_audit_events(requisition_id=requisition_id).order_by("-id")
        )


class RequisitionLineCellChangeListAPIView(ProcurementAPIView):
    """Who last changed each cell of the requisition's lines, and when (from the audit trail)."""

    pagination_class = None
    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        success=ResponseContract.success("LineCellChangeList", LineCellChangeSerializer, many=True),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request, requisition_id: int, *args, **kwargs):
        return self._execute(lambda: public.list_line_cell_changes(requisition_id=requisition_id))


class RequisitionAuditIntegrityAPIView(ProcurementAPIView):
    """Recompute the audit hash chain and report whether any event was altered, removed or inserted."""

    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        success=ResponseContract.success("RequisitionAuditIntegrity", RequisitionAuditIntegritySerializer),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request, requisition_id: int, *args, **kwargs):
        return self._execute(
            lambda: public.verify_requisition_audit_chain(requisition_id=requisition_id),
        )


# --- Collaboration -------------------------------------------------------------------------------------------


class _RequisitionCollaborationAPIView(ProcurementAPIView):
    """Invitations and presence belong to a person; machine credentials are rejected."""

    def _require_user(self):
        if self.acting_user is None:
            raise RequisitionMachineWriteForbidden("API keys cannot collaborate on requisitions.")


class RequisitionCollaboratorListAPIView(_RequisitionCollaborationAPIView):
    """The draft's owner, the caller's access and the invited collaborators."""

    pagination_class = None
    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        success=ResponseContract.success("RequisitionCollaboratorList", RequisitionCollaboratorListSerializer),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request, requisition_id: int, *args, **kwargs):
        def load():
            requisition = public.get_requisition(requisition_id=requisition_id)
            # At most MAX_COLLABORATORS (50), so the list is whole (audit E-29).
            collaborators = list(public.list_requisition_collaborators(requisition_id=requisition_id))
            access = public.requisition_access(requisition, self.acting_user)
            return {
                "owner": public.draft_owner(requisition),
                "access": access,
                "collaborators": collaborators,
            }

        response = self._execute(load, project=self._project)
        response["Cache-Control"] = "private, no-store"
        return response

    def _project(self, result):
        # The response serializer renders the owner (a user) as the standard user relation.
        return result


class RequisitionCollaboratorDetailAPIView(_RequisitionCollaborationAPIView):
    """Invite a coordinator or administrator, change their role, or revoke the invitation."""

    # The command itself checks who may do this (draft editors, the owner, chosen approvers).
    requisition_write_capability = Capability.READ

    schema_tags = ("Procurement",)
    put_contract = OperationContract(
        request=RequisitionCollaboratorInputSerializer,
        success=ResponseContract.success("RequisitionCollaborator", RequisitionCollaboratorSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )
    delete_contract = OperationContract(
        success=ResponseContract.empty("RequisitionCollaboratorRemoved", status_code=204),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_put(self, request, requisition_id: int, user_id: int, *args, **kwargs):
        self._require_user()
        serializer, error = self.validate_request(serializer_class=RequisitionCollaboratorInputSerializer)
        if error is not None:
            return error
        command = SetCollaboratorInput(
            requisition_id=requisition_id,
            user_id=user_id,
            role=serializer.validated_data["role"],
            request_id=get_request_id(request),
        )
        return self._execute(lambda: public.set_requisition_collaborator(command, actor=self.acting_user))

    def handle_delete(self, request, requisition_id: int, user_id: int, *args, **kwargs):
        self._require_user()
        command = RemoveCollaboratorInput(
            requisition_id=requisition_id, user_id=user_id, request_id=get_request_id(request)
        )
        return self._execute(
            lambda: public.remove_requisition_collaborator(command, actor=self.acting_user), delete=True
        )


class RequisitionCollaboratorCandidateListAPIView(_RequisitionCollaborationAPIView):
    """Coordinators and administrators who can be invited (at most 20 matches). Only the people who manage the
    requisition's sharing (its owner; auditors when it has no owner; superusers) may list them, others get 403."""

    pagination_class = None
    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        query=RequisitionCollaboratorCandidateQuerySerializer,
        success=ResponseContract.success(
            "RequisitionCollaboratorCandidates", RequisitionCollaboratorCandidateSerializer, many=True
        ),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request, requisition_id: int, *args, **kwargs):
        # Only those who manage sharing see the candidates, and never their emails (audit E-01).
        self._require_user()
        query, error = self.validate_query()
        if error is not None:
            return error
        search = (query or {}).get("q", "")
        response = self._execute(
            lambda: public.list_collaborator_candidates(
                requisition_id=requisition_id, actor=self.acting_user, search=search
            ),
            project=lambda users: [_candidate(user) for user in users],
        )
        response["Cache-Control"] = "private, no-store"
        return response


class RequisitionApproverCandidateListAPIView(_RequisitionCollaborationAPIView):
    """People the caller may ask to approve: approval holders who neither own nor edit the draft (at most 20)."""

    pagination_class = None
    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        query=RequisitionCollaboratorCandidateQuerySerializer,
        success=ResponseContract.success(
            "RequisitionApproverCandidates", RequisitionApproverCandidateSerializer, many=True
        ),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request, requisition_id: int, *args, **kwargs):
        self._require_user()
        query, error = self.validate_query()
        if error is not None:
            return error
        search = (query or {}).get("q", "")
        return self._execute(
            lambda: public.list_approver_candidates(
                requisition_id=requisition_id, actor=self.acting_user, search=search
            ),
            project=lambda users: [_candidate(user) for user in users],
        )


class RequisitionPresenceAPIView(_RequisitionCollaborationAPIView):
    """Heartbeat while a requisition is open: who else is looking, and the version to refetch on change."""

    # The command itself checks who may do this (draft editors, the owner, chosen approvers).
    requisition_write_capability = Capability.READ

    schema_tags = ("Procurement",)
    post_contract = OperationContract(
        request=RequisitionPresenceInputSerializer,
        success=ResponseContract.success("RequisitionPresence", RequisitionPresenceSerializer),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
    )

    def handle_post(self, request, requisition_id: int, *args, **kwargs):
        self._require_user()
        serializer, error = self.validate_request(serializer_class=RequisitionPresenceInputSerializer)
        if error is not None:
            return error
        data = serializer.validated_data
        command = public.PresenceInput(
            requisition_id=requisition_id,
            editing_item_id=data.get("editing_item_id"),
            editing_field=data.get("editing_field"),
            typing=data.get("is_typing", False),
            leaving=data.get("leaving", False),
        )
        response = self._execute(
            lambda: public.touch_requisition_presence(command, actor=self.acting_user),
            project=self._project,
        )
        response["Cache-Control"] = "private, no-store"
        return response

    def _project(self, result):
        return {
            "version": result["version"],
            # Users; the response serializer renders each as the standard user relation.
            "online": list(result["online"]),
            "editing": [
                {
                    "user": entry["user"],
                    "item_id": entry["item_id"],
                    "field": entry["field"],
                    "is_typing": entry["typing"],
                }
                for entry in result["editing"]
            ],
        }


class RequisitionDraftLineChangesAPIView(ProcurementAPIView):
    """Apply many line edits at once (the sheet's paste, range clear and multi-row delete) in one transaction."""

    # The command itself checks who may do this (draft editors, the owner, chosen approvers).
    requisition_write_capability = Capability.READ

    schema_tags = ("Procurement",)
    post_contract = OperationContract(
        request=DraftLineChangesInputSerializer,
        success=ResponseContract.success("RequisitionDraftLineChanges", DraftLineChangesResultSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_post(self, request, requisition_id: int, *args, **kwargs):
        if self.acting_user is None:
            raise RequisitionMachineWriteForbidden("API-key writes are not enabled for requisition drafts.")
        serializer, error = self.validate_request(serializer_class=DraftLineChangesInputSerializer)
        if error is not None:
            return error
        data = serializer.validated_data
        command = public.ApplyDraftLineChangesInput(
            requisition_id=requisition_id,
            updates=tuple(
                public.DraftLineChange(
                    item_id=row["item_id"],
                    version=row["version"],
                    changes={key: value for key, value in row.items() if key not in {"item_id", "version"}},
                )
                for row in data["updates"]
            ),
            creates=tuple(public.DraftLineInput(**row) for row in data["creates"]),
            deletes=tuple(
                public.DraftLineRemoval(item_id=row["item_id"], version=row["version"]) for row in data["deletes"]
            ),
            request_id=get_request_id(request),
        )
        response = self._execute(
            lambda: public.apply_draft_line_changes(command, actor=self.acting_user), project=self._project
        )
        response["Cache-Control"] = "private, no-store"
        return response

    def _project(self, result):
        return {
            "updated": result.updated,
            "created": result.created,
            "deleted": result.deleted,
            "conflicts": [
                {"item_id": conflict.item_id, "reason": conflict.reason, "current": conflict.current}
                for conflict in result.conflicts
            ],
        }


# --- Register summary, awaiting delivery, finishing orders and approval ----------------------------------------


class RequisitionRegisterSummaryAPIView(ProcurementAPIView):
    """Counts and totals over every requisition in scope, so the register tabs and KPIs are not page-bound."""

    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        query=RequisitionRegisterSummaryQuerySerializer,
        success=ResponseContract.success("RequisitionRegisterSummary", RequisitionRegisterSummarySerializer),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        filters = query or {}
        shared = filters.get("shared_with_me") == "true"
        if shared and self.acting_user is None:
            # API keys have no identity to share with.
            empty = public.RequisitionRegisterSummary(0, {}, 0, 0, 0, 0, {})
            return self.respond(register_summary_payload(empty))
        return self._execute(
            lambda: public.summarize_requisitions(
                actor=self.acting_user,
                shared_with=self.acting_user if shared else None,
                search=filters.get("q", ""),
                source_department=filters.get("source_department"),
                source_group=filters.get("source_group"),
                source_user=filters.get("source_user"),
                request_date_after=filters.get("request_date_after"),
                request_date_before=filters.get("request_date_before"),
                needed_by_date_after=filters.get("needed_by_date_after"),
                needed_by_date_before=filters.get("needed_by_date_before"),
            ),
            project=lambda summary: self.respond(register_summary_payload(summary)),
        )


class OutstandingLineListAPIView(ProcurementAPIView):
    """Lines still expecting units across sent and ordered requisitions, earliest needed-by first."""

    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        query=with_page_query(OutstandingLineQuerySerializer),
        success=ResponseContract.paginated("OutstandingLineList", OutstandingLineSerializer),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        filters = query or {}
        return self._execute(
            lambda: public.list_outstanding_lines(
                actor=self.acting_user,
                search=filters.get("q", ""),
                overdue=filters.get("overdue") == "true",
                requisition_id=filters.get("requisition_id"),
                receivable=filters.get("receivable") == "true",
                needed_by_date_after=filters.get("needed_by_date_after"),
                needed_by_date_before=filters.get("needed_by_date_before"),
            )
        )


def _detail_contract(request_serializer):
    return OperationContract(
        request=request_serializer,
        success=ResponseContract.success("RequisitionDetail", RequisitionDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )


class RequisitionCloseRemainingAPIView(_RequisitionEvidenceAPIView):
    """Close the units that will never arrive (short delivery accepted, back-order cancelled); reason required."""

    if_match_methods = ("post",)

    schema_tags = ("Procurement",)
    post_contract = _detail_contract(CloseRemainingInputSerializer)

    def handle_post(self, request, requisition_id: int, *args, **kwargs):
        self._require_user_write()
        if_match = self._require_if_match(request)
        serializer, error = self.validate_request(serializer_class=CloseRemainingInputSerializer)
        if error is not None:
            return error
        values = serializer.validated_data
        command = CloseRemainingInput(
            requisition_id=requisition_id,
            if_match=if_match,
            reason=values["reason"],
            reason_code=values["reason_code"],
            item_ids=tuple(values["item_ids"]),
            document_ids=tuple(values["document_ids"]),
            request_id=get_request_id(request),
        )
        return self._execute(
            lambda: public.close_remaining_quantity(command, actor=self.acting_user),
            project=self._requisition_response,
        )


class RequisitionDuplicateAPIView(IdempotentCreateMixin, _RequisitionEvidenceAPIView):
    """Start a new draft from this requisition (a repeat order): the caller owns it; replaced lines are left out."""

    permission_classes = REQUISITION_CREATE_ACCESS
    requisition_write_capability = Capability.READ
    schema_tags = ("Procurement",)
    post_contract = OperationContract(
        request=DuplicateRequisitionInputSerializer,
        success=ResponseContract.created("RequisitionDuplicate", RequisitionSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
        parameters=[OPTIONAL_IDEMPOTENCY_KEY],
    )

    def handle_post(self, request, requisition_id: int, *args, **kwargs):
        self._require_user_write()
        serializer, error = self.validate_request(serializer_class=DuplicateRequisitionInputSerializer)
        if error is not None:
            return error
        command = DuplicateRequisitionInput(
            requisition_id=requisition_id,
            request_date=serializer.validated_data.get("request_date") or timezone.localdate(),
            request_id=get_request_id(request),
        )
        return self._execute(lambda: public.duplicate_requisition(command, actor=self.acting_user))


class RequisitionReplaceLineAPIView(_RequisitionEvidenceAPIView):
    """Replace a line that cannot be supplied: its outstanding units are closed and the replacement is linked to it.

    A reason code, a reason and the supplier's or company's document are required; the order's amendment number
    increments.
    """

    if_match_methods = ("post",)

    schema_tags = ("Procurement",)
    post_contract = _detail_contract(ReplaceLineInputSerializer)

    def handle_post(self, request, requisition_id: int, requisition_item_id: int, *args, **kwargs):
        self._require_user_write()
        if_match = self._require_if_match(request)
        serializer, error = self.validate_request(serializer_class=ReplaceLineInputSerializer)
        if error is not None:
            return error
        values = serializer.validated_data
        command = ReplaceLineInput(
            requisition_id=requisition_id,
            if_match=if_match,
            item_id=requisition_item_id,
            reason_code=values["reason_code"],
            reason=values["reason"],
            replacement=DraftLineInput(**values["replacement"]),
            document_ids=tuple(values["document_ids"]),
            request_id=get_request_id(request),
        )
        return self._execute(
            lambda: public.replace_requisition_line(command, actor=self.acting_user).requisition,
            project=self._requisition_response,
        )


class RequisitionItemResourceReleaseAPIView(_RequisitionEvidenceAPIView):
    """Remove a resource registered against a requisition line by mistake; the audit trail keeps it."""

    schema_tags = ("Procurement",)
    post_contract = OperationContract(
        request=RequisitionCorrectionInputSerializer,
        success=ResponseContract.empty("RequisitionItemResourceReleased", status_code=204),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_post(self, request, requisition_item_id: int, allocation_id: int, *args, **kwargs):
        self._require_user_write()
        serializer, error = self.validate_request(serializer_class=RequisitionCorrectionInputSerializer)
        if error is not None:
            return error
        command = ReleaseAllocationInput(
            requisition_item_id=requisition_item_id,
            allocation_id=allocation_id,
            reason=serializer.validated_data["reason"],
            document_ids=tuple(serializer.validated_data["document_ids"]),
            request_id=get_request_id(request),
        )
        return self._execute(
            lambda: public.release_requisition_allocation(command, actor=self.acting_user), delete=True
        )


class GoodsDeliveryRecordAPIView(_RequisitionEvidenceAPIView):
    """Record one delivery covering several requisitions: one goods receipt each, all or nothing, evidence included.

    Sent as multipart form data: the proof of delivery is sent once and filed on every requisition in the same
    transaction as the receipts.
    """

    parser_classes = [MultiPartParser, FormParser]
    schema_tags = ("Procurement",)
    post_contract = OperationContract(
        request=DeliveryUploadSerializer,
        success=ResponseContract.success(
            "GoodsDeliveryReceipts", GoodsReceiptRegisterSerializer, many=True, status_code=201
        ),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_post(self, request, *args, **kwargs):
        self._require_user_write()
        upload, error = self.validate_request(serializer_class=DeliveryUploadSerializer)
        if error is not None:
            return error
        try:
            delivery = json.loads(upload.validated_data["delivery"])
        except ValueError:
            delivery = None
        if not isinstance(delivery, dict):
            raise RequisitionDraftValidationFailed(
                "The delivery must be a JSON object.", details={"delivery": "Not a JSON object."}
            )
        serializer, error = self.validate_request(serializer_class=DeliveryInputSerializer, data=delivery)
        if error is not None:
            return error
        values = serializer.validated_data
        proof = upload.validated_data["file"]
        command = RecordDeliveryInput(
            proof=DeliveryProofInput(
                file=proof,
                filename=proof.name,
                content_type=getattr(proof, "content_type", "") or "application/octet-stream",
                document_type=upload.validated_data["document_type"],
            ),
            received_at=values["received_at"],
            received_by_name=values.get("received_by_name", ""),
            carrier=values.get("carrier", ""),
            delivery_note_number=values.get("delivery_note_number", ""),
            notes=values.get("notes", ""),
            parts=tuple(
                DeliveryPartInput(
                    requisition_id=part["requisition_id"],
                    if_match=part["if_match"],
                    lines=_receipt_lines(part["lines"]),
                    document_ids=tuple(part["document_ids"]),
                )
                for part in values["parts"]
            ),
            request_id=get_request_id(request),
        )
        return self._execute(lambda: public.record_delivery(command, actor=self.acting_user), project=self._project)

    def _project(self, receipts):
        fresh = [
            public.get_goods_receipt(requisition_id=receipt.requisition_id, receipt_id=receipt.pk)
            for receipt in receipts
        ]
        for receipt in fresh:
            receipt.can_receive = True  # the caller just received on each of these requisitions
        response = self.respond(fresh)
        response.status_code = status.HTTP_201_CREATED
        return response


class RequisitionLoanReturnAPIView(_RequisitionEvidenceAPIView):
    """Record that loaned equipment went back to the lender (signed return record required)."""

    if_match_methods = ("post",)

    # Storekeepers receive deliveries and their evidence too.
    requisition_write_capability = Capability.RECEIVE

    schema_tags = ("Procurement",)
    post_contract = _detail_contract(LoanReturnInputSerializer)

    def handle_post(self, request, requisition_id: int, *args, **kwargs):
        self._require_user_write()
        if_match = self._require_if_match(request)
        serializer, error = self.validate_request(serializer_class=LoanReturnInputSerializer)
        if error is not None:
            return error
        values = serializer.validated_data
        command = RecordLoanReturnInput(
            requisition_id=requisition_id,
            if_match=if_match,
            returned_at=values["returned_at"],
            document_ids=tuple(values["document_ids"]),
            notes=values.get("notes", ""),
            request_id=get_request_id(request),
        )
        return self._execute(
            lambda: public.record_loan_return(command, actor=self.acting_user),
            project=self._requisition_response,
        )


class RequisitionAmendOrderAPIView(_RequisitionEvidenceAPIView):
    """Change a committed order (quantities, extra lines); a reason is mandatory and the amendment is numbered."""

    if_match_methods = ("post",)

    schema_tags = ("Procurement",)
    post_contract = _detail_contract(AmendOrderInputSerializer)

    def handle_post(self, request, requisition_id: int, *args, **kwargs):
        self._require_user_write()
        if_match = self._require_if_match(request)
        serializer, error = self.validate_request(serializer_class=AmendOrderInputSerializer)
        if error is not None:
            return error
        values = serializer.validated_data
        command = AmendOrderInput(
            requisition_id=requisition_id,
            if_match=if_match,
            reason=values["reason"],
            lines=tuple(
                AmendLineInput(item_id=line["item_id"], quantity=line["quantity"]) for line in values["lines"]
            ),
            new_lines=tuple(DraftLineInput(**line) for line in values["new_lines"]),
            document_ids=tuple(values["document_ids"]),
            request_id=get_request_id(request),
        )
        return self._execute(
            lambda: public.amend_requisition_order(command, actor=self.acting_user),
            project=self._requisition_response,
        )


class RequisitionRequestApprovalAPIView(_RequisitionEvidenceAPIView):
    """Ask for approval of the draft as it stands now (owner or editor)."""

    if_match_methods = ("post",)

    # The command itself checks who may do this (draft editors, the owner, chosen approvers).
    requisition_write_capability = Capability.READ

    schema_tags = ("Procurement",)
    post_contract = _detail_contract(RequestApprovalInputSerializer)

    def handle_post(self, request, requisition_id: int, *args, **kwargs):
        self._require_user_write()
        if_match = self._require_if_match(request)
        serializer, error = self.validate_request(serializer_class=RequestApprovalInputSerializer)
        if error is not None:
            return error
        command = RequestApprovalInput(
            requisition_id=requisition_id,
            if_match=if_match,
            approver_ids=tuple(serializer.validated_data["approver_ids"]),
            note=serializer.validated_data.get("note", ""),
            request_id=get_request_id(request),
        )
        return self._execute(
            lambda: public.request_requisition_approval(command, actor=self.acting_user),
            project=lambda approval: self._requisition_response(approval.requisition),
        )


class _ApprovalDecisionAPIView(_RequisitionEvidenceAPIView):
    if_match_methods = ("post",)

    # The command itself checks who may do this (draft editors, the owner, chosen approvers).
    requisition_write_capability = Capability.READ
    decision = ""
    schema_tags = ("Procurement",)
    post_contract = _detail_contract(ApprovalDecisionInputSerializer)

    def handle_post(self, request, requisition_id: int, *args, **kwargs):
        self._require_user_write()
        if_match = self._require_if_match(request)
        serializer, error = self.validate_request(serializer_class=ApprovalDecisionInputSerializer)
        if error is not None:
            return error
        command = DecideApprovalInput(
            requisition_id=requisition_id,
            if_match=if_match,
            decision=self.decision,
            reason=serializer.validated_data.get("reason", ""),
            request_id=get_request_id(request),
        )
        return self._execute(
            lambda: public.decide_requisition_approval(command, actor=self.acting_user),
            project=lambda approval: self._requisition_response(approval.requisition),
        )


class RequisitionApproveAPIView(_ApprovalDecisionAPIView):
    """Approve the pending request (not one's own, nor a requisition one owns or edits)."""

    decision = "approved"


class RequisitionRejectAPIView(_ApprovalDecisionAPIView):
    """Reject the pending request with a reason."""

    decision = "rejected"
