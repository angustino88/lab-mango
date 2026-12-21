"""HTTP adapters of the 5S audit: each handler validates the request and calls one command or one query."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from django.conf import settings
from drf_api_contracts import OperationContract, ResponseContract
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from core.common.api.api_views import AppListAPIView
from core.common.api.strict_json import StandardJSONParser
from core.labs.features.base import CommandAPIView
from core.labs.features.base.access import FIVE_S_AUDIT_ACCESS
from core.labs.features.five_s_audit import application, queries
from core.labs.features.five_s_audit.api.serializers import (
    BeginFiveSAuditRequestSerializer,
    CancelFiveSAuditRequestSerializer,
    CompleteFiveSFixRequestSerializer,
    CreateFiveSScheduleRequestSerializer,
    CreateFiveSTemplateRequestSerializer,
    EmptyFiveSActionRequestSerializer,
    FiveSAnswerSerializer,
    FiveSAuditDetailSerializer,
    FiveSAuditListQuerySerializer,
    FiveSAuditSerializer,
    FiveSFixCommentRequestSerializer,
    FiveSFixDetailSerializer,
    FiveSFixListQuerySerializer,
    FiveSFixSerializer,
    FiveSOverviewQuerySerializer,
    FiveSOverviewRowSerializer,
    FiveSPhotoSerializer,
    FiveSReferencePhotoStateSerializer,
    FiveSReportSerializer,
    FiveSScheduleListQuerySerializer,
    FiveSScheduleSerializer,
    FiveSSheetSerializer,
    FiveSTemplateDetailSerializer,
    FiveSTemplateListQuerySerializer,
    FiveSTemplateSerializer,
    FiveSTemplateVersionSerializer,
    FiveSTrendPointSerializer,
    FiveSTrendQuerySerializer,
    RaiseFiveSFixRequestSerializer,
    ReviewFiveSAuditRequestSerializer,
    SaveFiveSAnswerRequestSerializer,
    SetFiveSReferencePhotoRequestSerializer,
    StartFiveSAuditRequestSerializer,
    SubmitFiveSAuditRequestSerializer,
    UpdateFiveSAuditRequestSerializer,
    UpdateFiveSFixRequestSerializer,
    UpdateFiveSPhotoRequestSerializer,
    UpdateFiveSScheduleRequestSerializer,
    UpdateFiveSTemplateRequestSerializer,
    UpdateFiveSTemplateVersionRequestSerializer,
    UploadFiveSPhotoRequestSerializer,
)
from core.users.public import with_entra_access_token


class FiveSAuditAPIView(AppListAPIView, CommandAPIView):
    """Base view of the 5S audit: every Labs role reaches it, each audit decides who may act (D2).

    Entra delegated tokens are accepted so a company laptop or tablet signed in with the company account can run
    audits. The routes answer 404 while ``FIVE_S_AUDIT_ENABLED`` is off.
    """

    schema_tags = ("5S Audit",)
    documents_created_location = True
    permission_classes = FIVE_S_AUDIT_ACCESS
    authentication_classes = with_entra_access_token()

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        if not getattr(settings, "FIVE_S_AUDIT_ENABLED", False):
            raise NotFound()
        super().initial(request, *args, **kwargs)

    def _clean_filters(self, filters: Mapping[str, Any] | None) -> dict[str, Any]:
        return {key: value for key, value in (filters or {}).items() if key not in ("page", "page_size")}


# --- Templates -----------------------------------------------------------------------------------------------


class FiveSTemplateListAPIView(FiveSAuditAPIView):
    """Checklists with their published version (the start dialog picks one); 5S managers add new ones."""

    get_contract = OperationContract(
        query=FiveSTemplateListQuerySerializer,
        success=ResponseContract.paginated("FiveSTemplateList", FiveSTemplateSerializer),
        bad_request=ResponseContract.bad_request(),
    )
    post_contract = OperationContract(
        request=CreateFiveSTemplateRequestSerializer,
        success=ResponseContract.created("FiveSTemplateCreate", FiveSTemplateDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        conflict=ResponseContract.problem(409),
        validation_error=ResponseContract.problem(422),
    )

    def created_location_path(self, payload: Mapping[str, Any]) -> str:
        return f"/api/labs/five-s/templates/{payload['id']}"

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        filters, error = self.validate_query()
        if error is not None:
            return error
        include_inactive = bool((filters or {}).get("include_inactive")) and queries.can_manage(self.acting_user)
        return self._execute(lambda: queries.list_templates(include_inactive=include_inactive))

    def handle_post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request(serializer_class=CreateFiveSTemplateRequestSerializer)
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        command = application.CreateTemplateInput(
            code=data["code"],
            name=data["name"],
            description=data.get("description", ""),
            target_kinds=tuple(data["target_types"]),
        )
        return self._execute(lambda: application.create_template(command, actor=self.acting_user))


class FiveSTemplateDetailAPIView(FiveSAuditAPIView):
    """One checklist with every version; 5S managers rename it, change its target types or switch it off."""

    get_contract = OperationContract(
        success=ResponseContract.success("FiveSTemplateDetail", FiveSTemplateDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )
    patch_contract = OperationContract(
        request=UpdateFiveSTemplateRequestSerializer,
        success=ResponseContract.success("FiveSTemplateDetail", FiveSTemplateDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
        validation_error=ResponseContract.problem(422),
    )

    def handle_get(self, request: Request, template_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: queries.get_template(template_id))

    def handle_patch(self, request: Request, template_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request(serializer_class=UpdateFiveSTemplateRequestSerializer, partial=True)
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        command = application.UpdateTemplateInput(
            template_id=template_id,
            name=data.get("name"),
            description=data.get("description"),
            target_kinds=tuple(data["target_types"]) if "target_types" in data else None,
            is_active=data.get("is_active"),
        )
        return self._execute(lambda: application.update_template(command, actor=self.acting_user))


class FiveSTemplateDraftCreateAPIView(FiveSAuditAPIView):
    """A new draft copied from the published version (one draft at a time)."""

    post_contract = OperationContract(
        request=EmptyFiveSActionRequestSerializer,
        success=ResponseContract.created("FiveSTemplateDraftCreate", FiveSTemplateVersionSerializer),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
    )

    def created_location_path(self, payload: Mapping[str, Any]) -> str:
        return f"/api/labs/five-s/template-versions/{payload['id']}"

    def handle_post(self, request: Request, template_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        _, error = self.validate_request(serializer_class=EmptyFiveSActionRequestSerializer)
        if error is not None:
            return error
        return self._execute(lambda: application.create_draft(template_id, actor=self.acting_user))


class FiveSTemplateVersionDetailAPIView(FiveSAuditAPIView):
    """A version by id; a draft's bands, photo rule and checks can change (the check list is replaced whole)."""

    get_contract = OperationContract(
        success=ResponseContract.success("FiveSTemplateVersionById", FiveSTemplateVersionSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )
    patch_contract = OperationContract(
        request=UpdateFiveSTemplateVersionRequestSerializer,
        success=ResponseContract.success("FiveSTemplateVersionById", FiveSTemplateVersionSerializer),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
        validation_error=ResponseContract.problem(422),
    )

    def handle_get(self, request: Request, version_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: queries.get_version_by_id(version_id))

    def handle_patch(self, request: Request, version_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request(
            serializer_class=UpdateFiveSTemplateVersionRequestSerializer, partial=True
        )
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        checks = None
        if "checks" in data:
            checks = tuple(application.CheckInput(**check) for check in data["checks"])
        command = application.UpdateDraftInput(
            version_id=version_id,
            good_from=data.get("good_from"),
            poor_below=data.get("poor_below"),
            photo_threshold=data.get("photo_threshold"),
            require_overview_photo=data.get("is_overview_photo_required"),
            checks=checks,
        )
        return self._execute(lambda: application.update_draft(command, actor=self.acting_user))


def _version_action_contract(name: str) -> OperationContract:
    return OperationContract(
        request=EmptyFiveSActionRequestSerializer,
        success=ResponseContract.success(name, FiveSTemplateVersionSerializer),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
        validation_error=ResponseContract.problem(422),
    )


class FiveSTemplateVersionPublishActionAPIView(FiveSAuditAPIView):
    """``draft -> published``; the previous published version is retired, new audits use this one."""

    post_contract = _version_action_contract("FiveSTemplateVersionPublishAction")

    def handle_post(self, request: Request, version_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        _, error = self.validate_request(serializer_class=EmptyFiveSActionRequestSerializer)
        if error is not None:
            return error
        return self._execute(lambda: application.publish_version(version_id, actor=self.acting_user))


class FiveSTemplateVersionRetireActionAPIView(FiveSAuditAPIView):
    """Retire a version; ``409 template_in_use`` while an active schedule needs the published one."""

    post_contract = _version_action_contract("FiveSTemplateVersionRetireAction")

    def handle_post(self, request: Request, version_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        _, error = self.validate_request(serializer_class=EmptyFiveSActionRequestSerializer)
        if error is not None:
            return error
        return self._execute(lambda: application.retire_version(version_id, actor=self.acting_user))


class FiveSTemplateVersionAPIView(FiveSAuditAPIView):
    """One template version with its checks in pillar order."""

    get_contract = OperationContract(
        success=ResponseContract.success("FiveSTemplateVersionDetail", FiveSTemplateVersionSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request: Request, template_id: int, version: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: queries.get_template_version(template_id, version))


# --- Overview and audits -------------------------------------------------------------------------------------


class FiveSOverviewAPIView(FiveSAuditAPIView):
    """One row per audited target the caller may see, worst latest band first (AC9)."""

    get_contract = OperationContract(
        query=FiveSOverviewQuerySerializer,
        success=ResponseContract.paginated("FiveSOverview", FiveSOverviewRowSerializer),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        filters, error = self.validate_query()
        if error is not None:
            return error
        data = self._clean_filters(filters)
        return self._execute(
            lambda: queries.list_overview(
                actor=self.acting_user,
                target_kind=data.get("target_type"),
                band=data.get("band"),
                owner_id=data.get("owner_id"),
                overdue=data.get("is_overdue"),
                q=data.get("q"),
            )
        )


class FiveSAuditListCreateAPIView(FiveSAuditAPIView):
    """List the audits the caller may see, or start one (AC1)."""

    get_contract = OperationContract(
        query=FiveSAuditListQuerySerializer,
        success=ResponseContract.paginated("FiveSAuditList", FiveSAuditSerializer),
        bad_request=ResponseContract.bad_request(),
    )
    post_contract = OperationContract(
        request=StartFiveSAuditRequestSerializer,
        success=ResponseContract.created("FiveSAuditCreate", FiveSAuditDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
        validation_error=ResponseContract.problem(422),
    )

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        filters, error = self.validate_query()
        if error is not None:
            return error
        data = self._clean_filters(filters)
        status_filter = data.get("status")
        band = data.get("band")
        return self._execute(
            lambda: queries.list_audits(
                actor=self.acting_user,
                target_kind=data.get("target_type"),
                room_id=data.get("room_id"),
                station_id=data.get("station_id"),
                bench_id=data.get("bench_id"),
                status=[status_filter] if status_filter else None,
                band=[band] if band else None,
                entry_mode=data.get("entry_mode"),
                auditor_id=data.get("auditor_id"),
                q=data.get("q"),
            )
        )

    def handle_post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request(serializer_class=StartFiveSAuditRequestSerializer)
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        command = application.StartAuditInput(
            template_id=data["template_id"],
            entry_mode=data["entry_mode"],
            target_kind=data.get("target_type"),
            target_id=data.get("target_id"),
            target_uid=data.get("target_uid"),
            notes=data.get("notes", ""),
        )
        return self._execute(lambda: application.start_audit(command, actor=self.acting_user))


class FiveSAuditDetailAPIView(FiveSAuditAPIView):
    """Read an audit, or change its notes, walk date or entry mode while it is in progress (I13)."""

    get_contract = OperationContract(
        success=ResponseContract.success("FiveSAuditDetail", FiveSAuditDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )
    patch_contract = OperationContract(
        request=UpdateFiveSAuditRequestSerializer,
        success=ResponseContract.success("FiveSAuditDetail", FiveSAuditDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
        validation_error=ResponseContract.problem(422),
    )

    def handle_get(self, request: Request, audit_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: queries.get_audit(audit_id, actor=self.acting_user))

    def handle_patch(self, request: Request, audit_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request(serializer_class=UpdateFiveSAuditRequestSerializer, partial=True)
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        command = application.UpdateAuditInput(
            audit_id=audit_id,
            notes=data.get("notes"),
            conducted_date=data.get("conducted_date"),
            entry_mode=data.get("entry_mode"),
        )
        return self._execute(lambda: application.update_audit(command, actor=self.acting_user))


class FiveSAuditSheetAPIView(FiveSAuditAPIView):
    """The printable A4 audit sheet (AC12). Reading it changes nothing; the print view calls mark-printed."""

    get_contract = OperationContract(
        success=ResponseContract.success("FiveSAuditSheet", FiveSSheetSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request: Request, audit_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: queries.get_audit_sheet(audit_id, actor=self.acting_user))


class FiveSAuditReportAPIView(FiveSAuditAPIView):
    """The report of an audit (AC11): answers with photos, before and after pairs, previous audit."""

    get_contract = OperationContract(
        success=ResponseContract.success("FiveSAuditReport", FiveSReportSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request: Request, audit_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: queries.get_audit_report(audit_id, actor=self.acting_user))


class FiveSAnswerAPIView(FiveSAuditAPIView):
    """Set one answer (PUT: the whole state; repeating it changes nothing). ``409`` once the audit is closed."""

    put_contract = OperationContract(
        request=SaveFiveSAnswerRequestSerializer,
        success=ResponseContract.success("FiveSAnswerDetail", FiveSAnswerSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
        validation_error=ResponseContract.problem(422),
    )

    def handle_put(self, request: Request, audit_id: int, answer_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request(serializer_class=SaveFiveSAnswerRequestSerializer)
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        command = application.SaveAnswerInput(
            audit_id=audit_id,
            answer_id=answer_id,
            score=data.get("score"),
            not_applicable=data.get("is_not_applicable", False),
            remark=data.get("remark", ""),
        )
        return self._execute(lambda: application.save_answer(command, actor=self.acting_user))


class FiveSAuditPhotoCreateAPIView(FiveSAuditAPIView):
    """Upload one photo as multipart/form-data with one ``file`` part (UPL-1).

    The server reads the capture time from EXIF before re-encoding to JPEG (metadata and GPS dropped), numbers the
    audit's photos P1, P2 by capture time, and attaches the same file once per audit (a repeated upload returns
    the stored photo).
    """

    # The project JSON parser stays first-class so a non-multipart body gets the standard 400/422 answers.
    parser_classes = [MultiPartParser, StandardJSONParser]
    post_contract = OperationContract(
        request=UploadFiveSPhotoRequestSerializer,
        success=ResponseContract.created("FiveSPhotoCreate", FiveSPhotoSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
        payload_too_large=ResponseContract.problem(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE),
        unsupported_media_type=ResponseContract.problem(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE),
        validation_error=ResponseContract.problem(422),
    )

    def created_location_path(self, payload: Mapping[str, Any]) -> str:
        return f"/api/labs/five-s/photos/{payload['id']}"

    def handle_post(self, request: Request, audit_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        if len(request.FILES.getlist("file")) > 1:
            return self.respond_problem(
                "validation_error",
                code="validation_failed",
                errors={"file": ["Send exactly one file part."]},
            )
        serializer, error = self.validate_request(serializer_class=UploadFiveSPhotoRequestSerializer)
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        command = application.AddPhotoInput(
            audit_id=audit_id,
            file=data["file"],
            kind=data.get("kind") or "general",
            answer_id=int(data["answer_id"]) if data.get("answer_id") else None,
            fix_id=int(data["fix_id"]) if data.get("fix_id") else None,
            client_modified_at=data.get("client_modified_at"),
            original_filename=data.get("original_filename") or getattr(data["file"], "name", ""),
            caption=data.get("caption", ""),
            markup=data.get("markup") or [],
        )
        return self._execute(
            lambda: application.add_photo(command, actor=self.acting_user), project=lambda added: added.photo
        )


class FiveSPhotoDetailAPIView(FiveSAuditAPIView):
    """Read a photo, assign it to an answer (paper entry), change its kind, caption or markup, or delete it."""

    get_contract = OperationContract(
        success=ResponseContract.success("FiveSPhotoDetail", FiveSPhotoSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )
    patch_contract = OperationContract(
        request=UpdateFiveSPhotoRequestSerializer,
        success=ResponseContract.success("FiveSPhotoDetail", FiveSPhotoSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
        validation_error=ResponseContract.problem(422),
    )
    delete_contract = OperationContract(
        success=ResponseContract.no_content(),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
    )

    def handle_get(self, request: Request, photo_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: queries.get_photo(photo_id, actor=self.acting_user))

    def handle_patch(self, request: Request, photo_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request(serializer_class=UpdateFiveSPhotoRequestSerializer, partial=True)
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        values: dict[str, Any] = {"photo_id": photo_id}
        if "answer_id" in data:
            values["answer_id"] = data["answer_id"]
        for key in ("kind", "caption", "markup"):
            if key in data:
                values[key] = data[key]
        command = application.UpdatePhotoInput(**values)
        return self._execute(lambda: application.update_photo(command, actor=self.acting_user))

    def handle_delete(self, request: Request, photo_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: application.delete_photo(photo_id, actor=self.acting_user), delete=True)


# --- Actions (ACT-1) -----------------------------------------------------------------------------------------


def _action_contract(name: str, request_serializer: Any) -> OperationContract:
    return OperationContract(
        request=request_serializer,
        success=ResponseContract.success(name, FiveSAuditDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
        validation_error=ResponseContract.problem(422),
    )


class FiveSAuditStartActionAPIView(FiveSAuditAPIView):
    """``scheduled -> in_progress`` (an audit created by a schedule). Already in progress changes nothing."""

    post_contract = _action_contract("FiveSAuditStartAction", BeginFiveSAuditRequestSerializer)

    def handle_post(self, request: Request, audit_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request(serializer_class=BeginFiveSAuditRequestSerializer)
        if error is not None:
            return error
        assert serializer is not None
        entry_mode = serializer.validated_data.get("entry_mode")
        return self._execute(lambda: application.begin_audit(audit_id, actor=self.acting_user, entry_mode=entry_mode))


class FiveSAuditMarkPrintedActionAPIView(FiveSAuditAPIView):
    """Record the first print of the sheet; a reprint changes nothing."""

    post_contract = _action_contract("FiveSAuditMarkPrintedAction", EmptyFiveSActionRequestSerializer)

    def handle_post(self, request: Request, audit_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        _, error = self.validate_request(serializer_class=EmptyFiveSActionRequestSerializer)
        if error is not None:
            return error
        return self._execute(lambda: application.mark_sheet_printed(audit_id, actor=self.acting_user))


class FiveSAuditSubmitActionAPIView(FiveSAuditAPIView):
    """Submit: checks every answer, the photo rule and the walk date, then freezes the scores (AC4)."""

    post_contract = _action_contract("FiveSAuditSubmitAction", SubmitFiveSAuditRequestSerializer)

    def handle_post(self, request: Request, audit_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request(serializer_class=SubmitFiveSAuditRequestSerializer)
        if error is not None:
            return error
        assert serializer is not None
        command = application.SubmitAuditInput(
            audit_id=audit_id, conducted_date=serializer.validated_data.get("conducted_date")
        )
        return self._execute(lambda: application.submit_audit(command, actor=self.acting_user))


class FiveSAuditReviewActionAPIView(FiveSAuditAPIView):
    """Approve, or send back once with a comment (AC5)."""

    post_contract = _action_contract("FiveSAuditReviewAction", ReviewFiveSAuditRequestSerializer)

    def handle_post(self, request: Request, audit_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request(serializer_class=ReviewFiveSAuditRequestSerializer)
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        command = application.ReviewAuditInput(
            audit_id=audit_id, decision=data["decision"], comment=data.get("comment", "")
        )
        return self._execute(lambda: application.review_audit(command, actor=self.acting_user))


class FiveSAuditCancelActionAPIView(FiveSAuditAPIView):
    """Cancel a scheduled or in-progress audit; answers and photos are kept (I6)."""

    post_contract = _action_contract("FiveSAuditCancelAction", CancelFiveSAuditRequestSerializer)

    def handle_post(self, request: Request, audit_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request(serializer_class=CancelFiveSAuditRequestSerializer)
        if error is not None:
            return error
        assert serializer is not None
        command = application.CancelAuditInput(audit_id=audit_id, reason=serializer.validated_data.get("reason", ""))
        return self._execute(lambda: application.cancel_audit(command, actor=self.acting_user))


# --- Fixes ---------------------------------------------------------------------------------------------------


class FiveSFixListAPIView(FiveSAuditAPIView):
    """Fixes the caller may see (operators: all; others: their own and those of audits they read), overdue first."""

    get_contract = OperationContract(
        query=FiveSFixListQuerySerializer,
        success=ResponseContract.paginated("FiveSFixList", FiveSFixSerializer),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        filters, error = self.validate_query()
        if error is not None:
            return error
        data = self._clean_filters(filters)
        status_filter = data.get("status")
        return self._execute(
            lambda: queries.list_fixes(
                actor=self.acting_user,
                status=[status_filter] if status_filter else None,
                overdue=data.get("is_overdue"),
                owner_id=data.get("owner_id"),
                mine=bool(data.get("is_mine")),
                room_id=data.get("room_id"),
                audit_id=data.get("audit_id"),
                kind=data.get("kind"),
                q=data.get("q"),
            )
        )


class FiveSAuditFixCreateAPIView(FiveSAuditAPIView):
    """Raise a fix or red tag from one answer; its owner is told in the app and on Teams."""

    post_contract = OperationContract(
        request=RaiseFiveSFixRequestSerializer,
        success=ResponseContract.created("FiveSFixCreate", FiveSFixDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
        validation_error=ResponseContract.problem(422),
    )

    def created_location_path(self, payload: Mapping[str, Any]) -> str:
        return f"/api/labs/five-s/fixes/{payload['id']}"

    def handle_post(self, request: Request, audit_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request(serializer_class=RaiseFiveSFixRequestSerializer)
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        command = application.RaiseFixInput(
            audit_id=audit_id,
            answer_id=data["answer_id"],
            kind=data.get("kind") or "fix",
            title=data["title"],
            description=data.get("description", ""),
            owner_id=data["owner_id"],
            due_date=data["due_date"],
            resource_uid=data.get("resource_uid"),
        )
        return self._execute(lambda: application.raise_fix(command, actor=self.acting_user))


class FiveSFixDetailAPIView(FiveSAuditAPIView):
    """Read a fix with its photos and history, or change its title, description, owner or due date while open."""

    get_contract = OperationContract(
        success=ResponseContract.success("FiveSFixDetail", FiveSFixDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )
    patch_contract = OperationContract(
        request=UpdateFiveSFixRequestSerializer,
        success=ResponseContract.success("FiveSFixDetail", FiveSFixDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
        validation_error=ResponseContract.problem(422),
    )

    def handle_get(self, request: Request, fix_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: queries.get_fix(fix_id, actor=self.acting_user))

    def handle_patch(self, request: Request, fix_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request(serializer_class=UpdateFiveSFixRequestSerializer, partial=True)
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        command = application.UpdateFixInput(
            fix_id=fix_id,
            title=data.get("title"),
            description=data.get("description"),
            owner_id=data.get("owner_id"),
            due_date=data.get("due_date"),
        )
        return self._execute(lambda: application.update_fix(command, actor=self.acting_user))


def _fix_action_contract(name: str, request_serializer: Any) -> OperationContract:
    return OperationContract(
        request=request_serializer,
        success=ResponseContract.success(name, FiveSFixDetailSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
        validation_error=ResponseContract.problem(422),
    )


class FiveSFixCompleteActionAPIView(FiveSAuditAPIView):
    """``open -> done``: needs an after photo (I8) and, for a red tag, a decision (I10)."""

    post_contract = _fix_action_contract("FiveSFixCompleteAction", CompleteFiveSFixRequestSerializer)

    def handle_post(self, request: Request, fix_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request(serializer_class=CompleteFiveSFixRequestSerializer)
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        command = application.CompleteFixInput(
            fix_id=fix_id, note=data.get("note", ""), red_tag_decision=data.get("red_tag_decision", "")
        )
        return self._execute(lambda: application.complete_fix(command, actor=self.acting_user))


class FiveSFixVerifyActionAPIView(FiveSAuditAPIView):
    """``done -> verified`` by someone other than whoever did the fix (I9)."""

    post_contract = _fix_action_contract("FiveSFixVerifyAction", EmptyFiveSActionRequestSerializer)

    def handle_post(self, request: Request, fix_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        _, error = self.validate_request(serializer_class=EmptyFiveSActionRequestSerializer)
        if error is not None:
            return error
        return self._execute(lambda: application.verify_fix(fix_id, actor=self.acting_user))


class FiveSFixReopenActionAPIView(FiveSAuditAPIView):
    """``done | verified -> open`` with a reason; the owner is told."""

    post_contract = _fix_action_contract("FiveSFixReopenAction", FiveSFixCommentRequestSerializer)

    def handle_post(self, request: Request, fix_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request(serializer_class=FiveSFixCommentRequestSerializer)
        if error is not None:
            return error
        assert serializer is not None
        command = application.FixCommentInput(fix_id=fix_id, comment=serializer.validated_data["comment"])
        return self._execute(lambda: application.reopen_fix(command, actor=self.acting_user))


class FiveSFixCancelActionAPIView(FiveSAuditAPIView):
    """``open -> cancelled`` with a reason."""

    post_contract = _fix_action_contract("FiveSFixCancelAction", FiveSFixCommentRequestSerializer)

    def handle_post(self, request: Request, fix_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request(serializer_class=FiveSFixCommentRequestSerializer)
        if error is not None:
            return error
        assert serializer is not None
        command = application.FixCommentInput(fix_id=fix_id, comment=serializer.validated_data["comment"])
        return self._execute(lambda: application.cancel_fix(command, actor=self.acting_user))


# --- Schedules and trends ------------------------------------------------------------------------------------


class FiveSScheduleListCreateAPIView(FiveSAuditAPIView):
    """5S managers list and add schedules (one active per target and checklist)."""

    get_contract = OperationContract(
        query=FiveSScheduleListQuerySerializer,
        success=ResponseContract.paginated("FiveSScheduleList", FiveSScheduleSerializer),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
    )
    post_contract = OperationContract(
        request=CreateFiveSScheduleRequestSerializer,
        success=ResponseContract.created("FiveSScheduleCreate", FiveSScheduleSerializer),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
        validation_error=ResponseContract.problem(422),
    )

    def created_location_path(self, payload: Mapping[str, Any]) -> str:
        return f"/api/labs/five-s/schedules/{payload['id']}"

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        filters, error = self.validate_query()
        if error is not None:
            return error
        data = self._clean_filters(filters)
        return self._execute(
            lambda: queries.list_schedules(
                actor=self.acting_user,
                is_active=data.get("is_active"),
                target_kind=data.get("target_type"),
                q=data.get("q"),
            )
        )

    def handle_post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request(serializer_class=CreateFiveSScheduleRequestSerializer)
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        command = application.CreateScheduleInput(
            target_kind=data["target_type"],
            target_id=data["target_id"],
            template_id=data["template_id"],
            cadence=data["cadence"],
            start_date=data["start_date"],
            lead_days=data.get("lead_days", 2),
            rotation=tuple(data.get("rotation_user_ids") or ()),
        )
        return self._execute(lambda: application.create_schedule(command, actor=self.acting_user))


class FiveSScheduleDetailAPIView(FiveSAuditAPIView):
    """Read or change a schedule; DELETE switches it off (open scheduled audits stay)."""

    get_contract = OperationContract(
        success=ResponseContract.success("FiveSScheduleDetail", FiveSScheduleSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )
    patch_contract = OperationContract(
        request=UpdateFiveSScheduleRequestSerializer,
        success=ResponseContract.success("FiveSScheduleDetail", FiveSScheduleSerializer),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.problem(409),
        validation_error=ResponseContract.problem(422),
    )
    delete_contract = OperationContract(
        success=ResponseContract.no_content(),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request: Request, schedule_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: queries.get_schedule(schedule_id, actor=self.acting_user))

    def handle_patch(self, request: Request, schedule_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        serializer, error = self.validate_request(serializer_class=UpdateFiveSScheduleRequestSerializer, partial=True)
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        values: dict[str, Any] = {"schedule_id": schedule_id}
        for key in ("cadence", "lead_days", "next_due_date", "is_active"):
            if key in data:
                values[key] = data[key]
        if "rotation_user_ids" in data:
            values["rotation"] = tuple(data["rotation_user_ids"])
        command = application.UpdateScheduleInput(**values)
        return self._execute(lambda: application.update_schedule(command, actor=self.acting_user))

    def handle_delete(self, request: Request, schedule_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: application.deactivate_schedule(schedule_id, actor=self.acting_user), delete=True)


class FiveSTrendAPIView(FiveSAuditAPIView):
    """Scores of one target over time, oldest first (operators and the target's owner)."""

    get_contract = OperationContract(
        query=FiveSTrendQuerySerializer,
        success=ResponseContract.success("FiveSTrend", FiveSTrendPointSerializer, many=True),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        data, error = self.validate_query()
        if error is not None:
            return error
        assert data is not None
        return self._execute(
            lambda: queries.target_trend(
                actor=self.acting_user,
                target_kind=data["target_type"],
                target_id=data["target_id"],
                limit=data.get("limit", 12),
            )
        )


class FiveSFixRaiseTicketActionAPIView(FiveSAuditAPIView):
    """Open a Support Desk ticket for a fix that needs facilities or IT (5S managers); asking again returns it."""

    post_contract = _fix_action_contract("FiveSFixRaiseTicketAction", EmptyFiveSActionRequestSerializer)

    def handle_post(self, request: Request, fix_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        _, error = self.validate_request(serializer_class=EmptyFiveSActionRequestSerializer)
        if error is not None:
            return error
        return self._execute(lambda: application.raise_ticket(fix_id, actor=self.acting_user))


class FiveSReferencePhotoAPIView(FiveSAuditAPIView):
    """The place's reference photo: read it, or replace it (the owner or a 5S manager; multipart, one file)."""

    parser_classes = [MultiPartParser, StandardJSONParser]
    get_contract = OperationContract(
        success=ResponseContract.success("FiveSReferencePhoto", FiveSReferencePhotoStateSerializer),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
    )
    put_contract = OperationContract(
        request=SetFiveSReferencePhotoRequestSerializer,
        success=ResponseContract.success("FiveSReferencePhoto", FiveSReferencePhotoStateSerializer),
        bad_request=ResponseContract.bad_request(),
        forbidden=ResponseContract.forbidden(),
        not_found=ResponseContract.not_found(),
        payload_too_large=ResponseContract.problem(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE),
        unsupported_media_type=ResponseContract.problem(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE),
        validation_error=ResponseContract.problem(422),
    )

    def _kind(self, target_type: str) -> str:
        if target_type not in ("room", "station", "bench"):
            raise NotFound()
        return target_type

    def handle_get(self, request: Request, target_type: str, target_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        kind = self._kind(target_type)
        return self._execute(
            lambda: {
                "reference_photo": queries.get_reference_photo(
                    actor=self.acting_user, target_kind=kind, target_id=target_id
                )
            }
        )

    def handle_put(self, request: Request, target_type: str, target_id: int, *args: Any, **kwargs: Any) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        kind = self._kind(target_type)
        if len(request.FILES.getlist("file")) > 1:
            return self.respond_problem(
                "validation_error", code="validation_failed", errors={"file": ["Send exactly one file part."]}
            )
        serializer, error = self.validate_request(serializer_class=SetFiveSReferencePhotoRequestSerializer)
        if error is not None:
            return error
        assert serializer is not None
        data = serializer.validated_data
        command = application.SetReferencePhotoInput(
            target_kind=kind, target_id=target_id, file=data["file"], caption=data.get("caption", "")
        )
        return self._execute(
            lambda: {"reference_photo": application.set_reference_photo(command, actor=self.acting_user)}
        )
