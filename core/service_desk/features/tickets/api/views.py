"""HTTP transport views for the Service Desk feature."""

from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

from django.http import FileResponse, HttpResponse
from drf_api_contracts import ResponseContract
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from core.common.api.options import OptionsAPIView, OptionsQueryMixin, SizeClass
from core.common.api.pagination import PageNumberQuerySerializer
from core.service_desk.contracts import (
    AttachmentScanStatus,
    CommentVisibility,
)
from core.service_desk.exceptions import (
    AttachmentInfectedError,
    AttachmentRestrictedError,
    AttachmentScanPendingError,
    RecordNotFoundError,
    TicketNotFoundError,
)
from core.service_desk.features.tickets.api.base import (
    TICKET_ETAG,
    ServiceDeskAPIView,
    keyed_operation,
    operation,
    versioned_operation,
    with_ticket_etag,
)
from core.service_desk.features.tickets.api.filters import TICKET_FILTERS, TicketListQuerySerializer
from core.service_desk.features.tickets.api.permissions import IsServiceDeskAdmin, IsServiceDeskAgent
from core.service_desk.features.tickets.api.serializers import (
    AdminCannedResponseCreateSerializer,
    AdminCannedResponseUpdateSerializer,
    AdminCategoryCreateSerializer,
    AdminCategoryUpdateSerializer,
    AdminLabelCreateSerializer,
    AdminLabelUpdateSerializer,
    AdminPriorityCreateSerializer,
    AdminPriorityUpdateSerializer,
    AdminSettingsUpdateSerializer,
    AdminStatusCreateSerializer,
    AdminStatusUpdateSerializer,
    AdminTeamCreateSerializer,
    AdminTeamUpdateSerializer,
    AdminTransitionCreateSerializer,
    AdminTransitionUpdateSerializer,
    AttachmentUploadRequestSerializer,
    CannedResponseListItemSerializer,
    CannedResponseListQuerySerializer,
    CannedResponseSerializer,
    CategorySerializer,
    CommentCreateRequestSerializer,
    CommentUpdateRequestSerializer,
    CsatRequestSerializer,
    LabelSerializer,
    LinkResourceRequestSerializer,
    PrioritySerializer,
    QueueStatsQuerySerializer,
    QueueStatsSerializer,
    ResourceTicketSummarySerializer,
    ServiceDeskPeopleOptionsQuerySerializer,
    ServiceDeskSettingsSerializer,
    StatusOptionsQuerySerializer,
    StatusSerializer,
    StatusTransitionSerializer,
    TeamSerializer,
    TicketActivitySerializer,
    TicketAssignRequestSerializer,
    TicketAttachmentSerializer,
    TicketCommentSerializer,
    TicketCreateRequestSerializer,
    TicketDetailSerializer,
    TicketLinkRequestSerializer,
    TicketLinkSerializer,
    TicketListSerializer,
    TicketResourceLinkSerializer,
    TicketTransitionRequestSerializer,
    TicketUpdateRequestSerializer,
    UnlinkResourceRequestSerializer,
    WatcherRequestSerializer,
    WatcherSerializer,
)
from core.service_desk.features.tickets.application import (
    AddAttachmentInput,
    AddCommentInput,
    AssignTicketInput,
    CreateCannedResponseInput,
    CreateCategoryInput,
    CreateLabelInput,
    CreatePriorityInput,
    CreateStatusInput,
    CreateTeamInput,
    CreateTicketInput,
    CreateTransitionInput,
    DeleteAttachmentInput,
    DeleteCommentInput,
    LinkResourceInput,
    LinkTicketsInput,
    SubmitCsatInput,
    TransitionTicketInput,
    UnlinkResourceInput,
    UnlinkTicketsInput,
    UpdateCannedResponseInput,
    UpdateCategoryInput,
    UpdateCommentInput,
    UpdateLabelInput,
    UpdatePriorityInput,
    UpdateSettingsInput,
    UpdateStatusInput,
    UpdateTeamInput,
    UpdateTicketInput,
    UpdateTransitionInput,
    WatcherInput,
    add_attachment,
    add_comment,
    add_watcher,
    assign_ticket,
    create_canned_response,
    create_category,
    create_label,
    create_priority,
    create_status,
    create_team,
    create_ticket,
    create_transition,
    delete_attachment,
    delete_canned_response,
    delete_category,
    delete_comment,
    delete_label,
    delete_priority,
    delete_team,
    delete_transition,
    link_resource,
    link_tickets,
    list_canned_responses_for,
    remove_watcher,
    render_canned_response,
    submit_csat,
    transition_ticket,
    unlink_resource,
    unlink_tickets,
    update_canned_response,
    update_category,
    update_comment,
    update_label,
    update_priority,
    update_settings,
    update_status,
    update_team,
    update_ticket,
    update_transition,
)
from core.service_desk.features.tickets.application.policies import (
    can_view_internal_notes,
    can_view_restricted_attachments,
    can_view_ticket,
)
from core.service_desk.features.tickets.application.viewer_scope import activities_for_viewer, visible_ticket_ids
from core.service_desk.features.tickets.queries import (
    get_category_options,
    get_config_record,
    get_label_options,
    get_priority_options,
    get_queue_stats,
    get_resource_ticket_summary,
    get_service_desk_people_options,
    get_status_options,
    get_team_options,
    get_ticket_attachment,
    get_ticket_by_key,
    get_ticket_comment,
    get_ticket_link,
    list_tickets,
)
from core.service_desk.models.attachment import TicketAttachment
from core.service_desk.models.canned_response import CannedResponse
from core.service_desk.models.category import TicketCategory
from core.service_desk.models.label import TicketLabel
from core.service_desk.models.priority import TicketPriority
from core.service_desk.models.settings import ServiceDeskSettings
from core.service_desk.models.status import TicketStatus
from core.service_desk.models.team import ServiceDeskTeam
from core.service_desk.models.transition import TicketStatusTransition


