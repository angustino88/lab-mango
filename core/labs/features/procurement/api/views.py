from django.http import FileResponse, HttpResponse
from drf_api_contracts import OperationContract, ResponseContract
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from core.common.api.api_views import AppListAPIView
from core.common.api.correlation import get_request_id
from core.common.api.pagination import PageNumberQuerySerializer
from core.labs.features.base import CommandAPIView, FeatureAPIView
from core.labs.features.base.access import FINANCE_ACCESS
from core.labs.features.procurement import public
from core.labs.features.procurement.api.pdf_records import (
    render_goods_receipt_pdf,
    render_purchase_request_pdf,
    request_number,
)
from core.labs.features.procurement.api.serializers import (
    DraftLineInputSerializer,
    DraftLinePatchInputSerializer,
    PurchaseAuditEventSerializer,
    PurchaseAuditIntegritySerializer,
    PurchaseDetailSerializer,
    PurchaseDocumentSerializer,
    PurchaseDocumentUploadSerializer,
    PurchaseDraftHeaderInputSerializer,
    PurchaseDraftHeaderOutputSerializer,
    PurchaseItemDetailSerializer,
    PurchaseItemReadSerializer,
    PurchaseItemResourceCreateSerializer,
    PurchaseItemResourceSerializer,
    PurchaseItemSerializer,
    PurchasePriceRevisionInputSerializer,
    PurchasePriorityOptionSerializer,
    PurchasePriorityQuerySerializer,
    PurchaseReceiptInputSerializer,
    PurchaseReceiptSerializer,
    PurchaseReferencesInputSerializer,
    PurchaseSerializer,
    PurchaseStatusTransitionInputSerializer,
    PurchaseTransactionSerializer,
    PurchaseTransactionWriteSerializer,
    PurchaseVoidInputSerializer,
)
from core.labs.features.procurement.exceptions import PurchaseETagRequired, PurchaseMachineWriteForbidden
from core.labs.features.procurement.public import (
    CreateDraftLineInput,
    CreatePurchaseInput,
    CreatePurchaseItemInput,
    CreatePurchaseItemResourceInput,
    CreatePurchaseTransactionInput,
    DeleteDraftLineInput,
    DraftLineInput,
    LinePriceInput,
    PurchaseLineInput,
    ReceiptLineInput,
    RecordGoodsReceiptInput,
    RevisePurchasePricingInput,
    TransitionPurchaseStatusInput,
    UpdateDraftLineInput,
    UpdatePurchaseDraftInput,
    UpdatePurchaseReferencesInput,
    UploadPurchaseDocumentInput,
    VoidGoodsReceiptInput,
    VoidPurchaseDocumentInput,
)


class ProcurementAPIView(AppListAPIView, CommandAPIView):
    # Reads and writes: lab coordinators and admins (owner decision 2026-11-11), and API keys.
    permission_classes = FINANCE_ACCESS


class PurchasePriorityOptionsAPIView(FeatureAPIView):
    schema_tags = ("Procurement",)
    permission_classes = FINANCE_ACCESS
    get_contract = OperationContract(
        query=PurchasePriorityQuerySerializer,
        success=ResponseContract.success("PurchasePriorityOptions", PurchasePriorityOptionSerializer, many=True),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request, *args, **kwargs):
        query = PurchasePriorityQuerySerializer(data=request.query_params, context={"request": request})
        if not query.is_valid():
            return self.respond_problem("bad_request", code="invalid_query", errors=query.errors)
        include_inactive = query.validated_data.get("include_inactive") == "true"
        return self.respond(PurchasePriorityOptionSerializer(
            public.list_purchase_priorities(include_inactive=include_inactive), many=True
        ).data)


class PurchaseDetailAPIView(ProcurementAPIView):
    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        success=ResponseContract.success("PurchaseDetail", PurchaseDetailSerializer),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request, purchase_id: int, *args, **kwargs):
        return self._execute(
            lambda: public.get_purchase(purchase_id=purchase_id),
            project=lambda purchase: self._detail_response(purchase),
        )

    def _detail_response(self, purchase):
        response = self.respond(purchase)
        response["ETag"] = public.purchase_etag(purchase)
        return response


