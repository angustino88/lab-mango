"""HTTP views for resource auditing and scoped audit sessions."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from drf_api_contracts import OperationContract, ResponseContract
from drf_spectacular.utils import OpenApiParameter
from rest_framework.request import Request
from rest_framework.response import Response

from core.common.api.api_views import AppListAPIView
from core.common.api.pagination import PageNumberQuerySerializer
from core.labs.features.base import CommandAPIView
from core.labs.features.resource_audit import public
from core.labs.features.resource_audit.api.serializers import (
    AuditCatalogQuerySerializer,
    AuditCatalogResponseSerializer,
    AuditScopePreviewQuerySerializer,
    AuditScopePreviewSerializer,
    AuditSessionActionRequestSerializer,
    AuditSessionItemListQuerySerializer,
    AuditSessionItemSerializer,
    AuditSessionListQuerySerializer,
    AuditSessionScanResponseSerializer,
    AuditSessionSerializer,
    AuditSessionSummarySerializer,
    CreateAuditSessionRequestSerializer,
    RecordResourceAuditRequestSerializer,
    RecordSessionScanRequestSerializer,
    ResourceAuditItemSerializer,
    ResourceAuditListQuerySerializer,
    UpdateAuditSessionRequestSerializer,
    UpdateResourceAuditRequestSerializer,
)
from core.users.public import with_entra_access_token

IDEMPOTENCY_KEY_HEADER = "Idempotency-Key"
IDEMPOTENCY_REPLAYED_HEADER = "Idempotency-Replayed"

_IDEMPOTENCY_PARAM = OpenApiParameter(
    name=IDEMPOTENCY_KEY_HEADER,
    type=str,
    location=OpenApiParameter.HEADER,
    required=False,
    description=(
        "Optional replay key, 1 to 128 characters (UUID recommended), scoped to the actor. "
        "Same key and body returns the stored record with Idempotency-Replayed: true; "
        "same key with a different body returns 422 idempotency_key_reuse."
    ),
)


class ResourceAuditAPIView(AppListAPIView, CommandAPIView):
    """Base API view for resource auditing."""

    schema_tags = ("Resource Audit",)


def _parse_csv_list(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def _parse_csv_uuids(raw: str | None) -> tuple[uuid.UUID, ...]:
    parts = _parse_csv_list(raw)
    out: list[uuid.UUID] = []
    for part in parts:
        try:
            out.append(uuid.UUID(part))
        except (ValueError, TypeError) as err:
            raise public.InvalidAuditScopeError(f"Invalid UUID in resource_uids: '{part}'.") from err
    return tuple(out)


def _spec_from_payload(data: Mapping[str, Any], *, from_query: bool = False) -> public.AuditScopeSpec:
    if from_query:
        resource_types = _parse_csv_list(data.get("resource_types"))
        resource_uids = _parse_csv_uuids(data.get("resource_uids"))
    else:
        resource_types = tuple(data.get("resource_types") or ())
        resource_uids = tuple(data.get("resource_uids") or ())

    return public.AuditScopeSpec(
        scope_kind=data["scope_kind"],
        root_building_id=data.get("root_building_id"),
        root_room_id=data.get("root_room_id"),
        root_station_id=data.get("root_station_id"),
        root_bench_id=data.get("root_bench_id"),
        include_descendants=data.get("include_descendants", True),
        include_licenses=data.get("include_licenses", True),
        resource_types=resource_types,
        department_id=data.get("department_id"),
        group_id=data.get("group_id"),
        owner_id=data.get("owner_id"),
        equipment_category_id=data.get("equipment_category_id"),
        equipment_kind_id=data.get("equipment_kind_id"),
        bench_group_id=data.get("bench_group_id"),
        license_category_id=data.get("license_category_id"),
        include_inactive=data.get("include_inactive", False),
        resource_uids=resource_uids,
        source_session_id=data.get("source_session_id"),
    )


class ResourceAuditByUidView(ResourceAuditAPIView):
    """List or record ad-hoc audits for a resource identified by immutable UUID."""

    authentication_classes = with_entra_access_token()

    get_contract = OperationContract(
        query=PageNumberQuerySerializer,
        success=ResponseContract.paginated("ResourceAuditListByUid", ResourceAuditItemSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )
    post_contract = OperationContract(
        request=RecordResourceAuditRequestSerializer,
        success=ResponseContract.created("ResourceAuditItemByUid", ResourceAuditItemSerializer),
        parameters=[_IDEMPOTENCY_PARAM],
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        validation_error=ResponseContract.problem(422),
    )

    def handle_get(self, request: Request, uid: uuid.UUID, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: public.list_audits_by_uid(uid))

    def handle_post(self, request: Request, uid: uuid.UUID, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request(serializer_class=RecordResourceAuditRequestSerializer)
        if error is not None:
            return error
        if serializer is None:
            return self.respond_problem("bad_request")
        data = serializer.validated_data
        cmd = public.RecordAuditByUidInput(
            uid=uid,
            result=data["result"],
            remarks=data.get("remarks", ""),
            audited_at=data.get("audited_at"),
        )
        idempotency_key = request.headers.get(IDEMPOTENCY_KEY_HEADER)
        if idempotency_key is None:
            return self._execute(lambda: public.record_audit_by_uid(cmd, actor=self.acting_user))
        return self._execute(
            lambda: public.record_audit_by_uid_once(cmd, actor=self.acting_user, idempotency_key=idempotency_key),
            project=self._recorded_response,
        )

    def _recorded_response(self, recorded: public.RecordedAudit) -> Response:
        response = self.respond(recorded.audit)
        if recorded.replayed:
            response[IDEMPOTENCY_REPLAYED_HEADER] = "true"
        return response


class AllResourceAuditListAPIView(ResourceAuditAPIView):
    """Query and filter audits across all lab resources."""

    get_contract = OperationContract(
        query=ResourceAuditListQuerySerializer,
        success=ResponseContract.paginated("AllResourceAuditList", ResourceAuditItemSerializer),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        filters, error = self.validate_query()
        if error is not None:
            return error
        clean_filters = {k: v for k, v in (filters or {}).items() if k not in ("page", "page_size")}
        return self._execute(lambda: public.list_all_resource_audits(**clean_filters))


class ResourceAuditDetailAPIView(ResourceAuditAPIView):
    """Retrieve, update, or delete a single audit entry."""

    get_contract = OperationContract(
        success=ResponseContract.success("ResourceAuditDetail", ResourceAuditItemSerializer),
        not_found=ResponseContract.not_found(),
    )
    patch_contract = OperationContract(
        request=UpdateResourceAuditRequestSerializer,
        success=ResponseContract.success("ResourceAuditDetail", ResourceAuditItemSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
        validation_error=ResponseContract.problem(422),
    )
    delete_contract = OperationContract(
        success=ResponseContract.no_content(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
    )

    def handle_get(self, request: Request, audit_id: int, *args: Any, **kwargs: Any) -> Response:
        def _get():
            audit = public.get_resource_audit(audit_id)
            if not audit:
                raise public.ResourceAuditNotFoundError(f"Audit {audit_id} not found.")
            return audit

        return self._execute(_get)

    def handle_patch(self, request: Request, audit_id: int, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request(serializer_class=UpdateResourceAuditRequestSerializer)
        if error is not None:
            return error
        if serializer is None:
            return self.respond_problem("bad_request")
        data = serializer.validated_data
        cmd = public.UpdateResourceAuditInput(
            audit_id=audit_id,
            result=data.get("result"),
            remarks=data.get("remarks"),
            audited_at=data.get("audited_at"),
        )
        return self._execute(lambda: public.update_resource_audit(cmd, actor=self.acting_user))

    def handle_delete(self, request: Request, audit_id: int, *args: Any, **kwargs: Any) -> Response:
        return self._execute(
            lambda: public.delete_resource_audit(audit_id, actor=self.acting_user),
            delete=True,
        )


class AuditCatalogAPIView(ResourceAuditAPIView):
    """Cursor-paged catalog v2 of every auditable resource for offline scanning & scoped sessions."""

    authentication_classes = with_entra_access_token()

    get_contract = OperationContract(
        query=AuditCatalogQuerySerializer,
        success=ResponseContract.documented(200, AuditCatalogResponseSerializer),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        if "page" in request.query_params:
            return self.respond_problem(
                "bad_request",
                code="invalid_query",
                errors={"page": ["The catalog uses cursor paging; send cursor instead of page."]},
            )
        query, error = self.validate_query()
        if error is not None:
            return error
        query = query or {}
        try:
            page = public.list_audit_catalog(
                changed_at_gte=query.get("changed_at_gte"),
                cursor=query.get("cursor"),
                page_size=query.get("page_size", public.CATALOG_PAGE_SIZE_DEFAULT),
            )
        except public.InvalidCatalogCursorError as exc:
            return self.respond_problem("bad_request", code=exc.code, errors={"cursor": [str(exc)]})
        output = AuditCatalogResponseSerializer(
            {
                "data": page.items,
                "meta": {
                    "pagination": {
                        "count": None,
                        "page_size": page.page_size,
                        "next_cursor": page.next_cursor,
                        "previous_cursor": None,
                    },
                    "server_time": page.server_time,
                },
            }
        )
        return Response(output.data)


# --- Audit Sessions ----------------------------------------------------------------------------------------


class AuditSessionPreviewAPIView(ResourceAuditAPIView):
    """Dry-run scope preview before starting an AuditSession."""

    authentication_classes = with_entra_access_token()

    get_contract = OperationContract(
        query=AuditScopePreviewQuerySerializer,
        success=ResponseContract.success("AuditScopePreviewDetail", AuditScopePreviewSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        validation_error=ResponseContract.problem(422),
    )

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: public.preview_audit_scope(_spec_from_payload(query or {}, from_query=True)))


class AuditSessionListCreateAPIView(ResourceAuditAPIView):
    """List audit sessions or create & snapshot a new scoped audit session."""

    authentication_classes = with_entra_access_token()

    get_contract = OperationContract(
        query=AuditSessionListQuerySerializer,
        success=ResponseContract.paginated("AuditSessionList", AuditSessionSerializer),
        bad_request=ResponseContract.bad_request(),
    )
    post_contract = OperationContract(
        request=CreateAuditSessionRequestSerializer,
        success=ResponseContract.created("AuditSessionCreate", AuditSessionSerializer),
        parameters=[_IDEMPOTENCY_PARAM],
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        validation_error=ResponseContract.problem(422),
    )

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        filters, error = self.validate_query()
        if error is not None:
            return error
        clean_filters = {k: v for k, v in (filters or {}).items() if k not in ("page", "page_size")}
        return self._execute(lambda: public.list_audit_sessions(**clean_filters))

    def handle_post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request(serializer_class=CreateAuditSessionRequestSerializer)
        if error is not None:
            return error
        if serializer is None:
            return self.respond_problem("bad_request")
        data = serializer.validated_data
        cmd = public.CreateAuditSessionInput(
            scope=_spec_from_payload(data, from_query=False),
            title=data.get("title", ""),
            notes=data.get("notes", ""),
            idempotency_key=request.headers.get(IDEMPOTENCY_KEY_HEADER),
        )
        return self._execute(
            lambda: public.create_audit_session(cmd, actor=self.acting_user),
            project=self._created_response,
        )

    def _created_response(self, created: public.CreatedAuditSession) -> Response:
        response = self.respond(created.session)
        if created.replayed:
            response[IDEMPOTENCY_REPLAYED_HEADER] = "true"
        return response


class AuditSessionDetailAPIView(ResourceAuditAPIView):
    """Retrieve or update an AuditSession."""

    authentication_classes = with_entra_access_token()

    get_contract = OperationContract(
        success=ResponseContract.success("AuditSessionDetail", AuditSessionSerializer),
        not_found=ResponseContract.not_found(),
    )
    patch_contract = OperationContract(
        request=UpdateAuditSessionRequestSerializer,
        success=ResponseContract.success("AuditSessionDetail", AuditSessionSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
        validation_error=ResponseContract.problem(422),
    )

    def handle_get(self, request: Request, session_id: int, *args: Any, **kwargs: Any) -> Response:
        return self._execute(lambda: public.get_audit_session(session_id))

    def handle_patch(self, request: Request, session_id: int, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request(serializer_class=UpdateAuditSessionRequestSerializer)
        if error is not None:
            return error
        if serializer is None:
            return self.respond_problem("bad_request")
        data = serializer.validated_data
        cmd = public.UpdateAuditSessionInput(
            session_id=session_id,
            title=data.get("title"),
            notes=data.get("notes"),
        )
        return self._execute(lambda: public.update_audit_session(cmd, actor=self.acting_user))


class AuditSessionSummaryAPIView(ResourceAuditAPIView):
    """Retrieve live summary + per-type breakdown for an AuditSession."""

    authentication_classes = with_entra_access_token()

    get_contract = OperationContract(
        success=ResponseContract.success("AuditSessionSummaryDetail", AuditSessionSummarySerializer),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request: Request, session_id: int, *args: Any, **kwargs: Any) -> Response:
        def _summary():
            public.get_audit_session(session_id)
            return public.get_session_summary(session_id)

        return self._execute(_summary)


class AuditSessionItemListAPIView(ResourceAuditAPIView):
    """List expected and unexpected items in an AuditSession."""

    authentication_classes = with_entra_access_token()

    get_contract = OperationContract(
        query=AuditSessionItemListQuerySerializer,
        success=ResponseContract.paginated("AuditSessionItemList", AuditSessionItemSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request: Request, session_id: int, *args: Any, **kwargs: Any) -> Response:
        filters, error = self.validate_query()
        if error is not None:
            return error
        clean_filters = {k: v for k, v in (filters or {}).items() if k not in ("page", "page_size")}
        return self._execute(lambda: public.list_audit_session_items(session_id, **clean_filters))


class AuditSessionScanCreateAPIView(ResourceAuditAPIView):
    """Record a scan/verdict inside an active AuditSession."""

    authentication_classes = with_entra_access_token()

    post_contract = OperationContract(
        request=RecordSessionScanRequestSerializer,
        success=ResponseContract.created("AuditSessionScanCreate", AuditSessionScanResponseSerializer),
        parameters=[_IDEMPOTENCY_PARAM],
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
        validation_error=ResponseContract.problem(422),
    )

    def handle_post(self, request: Request, session_id: int, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request(serializer_class=RecordSessionScanRequestSerializer)
        if error is not None:
            return error
        if serializer is None:
            return self.respond_problem("bad_request")
        data = serializer.validated_data
        cmd = public.RecordSessionScanInput(
            session_id=session_id,
            resource_uid=data["resource_uid"],
            result=data["result"],
            remarks=data.get("remarks", ""),
            audited_at=data.get("audited_at"),
            idempotency_key=request.headers.get(IDEMPOTENCY_KEY_HEADER),
        )
        return self._execute(
            lambda: public.record_session_scan(cmd, actor=self.acting_user),
            project=self._scan_response,
        )

    def _scan_response(self, recorded: public.RecordedSessionScan) -> Response:
        response = self.respond(
            {
                "audit": recorded.audit,
                "item": recorded.item,
                "summary": recorded.summary,
            }
        )
        if recorded.replayed:
            response[IDEMPOTENCY_REPLAYED_HEADER] = "true"
        return response


class AuditSessionCompleteActionAPIView(ResourceAuditAPIView):
    """Complete an AuditSession (ACT-1 action: marks remaining pending items MISSING)."""

    authentication_classes = with_entra_access_token()

    post_contract = OperationContract(
        request=AuditSessionActionRequestSerializer,
        success=ResponseContract.success("AuditSessionCompleteAction", AuditSessionSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
        validation_error=ResponseContract.problem(422),
    )

    def handle_post(self, request: Request, session_id: int, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request(serializer_class=AuditSessionActionRequestSerializer)
        if error is not None:
            return error
        if serializer is None:
            return self.respond_problem("bad_request")
        data = serializer.validated_data
        cmd = public.CompleteAuditSessionInput(session_id=session_id, notes=data.get("notes"))
        return self._execute(lambda: public.complete_audit_session(cmd, actor=self.acting_user))


class AuditSessionCancelActionAPIView(ResourceAuditAPIView):
    """Cancel an AuditSession (ACT-1 action: locks session, keeps recorded audits)."""

    authentication_classes = with_entra_access_token()

    post_contract = OperationContract(
        request=AuditSessionActionRequestSerializer,
        success=ResponseContract.success("AuditSessionCancelAction", AuditSessionSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
        validation_error=ResponseContract.problem(422),
    )

    def handle_post(self, request: Request, session_id: int, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request(serializer_class=AuditSessionActionRequestSerializer)
        if error is not None:
            return error
        if serializer is None:
            return self.respond_problem("bad_request")
        data = serializer.validated_data
        cmd = public.CancelAuditSessionInput(session_id=session_id, notes=data.get("notes"))
        return self._execute(lambda: public.cancel_audit_session(cmd, actor=self.acting_user))