class TicketListCreateAPIView(ServiceDeskAPIView):
    """List service desk tickets with rich filtering, or create a new service desk ticket."""

    get_contract = operation("TicketList", TicketListSerializer, query=TicketListQuerySerializer, many=True)
    post_contract = keyed_operation(
        "TicketCreate",
        TicketDetailSerializer,
        request=TicketCreateRequestSerializer,
        created=True,
        parameters=[TICKET_ETAG],
    )

    def created_location_path(self, payload: Mapping[str, Any]) -> str:
        # Ticket routes take the key, not the integer id, so Location must use it to resolve (HTTP-4, audit F11).
        return f"{self.request.path.rstrip('/')}/{quote(str(payload['key']), safe='')}"

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        filters, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: TICKET_FILTERS.apply(list_tickets(request.user), filters))

    def handle_post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        data = serializer.validated_data
        raw_links = data.get("linked_resources", [])
        linked_resources = tuple((item["resource_type"], item["resource_id"]) for item in raw_links)
        cmd = CreateTicketInput(
            subject=data["subject"],
            description=data["description"],
            category_id=data.get("category_id"),
            priority_id=data.get("priority_id"),
            linked_resources=linked_resources,
            assignee_id=data.get("assignee_id"),
            on_behalf_of_id=data.get("on_behalf_of_id"),
            idempotency_key=data.get("idempotency_key"),
            ticket_type=data.get("ticket_type"),
            impact=data.get("impact", ""),
            urgency=data.get("urgency", ""),
            source=data.get("source", "web"),
            external_reference=data.get("external_reference", ""),
            page_path=data.get("page_path", ""),
            client_context=data.get("client_context") or {},
            due_date=data.get("due_date"),
            team_id=data.get("team_id"),
            labels=tuple(data.get("labels", ())),
            label_ids=tuple(data.get("label_ids", ())),
            parent_key=data.get("parent_key"),
            watcher_ids=tuple(data.get("watcher_ids", ())),
        )
        return with_ticket_etag(
            self.keyed_create(
                request,
                lambda: self._execute(
                    lambda: create_ticket(cmd, actor=request.user),
                    project=lambda ticket: get_ticket_by_key(ticket.key, viewer=request.user, include_workflow=True),
                ),
            )
        )