class PurchaseDraftHeaderAPIView(ProcurementAPIView):
    schema_tags = ("Procurement",)
    patch_contract = OperationContract(
        request=PurchaseDraftHeaderInputSerializer,
        success=ResponseContract.success("PurchaseDraftHeader", PurchaseDraftHeaderOutputSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_patch(self, request, purchase_id: int, *args, **kwargs):
        self._require_user_write()
        if "If-Match" not in request.headers:
            raise PurchaseETagRequired("If-Match is required for this operation.")
        serializer, error = self.validate_request(serializer_class=PurchaseDraftHeaderInputSerializer, partial=True)
        if error is not None:
            return error
        result = self._execute(
            lambda: public.update_purchase_draft(
                UpdatePurchaseDraftInput(
                    purchase_id=purchase_id,
                    if_match=request.headers.get("If-Match"),
                    changes=serializer.validated_data,
                    request_id=get_request_id(request),
                ),
                actor=self.acting_user,
            ),
            project=lambda purchase: self._draft_response(purchase),
        )
        return result

    def _draft_response(self, purchase):
        response = self.respond(purchase)
        response["ETag"] = public.purchase_etag(purchase)
        return response

    def _require_user_write(self):
        if self.acting_user is None:
            raise PurchaseMachineWriteForbidden("API-key writes are not enabled for purchase drafts.")


class PurchaseDraftLineListCreateAPIView(ProcurementAPIView):
    pagination_class = None
    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        success=ResponseContract.success("PurchaseDraftLineList", PurchaseItemDetailSerializer, many=True),
        not_found=ResponseContract.not_found(),
    )
    post_contract = OperationContract(
        request=DraftLineInputSerializer,
        success=ResponseContract.created("PurchaseDraftLine", PurchaseItemDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_get(self, request, purchase_id: int, *args, **kwargs):
        return self._execute(
            lambda: list(public.list_purchase_items(purchase_id=purchase_id)[:500]),
            project=lambda rows: PurchaseItemDetailSerializer(rows, many=True).data,
        )

    def handle_post(self, request, purchase_id: int, *args, **kwargs):
        self._require_user_write()
        serializer, error = self.validate_request(serializer_class=DraftLineInputSerializer)
        if error is not None:
            return error
        command = CreateDraftLineInput(
            purchase_id=purchase_id,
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
            raise PurchaseMachineWriteForbidden("API-key writes are not enabled for purchase drafts.")

    def _item_response(self, item):
        from rest_framework.response import Response

        response = Response(PurchaseItemDetailSerializer(item).data, status=status.HTTP_201_CREATED)
        response["ETag"] = public.item_etag(item)
        response["Location"] = f"/api/purchase-items/{item.pk}"
        return response


class PurchaseDraftLineDetailAPIView(ProcurementAPIView):
    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        success=ResponseContract.success("PurchaseDraftLine", PurchaseItemDetailSerializer),
        not_found=ResponseContract.not_found(),
    )
    patch_contract = OperationContract(
        request=DraftLinePatchInputSerializer,
        success=ResponseContract.success("PurchaseDraftLine", PurchaseItemDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )
    delete_contract = OperationContract(
        success=ResponseContract.empty("PurchaseDraftLineDeleted", status_code=204),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_get(self, request, purchase_id: int, item_id: int, *args, **kwargs):
        return self._execute(
            lambda: public.get_purchase_item(purchase_id=purchase_id, item_id=item_id),
            project=lambda item: self._detail_response(item),
        )

    def handle_patch(self, request, purchase_id: int, item_id: int, *args, **kwargs):
        self._require_user_write()
        if "If-Match" not in request.headers:
            raise PurchaseETagRequired("If-Match is required for this operation.")
        serializer, error = self.validate_request(serializer_class=DraftLinePatchInputSerializer, partial=True)
        if error is not None:
            return error
        return self._execute(
            lambda: public.update_draft_line(
                UpdateDraftLineInput(
                    purchase_id=purchase_id,
                    item_id=item_id,
                    if_match=request.headers.get("If-Match"),
                    changes=serializer.validated_data,
                    request_id=get_request_id(request),
                ),
                actor=self.acting_user,
            ),
            project=lambda item: self._detail_response(item),
        )

    def handle_delete(self, request, purchase_id: int, item_id: int, *args, **kwargs):
        self._require_user_write()
        if "If-Match" not in request.headers:
            raise PurchaseETagRequired("If-Match is required for this operation.")
        response = self._execute(
            lambda: public.delete_draft_line(
                DeleteDraftLineInput(
                    purchase_id=purchase_id,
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
            raise PurchaseMachineWriteForbidden("API-key writes are not enabled for purchase drafts.")

    def _detail_response(self, item):
        from rest_framework.response import Response

        response = Response(PurchaseItemDetailSerializer(item).data)
        response["ETag"] = public.item_etag(item)
        return response


class PurchaseListCreateAPIView(ProcurementAPIView):
    """List and create procurement purchase orders."""

    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        query=PageNumberQuerySerializer,
        success=ResponseContract.paginated("PurchaseList", PurchaseSerializer),
    )
    post_contract = OperationContract(
        request=PurchaseSerializer,
        success=ResponseContract.created("Purchase", PurchaseSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(public.list_purchases)

    def handle_post(self, request: Request, *args, **kwargs) -> Response:
        serializer, error = self.validate_request(serializer_class=PurchaseSerializer)
        if error is not None:
            return error
        values = serializer.validated_data
        command = CreatePurchaseInput(
            **{key: value for key, value in values.items() if key != "items"},
            items=tuple(PurchaseLineInput(**item) for item in values.get("items", ())),
            request_id=get_request_id(request),
        )
        return self._execute(lambda: public.create_purchase(command, actor=self.acting_user))


class PurchaseItemListCreateAPIView(ProcurementAPIView):
    """List and create allocated purchase cost lines."""

    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        query=PageNumberQuerySerializer,
        success=ResponseContract.paginated("PurchaseItemList", PurchaseItemReadSerializer),
    )
    post_contract = OperationContract(
        request=PurchaseItemSerializer,
        success=ResponseContract.created("PurchaseItem", PurchaseItemReadSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request: Request, purchase_id: int, *args, **kwargs) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: public.list_purchase_items(purchase_id=purchase_id))

    def handle_post(self, request: Request, purchase_id: int, *args, **kwargs) -> Response:
        serializer, error = self.validate_request(serializer_class=PurchaseItemSerializer)
        if error is not None:
            return error
        command = CreatePurchaseItemInput(
            purchase_id=purchase_id, **serializer.validated_data, request_id=get_request_id(request)
        )
        return self._execute(lambda: public.create_purchase_item(command, actor=self.acting_user))


class PurchaseItemResourceListCreateAPIView(ProcurementAPIView):
    """List and allocate physical resources to a purchase line."""

    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        query=PageNumberQuerySerializer,
        success=ResponseContract.paginated(
            "PurchaseItemResourceList",
            PurchaseItemResourceSerializer,
        ),
    )
    post_contract = OperationContract(
        request=PurchaseItemResourceCreateSerializer,
        success=ResponseContract.created("PurchaseItemResource", PurchaseItemResourceSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
    )

    def handle_post(self, request: Request, purchase_item_id: int, *args, **kwargs) -> Response:
        serializer, error = self.validate_request(serializer_class=PurchaseItemResourceCreateSerializer)
        if error is not None:
            return error

        values = serializer.validated_data
        command = CreatePurchaseItemResourceInput(
            purchase_item_id=purchase_item_id,
            resource_type_id=values["resource_type_id"],
            resource_id=values["resource_id"],
            acquisition_price=values["acquisition_price"],
            currency=values.get("currency"),
            request_id=get_request_id(request),
        )
        return self._execute(lambda: public.create_purchase_item_resource(command, actor=self.acting_user))

    def handle_get(self, request: Request, purchase_item_id: int, *args, **kwargs) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: public.list_purchase_item_resources(purchase_item_id=purchase_item_id))


class PurchaseTransactionListCreateAPIView(ProcurementAPIView):
    """List and create purchase payments or refunds."""

    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        query=PageNumberQuerySerializer,
        success=ResponseContract.paginated("PurchaseTransactionList", PurchaseTransactionSerializer),
    )
    post_contract = OperationContract(
        request=PurchaseTransactionWriteSerializer,
        success=ResponseContract.created("PurchaseTransaction", PurchaseTransactionSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request: Request, purchase_id: int, *args, **kwargs) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: public.list_purchase_transactions(purchase_id=purchase_id))

    def handle_post(self, request: Request, purchase_id: int, *args, **kwargs) -> Response:
        serializer, error = self.validate_request(serializer_class=PurchaseTransactionWriteSerializer)
        if error is not None:
            return error
        command = CreatePurchaseTransactionInput(
            purchase_id=purchase_id,
            **serializer.validated_data,
            request_id=get_request_id(request),
        )
        return self._execute(lambda: public.create_purchase_transaction(command, actor=self.acting_user))


# --- Lifecycle, goods receipts, evidence documents, price revisions and audit -------------------------------


class _PurchaseEvidenceAPIView(ProcurementAPIView):
    """Evidence-bearing writes need an attributable person; machine credentials are rejected (as for drafts)."""

    def _require_user_write(self):
        if self.acting_user is None:
            raise PurchaseMachineWriteForbidden("API-key writes are not enabled for purchase evidence and lifecycle.")

    def _require_if_match(self, request):
        if "If-Match" not in request.headers:
            raise PurchaseETagRequired("If-Match is required for this operation.")
        return request.headers.get("If-Match")

    def _purchase_response(self, purchase):
        response = self.respond(public.get_purchase(purchase_id=purchase.pk))
        response["ETag"] = public.purchase_etag(purchase)
        return response


class PurchaseStatusTransitionAPIView(_PurchaseEvidenceAPIView):
    """Move a purchase through its lifecycle: draft -> ordered, or cancel with a reason."""

    schema_tags = ("Procurement",)
    post_contract = OperationContract(
        request=PurchaseStatusTransitionInputSerializer,
        success=ResponseContract.success("PurchaseDetail", PurchaseDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_post(self, request, purchase_id: int, *args, **kwargs):
        self._require_user_write()
        if_match = self._require_if_match(request)
        serializer, error = self.validate_request(serializer_class=PurchaseStatusTransitionInputSerializer)
        if error is not None:
            return error
        command = TransitionPurchaseStatusInput(
            purchase_id=purchase_id, if_match=if_match, request_id=get_request_id(request), **serializer.validated_data
        )
        return self._execute(
            lambda: public.transition_purchase_status(command, actor=self.acting_user),
            project=self._purchase_response,
        )


class PurchaseReferencesAPIView(_PurchaseEvidenceAPIView):
    """Record company-side references (request/ticket number, PO number, vendor) once the request was sent."""

    schema_tags = ("Procurement",)
    post_contract = OperationContract(
        request=PurchaseReferencesInputSerializer,
        success=ResponseContract.success("PurchaseDetail", PurchaseDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_post(self, request, purchase_id: int, *args, **kwargs):
        self._require_user_write()
        if_match = self._require_if_match(request)
        serializer, error = self.validate_request(serializer_class=PurchaseReferencesInputSerializer)
        if error is not None:
            return error
        command = UpdatePurchaseReferencesInput(
            purchase_id=purchase_id, if_match=if_match, request_id=get_request_id(request), **serializer.validated_data
        )
        return self._execute(
            lambda: public.update_purchase_references(command, actor=self.acting_user),
            project=self._purchase_response,
        )


class PurchaseDocumentListCreateAPIView(_PurchaseEvidenceAPIView):
    """List (including voided) and upload evidence documents of a purchase."""

    pagination_class = None
    parser_classes = [MultiPartParser, FormParser]
    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        success=ResponseContract.success("PurchaseDocumentList", PurchaseDocumentSerializer, many=True),
        not_found=ResponseContract.not_found(),
    )
    post_contract = OperationContract(
        request=PurchaseDocumentUploadSerializer,
        success=ResponseContract.created("PurchaseDocument", PurchaseDocumentSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_get(self, request, purchase_id: int, *args, **kwargs):
        return self._execute(
            lambda: list(public.list_purchase_documents(purchase_id=purchase_id)[:500]),
        )

    def handle_post(self, request, purchase_id: int, *args, **kwargs):
        self._require_user_write()
        serializer, error = self.validate_request(
            serializer_class=PurchaseDocumentUploadSerializer, data=_typed_upload_fields(request.data)
        )
        if error is not None:
            return error
        values = serializer.validated_data
        upload = values["file"]
        command = UploadPurchaseDocumentInput(
            purchase_id=purchase_id,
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
            lambda: public.upload_purchase_document(command, actor=self.acting_user),
        )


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
class PurchaseDocumentDownloadAPIView(ProcurementAPIView):
    """Download an evidence document (voided documents stay downloadable for audit)."""

    def handle_get(self, request, purchase_id: int, document_id: int, *args, **kwargs):
        document, handle = public.open_verified_purchase_document(purchase_id=purchase_id, document_id=document_id)
        response = FileResponse(
            handle, as_attachment=True, filename=document.original_filename, content_type=document.content_type
        )
        response["X-Content-SHA256"] = document.sha256
        response["X-Content-Type-Options"] = "nosniff"
        return response


class PurchaseDocumentVoidAPIView(_PurchaseEvidenceAPIView):
    """Void (never delete) a document recorded by mistake; a reason is mandatory."""

    schema_tags = ("Procurement",)
    post_contract = OperationContract(
        request=PurchaseVoidInputSerializer,
        success=ResponseContract.success("PurchaseDocument", PurchaseDocumentSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_post(self, request, purchase_id: int, document_id: int, *args, **kwargs):
        self._require_user_write()
        serializer, error = self.validate_request(serializer_class=PurchaseVoidInputSerializer)
        if error is not None:
            return error
        command = VoidPurchaseDocumentInput(
            purchase_id=purchase_id,
            document_id=document_id,
            reason=serializer.validated_data["reason"],
            request_id=get_request_id(request),
        )
        return self._execute(
            lambda: public.void_purchase_document(command, actor=self.acting_user),
        )


class PurchaseReceiptListCreateAPIView(_PurchaseEvidenceAPIView):
    """List goods receipts (GRN) and record a delivery against the purchase order."""

    pagination_class = None
    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        success=ResponseContract.success("PurchaseReceiptList", PurchaseReceiptSerializer, many=True),
        not_found=ResponseContract.not_found(),
    )
    post_contract = OperationContract(
        request=PurchaseReceiptInputSerializer,
        success=ResponseContract.created("PurchaseReceipt", PurchaseReceiptSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_get(self, request, purchase_id: int, *args, **kwargs):
        return self._execute(
            lambda: list(public.list_purchase_receipts(purchase_id=purchase_id)[:500]),
        )

    def handle_post(self, request, purchase_id: int, *args, **kwargs):
        self._require_user_write()
        if_match = self._require_if_match(request)
        serializer, error = self.validate_request(serializer_class=PurchaseReceiptInputSerializer)
        if error is not None:
            return error
        values = serializer.validated_data
        command = RecordGoodsReceiptInput(
            purchase_id=purchase_id,
            if_match=if_match,
            received_at=values["received_at"],
            lines=tuple(
                ReceiptLineInput(
                    item_id=line["item_id"],
                    quantity_accepted=line["quantity_accepted"],
                    quantity_rejected=line.get("quantity_rejected", 0),
                    serial_numbers=tuple(line.get("serial_numbers", ())),
                    condition_notes=line.get("condition_notes", ""),
                    discrepancy=line.get("discrepancy", "none"),
                    received_description=line.get("received_description", ""),
                )
                for line in values["lines"]
            ),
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
        fresh = public.get_purchase_receipt(purchase_id=receipt.purchase_id, receipt_id=receipt.pk)
        response = self.respond(fresh)
        response["ETag"] = public.purchase_etag(receipt.purchase)
        return response


class PurchaseReceiptDetailAPIView(ProcurementAPIView):
    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        success=ResponseContract.success("PurchaseReceipt", PurchaseReceiptSerializer),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request, purchase_id: int, receipt_id: int, *args, **kwargs):
        return self._execute(
            lambda: public.get_purchase_receipt(purchase_id=purchase_id, receipt_id=receipt_id),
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
class PurchaseReceiptRecordAPIView(ProcurementAPIView):
    """Printable goods-receipt record (PDF) for the delivering and receiving parties to sign."""

    def handle_get(self, request, purchase_id: int, receipt_id: int, *args, **kwargs):
        receipt = public.get_purchase_receipt(purchase_id=purchase_id, receipt_id=receipt_id)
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
                description="Bilingual purchase request form to send to company procurement",
            ),
            401: ResponseContract.unauthorized().schema,
            403: ResponseContract.problem(403).schema,
            404: ResponseContract.problem(404).schema,
        },
    ),
)
class PurchaseRequestFormAPIView(ProcurementAPIView):
    """Printable purchase request (phiếu đề nghị mua hàng) the lab sends to the company's procurement."""

    def handle_get(self, request, purchase_id: int, *args, **kwargs):
        purchase = public.get_purchase(purchase_id=purchase_id)
        lines = public.list_purchase_request_lines(purchase)
        fingerprint = public.purchase_request_fingerprint(purchase, lines)
        content = render_purchase_request_pdf(
            purchase=purchase, items=lines, fingerprint=fingerprint, generated_by=self.acting_user
        )
        response = HttpResponse(content, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{request_number(purchase)}.pdf"'
        response["X-Record-Fingerprint"] = fingerprint
        response["Cache-Control"] = "no-store"
        return response


class PurchaseReceiptVoidAPIView(_PurchaseEvidenceAPIView):
    """Reverse a goods receipt recorded by mistake (a reason is mandatory; the receipt stays on record)."""

    schema_tags = ("Procurement",)
    post_contract = OperationContract(
        request=PurchaseVoidInputSerializer,
        success=ResponseContract.success("PurchaseReceipt", PurchaseReceiptSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_post(self, request, purchase_id: int, receipt_id: int, *args, **kwargs):
        self._require_user_write()
        if_match = self._require_if_match(request)
        serializer, error = self.validate_request(serializer_class=PurchaseVoidInputSerializer)
        if error is not None:
            return error
        command = VoidGoodsReceiptInput(
            purchase_id=purchase_id,
            receipt_id=receipt_id,
            if_match=if_match,
            reason=serializer.validated_data["reason"],
            request_id=get_request_id(request),
        )
        return self._execute(
            lambda: public.void_goods_receipt(command, actor=self.acting_user),
            project=self._void_response,
        )

    def _void_response(self, receipt):
        fresh = public.get_purchase_receipt(purchase_id=receipt.purchase_id, receipt_id=receipt.pk)
        response = self.respond(fresh)
        response["ETag"] = public.purchase_etag(receipt.purchase)
        return response


class PurchasePriceRevisionAPIView(_PurchaseEvidenceAPIView):
    """Record prices that became known after ordering (e.g. from the invoice); a reason is mandatory."""

    schema_tags = ("Procurement",)
    post_contract = OperationContract(
        request=PurchasePriceRevisionInputSerializer,
        success=ResponseContract.success("PurchaseDetail", PurchaseDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
    )

    def handle_post(self, request, purchase_id: int, *args, **kwargs):
        self._require_user_write()
        if_match = self._require_if_match(request)
        serializer, error = self.validate_request(serializer_class=PurchasePriceRevisionInputSerializer)
        if error is not None:
            return error
        values = serializer.validated_data
        command = RevisePurchasePricingInput(
            purchase_id=purchase_id,
            if_match=if_match,
            reason=values["reason"],
            total_amount=values.get("total_amount"),
            currency=values.get("currency"),
            lines=tuple(
                LinePriceInput(item_id=line["item_id"], unit_price=line["unit_price"], currency=line.get("currency"))
                for line in values.get("lines", ())
            ),
            request_id=get_request_id(request),
        )
        return self._execute(
            lambda: public.revise_purchase_pricing(command, actor=self.acting_user),
            project=self._purchase_response,
        )


class PurchaseAuditEventListAPIView(ProcurementAPIView):
    """Hash-chained audit trail of every change to the purchase, oldest first."""

    pagination_class = None
    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        success=ResponseContract.success("PurchaseAuditEventList", PurchaseAuditEventSerializer, many=True),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request, purchase_id: int, *args, **kwargs):
        return self._execute(
            lambda: list(public.list_purchase_audit_events(purchase_id=purchase_id)[:2000]),
        )


class PurchaseAuditIntegrityAPIView(ProcurementAPIView):
    """Recompute the audit hash chain and report whether any event was altered, removed or inserted."""

    schema_tags = ("Procurement",)
    get_contract = OperationContract(
        success=ResponseContract.success("PurchaseAuditIntegrity", PurchaseAuditIntegritySerializer),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request, purchase_id: int, *args, **kwargs):
        return self._execute(
            lambda: public.verify_purchase_audit_chain(purchase_id=purchase_id),
        )