class TicketDetailAPIView(ServiceDeskAPIView):
    """Retrieve full ticket projection or update mutable fields."""

    get_contract = operation("TicketDetail", TicketDetailSerializer, parameters=[TICKET_ETAG])
    patch_contract = versioned_operation("TicketUpdate", TicketDetailSerializer, request=TicketUpdateRequestSerializer)

    def _get_ticket_or_raise(self, key: str):
        ticket = get_ticket_by_key(key, viewer=self.request.user, include_workflow=True)
        if not ticket:
            raise TicketNotFoundError(f"Ticket {key} not found.")
        return ticket

    def handle_get(self, request: Request, key: str, *args: Any, **kwargs: Any) -> Response:
        return with_ticket_etag(self._execute(lambda: self._get_ticket_or_raise(key)))

    def handle_patch(self, request: Request, key: str, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        data = serializer.validated_data
        return self.versioned_write(
            request, key, data.get("version"), lambda version: self._update(key, version, data)
        )

    def _update(self, key: str, version: int | None, data: dict[str, Any]) -> Response:
        assert version is not None  # an edit needs a version: the precondition check answers 428 first
        request = self.request
        cmd = UpdateTicketInput(
            ticket_key=key,
            version=version,
            subject=data.get("subject"),
            description=data.get("description"),
            category_id=data.get("category_id"),
            priority_id=data.get("priority_id"),
            ticket_type=data.get("ticket_type"),
            impact=data.get("impact"),
            urgency=data.get("urgency"),
            external_reference=data.get("external_reference"),
            due_date=data.get("due_date"),
            clear_due_date="due_date" in data and data["due_date"] is None,
            team_id=data.get("team_id"),
            clear_team="team_id" in data and data["team_id"] is None,
            labels=tuple(data["labels"]) if "labels" in data else None,
            label_ids=tuple(data["label_ids"]) if "label_ids" in data else None,
            parent_key=data.get("parent_key") or None,
            clear_parent="parent_key" in data and not data["parent_key"],
        )
        return self._execute(
            lambda: update_ticket(cmd, actor=request.user),
            project=lambda ticket: get_ticket_by_key(ticket.key, viewer=request.user, include_workflow=True),
        )


class TicketAssignAPIView(ServiceDeskAPIView):
    """Assign or reassign a service desk ticket to an agent."""

    post_contract = versioned_operation(
        "TicketAssign", TicketDetailSerializer, request=TicketAssignRequestSerializer, precondition_required=False
    )

    def handle_post(self, request: Request, key: str, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        data = serializer.validated_data

        def assign(version: int | None) -> Response:
            cmd = AssignTicketInput(ticket_key=key, assignee_id=data["assignee_id"], version=version)
            return self._execute(
                lambda: assign_ticket(cmd, actor=request.user),
                project=lambda ticket: get_ticket_by_key(ticket.key, viewer=request.user, include_workflow=True),
            )

        # Assign keeps last-write-wins when neither If-Match nor version is sent (WRT-12, documented).
        return self.versioned_write(request, key, data.get("version"), assign, required=False)


class TicketTransitionAPIView(ServiceDeskAPIView):
    """Execute a validated lifecycle status transition on a ticket."""

    post_contract = versioned_operation(
        "TicketTransition", TicketDetailSerializer, request=TicketTransitionRequestSerializer
    )

    def handle_post(self, request: Request, key: str, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        data = serializer.validated_data
        return self.versioned_write(
            request, key, data.get("version"), lambda version: self._transition(key, version, data)
        )

    def _transition(self, key: str, version: int | None, data: dict[str, Any]) -> Response:
        assert version is not None  # a transition needs a version: the precondition check answers 428 first
        request = self.request
        cmd = TransitionTicketInput(
            ticket_key=key,
            to_status_id=data["to_status_id"],
            version=version,
            reason=data.get("reason", ""),
            resolution_summary=data.get("resolution_summary", ""),
            root_cause=data.get("root_cause", ""),
            resolution_code=data.get("resolution_code", ""),
        )
        return self._execute(
            lambda: transition_ticket(cmd, actor=request.user),
            project=lambda ticket: get_ticket_by_key(ticket.key, viewer=request.user, include_workflow=True),
        )


@extend_schema_view(
    delete=extend_schema(
        deprecated=True,
        description=(
            "Deprecated: use `DELETE /tickets/{key}/resources/{resource_type}/{resource_id}`. This route still reads "
            "the target from the body or query for one release."
        ),
    )
)
class TicketResourceLinkAPIView(ServiceDeskAPIView):
    """Link or unlink a Lab Mango resource on a service desk ticket."""

    legacy_query_params = {"delete": frozenset({"resource_type", "resource_id", "reason"})}
    legacy_body_methods = frozenset({"delete"})

    post_contract = operation(
        "TicketResourceLinkCreate",
        TicketResourceLinkSerializer,
        request=LinkResourceRequestSerializer,
        created=True,
    )
    delete_contract = operation(delete=True, request=UnlinkResourceRequestSerializer)

    def created_location_path(self, payload: Mapping[str, Any]) -> str:
        # There is no route for one linked resource; the ticket detail shows it, so Location points there (HTTP-4, audit F11).
        return self.request.path.rstrip("/").rsplit("/", 1)[0]

    def handle_post(self, request: Request, key: str, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        data = serializer.validated_data
        cmd = LinkResourceInput(
            ticket_key=key,
            resource_type=data["resource_type"],
            resource_id=str(data["resource_id"]),
        )
        return self._execute(lambda: link_resource(cmd, actor=request.user))

    def handle_delete(self, request: Request, key: str, *args: Any, **kwargs: Any) -> Response:
        resource_type = request.data.get("resource_type") or request.query_params.get("resource_type")
        resource_id = request.data.get("resource_id") or request.query_params.get("resource_id")
        reason = request.data.get("reason") or request.query_params.get("reason", "")
        if not resource_type or not resource_id:
            return self.respond_problem(
                "bad_request",
                code="validation_failed",
                detail="resource_type and resource_id are required to unlink a resource.",
            )
        cmd = UnlinkResourceInput(
            ticket_key=key,
            resource_type=resource_type,
            resource_id=str(resource_id),
            reason=reason,
        )
        return self._execute(lambda: unlink_resource(cmd, actor=request.user), delete=True)


class TicketCommentListCreateAPIView(ServiceDeskAPIView):
    """List comments visible to current actor, or post a new comment."""

    get_contract = operation("TicketCommentList", TicketCommentSerializer, query=PageNumberQuerySerializer, many=True)
    post_contract = keyed_operation(
        "TicketCommentCreate", TicketCommentSerializer, request=CommentCreateRequestSerializer, created=True
    )

    def handle_get(self, request: Request, key: str, *args: Any, **kwargs: Any) -> Response:
        ticket = get_ticket_by_key(key, viewer=request.user)
        if not ticket:
            raise TicketNotFoundError(f"Ticket {key} not found.")
        show_internal = can_view_internal_notes(request.user)
        comments = [c for c in ticket.comments.all() if c.deleted_at is None]
        if not show_internal:
            comments = [c for c in comments if c.visibility == CommentVisibility.PUBLIC.value]
        return self.respond(comments)

    def handle_post(self, request: Request, key: str, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        data = serializer.validated_data
        cmd = AddCommentInput(
            ticket_key=key,
            body=data["body"],
            visibility=data.get("visibility", CommentVisibility.PUBLIC.value),
        )
        return self.keyed_create(request, lambda: self._execute(lambda: add_comment(cmd, actor=request.user)))


class TicketCommentDetailAPIView(ServiceDeskAPIView):
    """Edit or soft-delete a comment within the allowed edit window."""

    get_contract = operation("TicketCommentDetail", TicketCommentSerializer)
    patch_contract = operation("TicketCommentUpdate", TicketCommentSerializer, request=CommentUpdateRequestSerializer)
    delete_contract = operation(delete=True)

    def handle_get(self, request: Request, key: str, comment_id: int, *args: Any, **kwargs: Any) -> Response:
        return self.respond(get_ticket_comment(key, comment_id, viewer=request.user))

    def handle_patch(self, request: Request, key: str, comment_id: int, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        data = serializer.validated_data
        cmd = UpdateCommentInput(comment_id=comment_id, body=data["body"], ticket_key=key)
        return self._execute(lambda: update_comment(cmd, actor=request.user))

    def handle_delete(self, request: Request, key: str, comment_id: int, *args: Any, **kwargs: Any) -> Response:
        cmd = DeleteCommentInput(comment_id=comment_id, ticket_key=key)
        return self._execute(lambda: delete_comment(cmd, actor=request.user), delete=True)


_FORM_TRUE = {"true", "1", "on"}
_FORM_FALSE = {"false", "0", "off"}


def _typed_upload_fields(data: Any) -> dict[str, Any]:
    """Give the scalar multipart fields of an upload their declared JSON types.

    A multipart body carries every field as text, while request validation rejects a value whose JSON
    type differs from the declared field. Only well-formed text is converted (``"12"`` -> ``12``,
    ``"true"`` -> ``True``); anything else is passed through unchanged and still fails validation.
    """
    payload = {key: data.get(key) for key in data}
    comment_id = payload.get("comment_id")
    if isinstance(comment_id, str):
        text = comment_id.strip()
        if text == "":
            payload["comment_id"] = None
        elif text.isascii() and text.isdecimal() and len(text) <= 18:
            payload["comment_id"] = int(text)
    is_restricted = payload.get("is_restricted")
    if isinstance(is_restricted, str):
        lowered = is_restricted.strip().lower()
        if lowered in _FORM_TRUE:
            payload["is_restricted"] = True
        elif lowered in _FORM_FALSE:
            payload["is_restricted"] = False
    return payload


class TicketAttachmentListCreateAPIView(ServiceDeskAPIView):
    """Upload a file attachment to a ticket."""

    parser_classes = [MultiPartParser]  # uploads are multipart only (request standard, Content-Type)
    post_contract = keyed_operation(
        "TicketAttachmentCreate",
        TicketAttachmentSerializer,
        request=AttachmentUploadRequestSerializer,
        created=True,
    )

    def handle_post(self, request: Request, key: str, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request(data=_typed_upload_fields(request.data))
        if error is not None:
            return error
        data = serializer.validated_data
        uploaded_file = data["file"]
        cmd = AddAttachmentInput(
            ticket_key=key,
            filename=uploaded_file.name,
            content_type=getattr(uploaded_file, "content_type", "application/octet-stream"),
            size=uploaded_file.size,
            file=uploaded_file,
            comment_id=data.get("comment_id"),
            is_restricted=data.get("is_restricted", False),
        )
        return self.keyed_create(request, lambda: self._execute(lambda: add_attachment(cmd, actor=request.user)))


class TicketAttachmentDetailAPIView(ServiceDeskAPIView):
    """Read or soft-delete an attachment of a ticket."""

    get_contract = operation("TicketAttachmentDetail", TicketAttachmentSerializer)
    delete_contract = operation(delete=True)

    def handle_get(self, request: Request, key: str, attachment_id: int, *args: Any, **kwargs: Any) -> Response:
        return self.respond(get_ticket_attachment(key, attachment_id, viewer=request.user))

    def handle_delete(self, request: Request, key: str, attachment_id: int, *args: Any, **kwargs: Any) -> Response:
        cmd = DeleteAttachmentInput(attachment_id=attachment_id, ticket_key=key)
        return self._execute(lambda: delete_attachment(cmd, actor=request.user), delete=True)


@extend_schema_view(
    get=extend_schema(
        responses={
            (200, "application/octet-stream"): OpenApiResponse(
                response=OpenApiTypes.BINARY, description="Clean attachment binary (stored content type)"
            ),
            401: ResponseContract.unauthorized().schema,
            403: OpenApiResponse(
                response=ResponseContract.problem(403).schema,
                description="Restricted attachment requires service desk staff",
            ),
            404: OpenApiResponse(
                response=ResponseContract.problem(404).schema,
                description="Attachment is missing, deleted, hidden, or has no binary",
            ),
            409: OpenApiResponse(
                response=ResponseContract.problem(409).schema, description="Attachment scan is pending"
            ),
            422: OpenApiResponse(
                response=ResponseContract.problem(422).schema, description="Attachment is quarantined as infected"
            ),
        },
    ),
)
class TicketAttachmentDownloadAPIView(ServiceDeskAPIView):
    """Download an attachment file with security verification."""

    def handle_get(self, request: Request, attachment_id: int, *args: Any, **kwargs: Any) -> HttpResponse:
        attachment = (
            TicketAttachment.objects.select_related("ticket").filter(pk=attachment_id, deleted_at__isnull=True).first()
        )
        if not attachment:
            raise RecordNotFoundError(f"Attachment {attachment_id} not found.")

        if not can_view_ticket(request.user, attachment.ticket):
            raise RecordNotFoundError(f"Attachment {attachment_id} not found.")

        if attachment.is_restricted and not can_view_restricted_attachments(request.user):
            raise AttachmentRestrictedError("This attachment is restricted to service desk staff.")

        if attachment.scan_status == AttachmentScanStatus.INFECTED.value:
            raise AttachmentInfectedError("File is quarantined due to suspected malware.")
        if attachment.scan_status == AttachmentScanStatus.PENDING.value:
            raise AttachmentScanPendingError("File is still being scanned. Try again shortly.")

        if not attachment.file or not attachment.file.storage.exists(attachment.file.name):
            raise RecordNotFoundError("Attachment binary could not be found.")

        return FileResponse(
            attachment.file.open("rb"),
            as_attachment=True,
            filename=attachment.filename,
            content_type=attachment.content_type,
        )


class TicketActivityListAPIView(ServiceDeskAPIView):
    """Read the immutable audit trail of a service desk ticket."""

    get_contract = operation(
        "TicketActivityList", TicketActivitySerializer, query=PageNumberQuerySerializer, many=True
    )

    def handle_get(self, request: Request, key: str, *args: Any, **kwargs: Any) -> Response:
        ticket = get_ticket_by_key(key, viewer=request.user)
        if not ticket:
            raise TicketNotFoundError(f"Ticket {key} not found.")
        return self.respond(activities_for_viewer(request.user, ticket, ticket.activities.all()))


class ResourceTicketHistoryAPIView(ServiceDeskAPIView):
    """Retrieve full incident history and open/total counts for a traceable lab resource."""

    get_contract = operation("ResourceTicketSummary", ResourceTicketSummarySerializer)

    def handle_get(
        self, request: Request, resource_type: str, resource_id: str, *args: Any, **kwargs: Any
    ) -> Response:
        summary = get_resource_ticket_summary(resource_type, resource_id, viewer=request.user)
        return self.respond(summary)


# ---------------------------------------------------------------------------
# Options Selectors (/options) strictly conforming to flat {id, sku, name} standard (ADR 002)
# ---------------------------------------------------------------------------


class CategoryOptionsAPIView(OptionsAPIView):
    """Options selector endpoint for active categories."""

    query_serializer = OptionsQueryMixin
    size_class = SizeClass.SMALL
    owner = "tickets"
    schema_tags = ("Service Desk",)

    def select(self, *, actor, filters):
        return get_category_options(actor=actor, **filters)


class PriorityOptionsAPIView(OptionsAPIView):
    """Options selector endpoint for active priorities."""

    query_serializer = OptionsQueryMixin
    size_class = SizeClass.SMALL
    owner = "tickets"
    schema_tags = ("Service Desk",)

    def select(self, *, actor, filters):
        return get_priority_options(actor=actor, **filters)


class StatusOptionsAPIView(OptionsAPIView):
    """Options selector endpoint for active statuses."""

    query_serializer = StatusOptionsQuerySerializer
    size_class = SizeClass.SMALL
    owner = "tickets"
    schema_tags = ("Service Desk",)

    def select(self, *, actor, filters):
        return get_status_options(actor=actor, **filters)


class ServiceDeskPeopleOptionsAPIView(OptionsAPIView):
    """Find active people for assignment and watcher selection in Service Desk."""

    permission_classes = [IsServiceDeskAgent]
    query_serializer = ServiceDeskPeopleOptionsQuerySerializer
    size_class = SizeClass.LARGE
    required_any = ("q", "include_ids")
    owner = "tickets"
    schema_tags = ("Service Desk",)

    def select(self, *, actor, filters):
        return get_service_desk_people_options(**filters)


class TeamOptionsAPIView(OptionsAPIView):
    """Options selector endpoint for active teams."""

    query_serializer = OptionsQueryMixin
    size_class = SizeClass.SMALL
    owner = "tickets"
    schema_tags = ("Service Desk",)

    def select(self, *, actor, filters):
        return get_team_options(actor=actor, **filters)


class LabelOptionsAPIView(OptionsAPIView):
    """Options selector endpoint for labels."""

    query_serializer = OptionsQueryMixin
    size_class = SizeClass.LARGE
    # OPT-11: a large lookup needs a search or the ids already chosen (audit F25).
    required_any = ("q", "include_ids")
    owner = "tickets"
    schema_tags = ("Service Desk",)

    def select(self, *, actor, filters):
        return get_label_options(actor=actor, **filters)


# ---------------------------------------------------------------------------
# Collaboration: watchers, ticket links, satisfaction, dashboard, canned responses
# ---------------------------------------------------------------------------


@extend_schema_view(
    delete=extend_schema(
        deprecated=True,
        description=(
            "Deprecated: use `DELETE /tickets/{key}/watchers/{user_id}`. This route still reads `user_id` from the "
            "body or query for one release."
        ),
    )
)
class TicketWatcherAPIView(ServiceDeskAPIView):
    """Subscribe to (POST) or unsubscribe from (DELETE) a ticket. Agents may manage other users via ``user_id``."""

    legacy_query_params = {"delete": frozenset({"user_id"})}
    legacy_body_methods = frozenset({"delete"})

    post_contract = operation("TicketWatcherAdd", WatcherSerializer, request=WatcherRequestSerializer, created=True)
    delete_contract = operation(delete=True, request=WatcherRequestSerializer)

    def handle_post(self, request: Request, key: str, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = WatcherInput(ticket_key=key, user_id=serializer.validated_data.get("user_id"))
        response = self._execute(lambda: add_watcher(cmd, actor=request.user))
        if response.status_code == 201:
            # A watcher has no id or route of its own; the ticket detail lists it (HTTP-4, audit F11).
            response["Location"] = request.build_absolute_uri(request.path.rstrip("/").rsplit("/", 1)[0])
        return response

    def handle_delete(self, request: Request, key: str, *args: Any, **kwargs: Any) -> Response:
        raw = request.data.get("user_id")
        if raw is None:
            raw = request.query_params.get("user_id")
            if raw is not None and raw.isascii() and raw.isdecimal():
                raw = int(raw)  # a query string is always text; any other text fails validation below (audit F06)
        serializer, error = self.validate_request(data={} if raw in (None, "") else {"user_id": raw})
        if error is not None:
            return error
        cmd = WatcherInput(ticket_key=key, user_id=serializer.validated_data.get("user_id"))
        return self._execute(lambda: remove_watcher(cmd, actor=request.user), delete=True)


class TicketWatcherDetailAPIView(ServiceDeskAPIView):
    """Stop one user watching a ticket. Requesters may remove only themselves (audit F09)."""

    delete_contract = operation(delete=True)

    def handle_delete(self, request: Request, key: str, user_id: int, *args: Any, **kwargs: Any) -> Response:
        cmd = WatcherInput(ticket_key=key, user_id=user_id)
        return self._execute(lambda: remove_watcher(cmd, actor=request.user), delete=True)


class TicketResourceLinkDetailAPIView(ServiceDeskAPIView):
    """Unlink one Lab Mango resource from a ticket; the link is kept as history (audit F09)."""

    delete_contract = operation(delete=True)

    def handle_delete(
        self, request: Request, key: str, resource_type: str, resource_id: str, *args: Any, **kwargs: Any
    ) -> Response:
        cmd = UnlinkResourceInput(ticket_key=key, resource_type=resource_type, resource_id=resource_id, reason="")
        return self._execute(lambda: unlink_resource(cmd, actor=request.user), delete=True)


class TicketLinkListCreateAPIView(ServiceDeskAPIView):
    """Link this ticket to another (relates to / duplicates / blocks / caused by)."""

    get_contract = operation("TicketLinkList", TicketLinkSerializer, query=PageNumberQuerySerializer, many=True)
    post_contract = operation(
        "TicketLinkCreate", TicketLinkSerializer, request=TicketLinkRequestSerializer, created=True
    )

    def handle_get(self, request: Request, key: str, *args: Any, **kwargs: Any) -> Response:
        ticket = get_ticket_by_key(key, viewer=request.user)
        if not ticket:
            raise TicketNotFoundError(f"Ticket {key} not found.")
        links = sorted(
            [*ticket.outgoing_links.all(), *ticket.incoming_links.all()], key=lambda x: (x.created_at, x.pk)
        )
        visible = visible_ticket_ids(
            request.user, {link.source_id for link in links} | {link.target_id for link in links}
        )
        return self.respond([link for link in links if link.source_id in visible and link.target_id in visible])

    def handle_post(self, request: Request, key: str, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        data = serializer.validated_data
        cmd = LinkTicketsInput(ticket_key=key, target_key=data["target_key"], link_type=data["link_type"])
        return self._execute(lambda: link_tickets(cmd, actor=request.user))


class TicketLinkDetailAPIView(ServiceDeskAPIView):
    """Read or remove a ticket link."""

    get_contract = operation("TicketLinkDetail", TicketLinkSerializer)
    delete_contract = operation(delete=True)

    def handle_get(self, request: Request, key: str, link_id: int, *args: Any, **kwargs: Any) -> Response:
        return self.respond(get_ticket_link(key, link_id, viewer=request.user))

    def handle_delete(self, request: Request, key: str, link_id: int, *args: Any, **kwargs: Any) -> Response:
        cmd = UnlinkTicketsInput(ticket_key=key, link_id=link_id)
        return self._execute(lambda: unlink_tickets(cmd, actor=request.user), delete=True)


class TicketCsatAPIView(ServiceDeskAPIView):
    """Requester satisfaction rating (1-5) for a resolved ticket."""

    post_contract = operation("TicketCsat", TicketDetailSerializer, request=CsatRequestSerializer)

    def handle_post(self, request: Request, key: str, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        data = serializer.validated_data
        cmd = SubmitCsatInput(ticket_key=key, score=data["score"], comment=data.get("comment", ""))
        return self._execute(
            lambda: submit_csat(cmd, actor=request.user),
            project=lambda ticket: get_ticket_by_key(ticket.key, viewer=request.user, include_workflow=True),
        )


class QueueStatsAPIView(ServiceDeskAPIView):
    """Agent dashboard: open workload, SLA health, throughput, CSAT."""

    permission_classes = [IsServiceDeskAgent]

    get_contract = operation("ServiceDeskQueueStats", QueueStatsSerializer, query=QueueStatsQuerySerializer)

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        days = (query or {}).get("days", 30)
        return self.respond(get_queue_stats(viewer=request.user, days=days))


class CannedResponseListAPIView(ServiceDeskAPIView):
    """Canned responses the calling agent may use; ``?ticket=KEY`` renders the placeholders."""

    permission_classes = [IsServiceDeskAgent]

    get_contract = operation(
        "CannedResponseList",
        CannedResponseListItemSerializer,
        query=CannedResponseListQuerySerializer,
        many=True,
    )

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        query, error = self.validate_query()
        if error is not None:
            return error
        assert query is not None  # validate_query returns the query when there is no error
        context: dict[str, Any] = {"request": request}
        ticket_key = query.get("ticket")
        if ticket_key:
            ticket = get_ticket_by_key(ticket_key, viewer=request.user)
            if not ticket:
                raise TicketNotFoundError(f"Ticket {ticket_key} not found.")
            context["render_canned_response"] = lambda response: render_canned_response(
                response, ticket=ticket, actor=request.user
            )
        paginator = self.pagination_class()
        page = paginator.paginate_queryset(list_canned_responses_for(request.user), request, view=self)
        return paginator.get_paginated_response(
            CannedResponseListItemSerializer(page, many=True, context=context).data
        )


# ---------------------------------------------------------------------------
# Admin Configuration Endpoints (Requires IsServiceDeskAdmin)
# ---------------------------------------------------------------------------


class AdminServiceDeskAPIView(ServiceDeskAPIView):
    """Base class for administrative configuration endpoints."""

    permission_classes = [IsServiceDeskAdmin]
    schema_tags = ("Service Desk Administration",)


class AdminCategoryListCreateAPIView(AdminServiceDeskAPIView):
    """List all categories or create a new category."""

    get_contract = operation("AdminCategoryList", CategorySerializer, query=PageNumberQuerySerializer, many=True)
    post_contract = operation(
        "AdminCategoryCreate", CategorySerializer, request=AdminCategoryCreateSerializer, created=True
    )

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return self.respond(TicketCategory.objects.order_by("sort_order", "id"))

    def handle_post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = CreateCategoryInput(**serializer.validated_data)
        return self._execute(lambda: create_category(cmd, actor=request.user))


class AdminCategoryDetailAPIView(AdminServiceDeskAPIView):
    """Update or delete a category."""

    get_contract = operation("AdminCategoryDetail", CategorySerializer)
    patch_contract = operation("AdminCategoryUpdate", CategorySerializer, request=AdminCategoryUpdateSerializer)
    delete_contract = operation(delete=True)

    def handle_get(self, request: Request, category_id: int, *args: Any, **kwargs: Any) -> Response:
        return self.respond(get_config_record(TicketCategory, category_id))

    def handle_patch(self, request: Request, category_id: int, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = UpdateCategoryInput(category_id=category_id, **serializer.validated_data)
        return self._execute(lambda: update_category(cmd, actor=request.user))

    def handle_delete(self, request: Request, category_id: int, *args: Any, **kwargs: Any) -> Response:
        return self._execute(lambda: delete_category(category_id, actor=request.user), delete=True)


class AdminPriorityListCreateAPIView(AdminServiceDeskAPIView):
    """List all priorities or create a new priority."""

    get_contract = operation("AdminPriorityList", PrioritySerializer, query=PageNumberQuerySerializer, many=True)
    post_contract = operation(
        "AdminPriorityCreate", PrioritySerializer, request=AdminPriorityCreateSerializer, created=True
    )

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return self.respond(TicketPriority.objects.order_by("rank", "id"))

    def handle_post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = CreatePriorityInput(**serializer.validated_data)
        return self._execute(lambda: create_priority(cmd, actor=request.user))


class AdminPriorityDetailAPIView(AdminServiceDeskAPIView):
    """Update or delete a priority."""

    get_contract = operation("AdminPriorityDetail", PrioritySerializer)
    patch_contract = operation("AdminPriorityUpdate", PrioritySerializer, request=AdminPriorityUpdateSerializer)
    delete_contract = operation(delete=True)

    def handle_get(self, request: Request, priority_id: int, *args: Any, **kwargs: Any) -> Response:
        return self.respond(get_config_record(TicketPriority, priority_id))

    def handle_patch(self, request: Request, priority_id: int, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = UpdatePriorityInput(priority_id=priority_id, **serializer.validated_data)
        return self._execute(lambda: update_priority(cmd, actor=request.user))

    def handle_delete(self, request: Request, priority_id: int, *args: Any, **kwargs: Any) -> Response:
        return self._execute(lambda: delete_priority(priority_id, actor=request.user), delete=True)


class AdminStatusListCreateAPIView(AdminServiceDeskAPIView):
    """List all workflow statuses or create a new status."""

    get_contract = operation("AdminStatusList", StatusSerializer, query=PageNumberQuerySerializer, many=True)
    post_contract = operation("AdminStatusCreate", StatusSerializer, request=AdminStatusCreateSerializer, created=True)

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return self.respond(TicketStatus.objects.order_by("sort_order", "id"))

    def handle_post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = CreateStatusInput(**serializer.validated_data)
        return self._execute(lambda: create_status(cmd, actor=request.user))


class AdminStatusDetailAPIView(AdminServiceDeskAPIView):
    """Update a workflow status."""

    get_contract = operation("AdminStatusDetail", StatusSerializer)
    patch_contract = operation("AdminStatusUpdate", StatusSerializer, request=AdminStatusUpdateSerializer)

    def handle_get(self, request: Request, status_id: int, *args: Any, **kwargs: Any) -> Response:
        return self.respond(get_config_record(TicketStatus, status_id))

    def handle_patch(self, request: Request, status_id: int, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = UpdateStatusInput(status_id=status_id, **serializer.validated_data)
        return self._execute(lambda: update_status(cmd, actor=request.user))


class AdminTransitionListCreateAPIView(AdminServiceDeskAPIView):
    """List all status transitions or define a new allowed transition."""

    get_contract = operation(
        "AdminTransitionList", StatusTransitionSerializer, query=PageNumberQuerySerializer, many=True
    )
    post_contract = operation(
        "AdminTransitionCreate", StatusTransitionSerializer, request=AdminTransitionCreateSerializer, created=True
    )

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return self.respond(
            list(
                TicketStatusTransition.objects.select_related("from_status", "to_status")
                .all()
                .order_by("from_status__sort_order", "to_status__sort_order", "id")
            )
        )

    def handle_post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = CreateTransitionInput(**serializer.validated_data)
        return self._execute(lambda: create_transition(cmd, actor=request.user))


class AdminTransitionDetailAPIView(AdminServiceDeskAPIView):
    """Update or remove a status transition."""

    get_contract = operation("AdminTransitionDetail", StatusTransitionSerializer)
    patch_contract = operation(
        "AdminTransitionUpdate", StatusTransitionSerializer, request=AdminTransitionUpdateSerializer
    )
    delete_contract = operation(delete=True)

    def handle_get(self, request: Request, transition_id: int, *args: Any, **kwargs: Any) -> Response:
        return self.respond(
            get_config_record(TicketStatusTransition, transition_id, select_related=("from_status", "to_status"))
        )

    def handle_patch(self, request: Request, transition_id: int, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = UpdateTransitionInput(transition_id=transition_id, **serializer.validated_data)
        return self._execute(lambda: update_transition(cmd, actor=request.user))

    def handle_delete(self, request: Request, transition_id: int, *args: Any, **kwargs: Any) -> Response:
        return self._execute(lambda: delete_transition(transition_id, actor=request.user), delete=True)


class AdminSettingsAPIView(AdminServiceDeskAPIView):
    """View and update global Service Desk configuration settings."""

    get_contract = operation("AdminSettingsDetail", ServiceDeskSettingsSerializer)
    patch_contract = operation(
        "AdminSettingsUpdate", ServiceDeskSettingsSerializer, request=AdminSettingsUpdateSerializer
    )

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return self.respond(ServiceDeskSettings.get_solo())

    def handle_patch(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = UpdateSettingsInput(**serializer.validated_data)
        return self._execute(lambda: update_settings(cmd, actor=request.user))


class AdminTeamListCreateAPIView(AdminServiceDeskAPIView):
    """List all service desk teams or create a new team."""

    get_contract = operation("AdminTeamList", TeamSerializer, query=PageNumberQuerySerializer, many=True)
    post_contract = operation("AdminTeamCreate", TeamSerializer, request=AdminTeamCreateSerializer, created=True)

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return self.respond(
            ServiceDeskTeam.objects.select_related("lead").prefetch_related("members").order_by("name", "id")
        )

    def handle_post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = CreateTeamInput(**serializer.validated_data)
        return self._execute(lambda: create_team(cmd, actor=request.user))


class AdminTeamDetailAPIView(AdminServiceDeskAPIView):
    """Update or delete a service desk team."""

    get_contract = operation("AdminTeamDetail", TeamSerializer)
    patch_contract = operation("AdminTeamUpdate", TeamSerializer, request=AdminTeamUpdateSerializer)
    delete_contract = operation(delete=True)

    def handle_get(self, request: Request, team_id: int, *args: Any, **kwargs: Any) -> Response:
        return self.respond(get_config_record(ServiceDeskTeam, team_id, select_related=("lead",)))

    def handle_patch(self, request: Request, team_id: int, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = UpdateTeamInput(team_id=team_id, **serializer.validated_data)
        return self._execute(lambda: update_team(cmd, actor=request.user))

    def handle_delete(self, request: Request, team_id: int, *args: Any, **kwargs: Any) -> Response:
        return self._execute(lambda: delete_team(team_id, actor=request.user), delete=True)


class AdminLabelListCreateAPIView(AdminServiceDeskAPIView):
    """List all labels or create a new label."""

    get_contract = operation("AdminLabelList", LabelSerializer, query=PageNumberQuerySerializer, many=True)
    post_contract = operation("AdminLabelCreate", LabelSerializer, request=AdminLabelCreateSerializer, created=True)

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return self.respond(TicketLabel.objects.order_by("name", "id"))

    def handle_post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = CreateLabelInput(**serializer.validated_data)
        return self._execute(lambda: create_label(cmd, actor=request.user))


class AdminLabelDetailAPIView(AdminServiceDeskAPIView):
    """Rename, recolour or delete a label."""

    get_contract = operation("AdminLabelDetail", LabelSerializer)
    patch_contract = operation("AdminLabelUpdate", LabelSerializer, request=AdminLabelUpdateSerializer)
    delete_contract = operation(delete=True)

    def handle_get(self, request: Request, label_id: int, *args: Any, **kwargs: Any) -> Response:
        return self.respond(get_config_record(TicketLabel, label_id))

    def handle_patch(self, request: Request, label_id: int, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = UpdateLabelInput(label_id=label_id, **serializer.validated_data)
        return self._execute(lambda: update_label(cmd, actor=request.user))

    def handle_delete(self, request: Request, label_id: int, *args: Any, **kwargs: Any) -> Response:
        return self._execute(lambda: delete_label(label_id, actor=request.user), delete=True)


class AdminCannedResponseListCreateAPIView(AdminServiceDeskAPIView):
    """List all canned responses or create a new one."""

    get_contract = operation(
        "AdminCannedResponseList", CannedResponseSerializer, query=PageNumberQuerySerializer, many=True
    )
    post_contract = operation(
        "AdminCannedResponseCreate",
        CannedResponseSerializer,
        request=AdminCannedResponseCreateSerializer,
        created=True,
    )

    def handle_get(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return self.respond(CannedResponse.objects.select_related("team").order_by("title", "id"))

    def handle_post(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = CreateCannedResponseInput(**serializer.validated_data)
        return self._execute(lambda: create_canned_response(cmd, actor=request.user))


class AdminCannedResponseDetailAPIView(AdminServiceDeskAPIView):
    """Update or delete a canned response."""

    get_contract = operation("AdminCannedResponseDetail", CannedResponseSerializer)
    patch_contract = operation(
        "AdminCannedResponseUpdate",
        CannedResponseSerializer,
        request=AdminCannedResponseUpdateSerializer,
    )
    delete_contract = operation(delete=True)

    def handle_get(self, request: Request, response_id: int, *args: Any, **kwargs: Any) -> Response:
        return self.respond(get_config_record(CannedResponse, response_id, select_related=("team",)))

    def handle_patch(self, request: Request, response_id: int, *args: Any, **kwargs: Any) -> Response:
        serializer, error = self.validate_request()
        if error is not None:
            return error
        cmd = UpdateCannedResponseInput(response_id=response_id, **serializer.validated_data)
        return self._execute(lambda: update_canned_response(cmd, actor=request.user))

    def handle_delete(self, request: Request, response_id: int, *args: Any, **kwargs: Any) -> Response:
        return self._execute(lambda: delete_canned_response(response_id, actor=request.user), delete=True)
