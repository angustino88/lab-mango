"""Base classes and operation contract helpers for Service Desk API views."""

import json
from collections.abc import Callable, Mapping
from typing import Any, ClassVar
from uuid import UUID

from drf_api_contracts import OperationContract, ResponseContract
from drf_api_contracts.operations import ResponseSet
from drf_spectacular.utils import OpenApiParameter
from rest_framework.parsers import BaseParser
from rest_framework.renderers import JSONRenderer
from rest_framework.request import Request
from rest_framework.response import Response

from core.common.api.api_views import AppListAPIView
from core.common.api.command_views import CommandAPIView
from core.common.api.operations import operation as common_operation
from core.common.api.strict_json import StrictObjectJSONParser
from core.common.domain.errors import BadRequest, DetailMessage, InvalidQuery
from core.service_desk.exceptions import ConcurrencyConflictError, TicketPreconditionFailedError
from core.service_desk.features.tickets.api.permissions import IsServiceDeskRequester
from core.service_desk.features.tickets.application.idempotent_create import (
    parse_idempotency_key,
    request_fingerprint,
    run_once,
)
from core.service_desk.features.tickets.application.preconditions import expected_version, ticket_etag

IF_MATCH = OpenApiParameter(
    "If-Match",
    str,
    OpenApiParameter.HEADER,
    required=False,
    description=(
        "The ticket's current ETag (or `*`). A stale value returns 412. Replaces the body `version`, which still "
        "works for one release; with neither, a write that needs a version returns 428."
    ),
)
TICKET_ETAG = OpenApiParameter(
    "ETag", str, OpenApiParameter.HEADER, response=[200, 201], description="The ticket's current ETag."
)
IDEMPOTENCY_KEY = OpenApiParameter(
    "Idempotency-Key",
    UUID,
    OpenApiParameter.HEADER,
    required=False,
    description=(
        "UUID replay key, kept for 24 hours per caller. A retry with the same request returns the first response "
        "with `Idempotency-Replayed: true`; another request with the same key returns 422 `idempotency_key_reuse`."
    ),
)
IDEMPOTENCY_REPLAYED = OpenApiParameter("Idempotency-Replayed", bool, OpenApiParameter.HEADER, response=[201])


class MergePatchJSONParser(StrictObjectJSONParser):
    """``PATCH`` bodies may also be sent as JSON Merge Patch (WRT-3), with the same strict parsing."""

    media_type = "application/merge-patch+json"


#: Every JSON write parses strictly: UTF-8 objects only, no duplicate keys, no NaN, bounded depth (audit F12).
JSON_PARSERS: list[type[BaseParser]] = [StrictObjectJSONParser, MergePatchJSONParser]
_BODYLESS_METHODS = frozenset({"GET", "HEAD", "DELETE"})


def operation(
    name: str = "", payload: Any = None, *, query: Any = None, many: bool = False, **kwargs: Any
) -> OperationContract:
    """Service Desk contract: documents 403, and a list is paginated only when it has a query serializer."""
    kwargs.setdefault("forbidden", True)
    paginated = kwargs.pop("paginated", many and query is not None)
    return common_operation(name, payload, query=query, many=many, paginated=paginated, **kwargs)


def versioned_operation(*args: Any, precondition_required: bool = True, **kwargs: Any) -> OperationContract:
    """A ticket write that takes ``If-Match`` and returns the new ``ETag`` (RW-5, audit F05).

    ``precondition_required=False`` documents a write that stays last-write-wins without ``If-Match``,
    so it never answers 428.
    """
    contract = operation(*args, **kwargs)
    responses = contract.responses
    required = {"precondition_required": ResponseContract.problem(428)} if precondition_required else {}
    return OperationContract(
        request=contract.request,
        query=contract.query,
        parameters=(*contract.parameters, IF_MATCH, TICKET_ETAG),
        responses=ResponseSet(
            responses.success,
            alternates=dict(responses.alternates),
            **dict(responses.problems),
            precondition_failed=ResponseContract.problem(412),
            **required,
        ),
    )


def keyed_operation(*args: Any, **kwargs: Any) -> OperationContract:
    """A create that takes an optional ``Idempotency-Key`` (RW-6, audit F04 and F29)."""
    parameters = (*kwargs.pop("parameters", ()), IDEMPOTENCY_KEY, IDEMPOTENCY_REPLAYED)
    return operation(*args, parameters=parameters, **kwargs)


def with_ticket_etag(response: Response) -> Response:
    """Set ``ETag`` from a ticket body (``id`` and ``version``)."""
    data = response.data.get("data") if isinstance(response.data, dict) else None
    if 200 <= response.status_code < 300 and isinstance(data, dict) and "version" in data and "id" in data:
        response["ETag"] = ticket_etag(data["id"], data["version"])
    return response


class ServiceDeskAPIView(AppListAPIView, CommandAPIView):
    """Base API view for Service Desk endpoints.

    Domain errors propagate to the global mapper; this class only declares access and schema tags.
    """

    permission_classes = [IsServiceDeskRequester]
    schema_tags = ("Service Desk",)
    parser_classes: list[type[BaseParser]] = JSON_PARSERS
    #: Query keys a method reads without a query serializer. Only deprecated routes use it.
    legacy_query_params: ClassVar[Mapping[str, frozenset[str]]] = {}
    #: ``GET``/``DELETE`` methods that still read a body for one release. Only deprecated routes use it.
    legacy_body_methods: ClassVar[frozenset[str]] = frozenset()

    def get_parsers(self) -> list[Any]:
        """JSON Merge Patch is a ``PATCH`` media type only (WRT-3)."""
        parsers = super().get_parsers()
        method = getattr(getattr(self, "request", None), "method", None)
        if method != "PATCH":
            parsers = [parser for parser in parsers if not isinstance(parser, MergePatchJSONParser)]
        return parsers

    def initial(self, request: Request, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)
        self._refuse_unknown_query(request)
        self._refuse_unexpected_body(request)

    def _refuse_unknown_query(self, request: Request) -> None:
        """Query parameters are allowlisted per operation, on reads and writes alike (QRY-1, audit F13)."""
        method = (request.method or "").lower()
        contract = getattr(type(self), f"{method}_contract", None)
        if contract is None:
            return
        allowed = set(self.legacy_query_params.get(method, ()))
        if contract.query is not None:
            allowed |= set(contract.query().fields)
        if contract.responses.success.is_paginated:
            allowed |= {"page", "page_size"}
        unknown = sorted(set(request.query_params) - allowed)
        if unknown:
            raise InvalidQuery(
                "Unknown query parameter.",
                details={name: DetailMessage("Unknown query parameter.", "invalid_query") for name in unknown},
            )

    def _refuse_unexpected_body(self, request: Request) -> None:
        """``GET`` and ``DELETE`` take their target from the path and carry no body (MTH-1, audit F09)."""
        if request.method not in _BODYLESS_METHODS or request.method.lower() in self.legacy_body_methods:
            return
        try:
            length = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        if length > 0 or request.META.get("HTTP_TRANSFER_ENCODING"):
            raise BadRequest(
                f"A {request.method} request carries no body.",
                code="unexpected_body",
                details={"$": DetailMessage("Send the target in the path.", "unexpected_body")},
            )

    def versioned_write(
        self,
        request: Request,
        key: str,
        body_version: int | None,
        write: Callable[[int | None], Response],
        *,
        required: bool = True,
    ) -> Response:
        """Run ``write(version)`` under the ticket's ``If-Match`` or body ``version`` and return the new ``ETag``."""
        version, from_header = expected_version(
            actor=request.user,
            ticket_key=key,
            if_match=request.headers.get("If-Match"),
            body_version=body_version,
            required=required,
        )
        try:
            response = write(version)
        except ConcurrencyConflictError as error:
            if from_header:  # lost a race after the check: the If-Match no longer holds (WRT-12)
                raise TicketPreconditionFailedError("This ticket has changed. Reload it and try again.") from error
            raise
        return with_ticket_etag(response)

    def keyed_create(self, request: Request, create: Callable[[], Response]) -> Response:
        """Run ``create`` once per ``Idempotency-Key`` header, or plainly when the header is absent."""
        key = parse_idempotency_key(request.headers.get("Idempotency-Key"))
        if key is None:
            return create()
        fingerprint = request_fingerprint(request.method or "", request.path, request.data, request.FILES)
        responses: list[Response] = []

        def run() -> tuple[int, dict[str, Any]]:
            response = create()
            responses.append(response)
            # Stored as the JSON the client received, so a replay is byte-for-byte the same body.
            return response.status_code, json.loads(JSONRenderer().render(response.data))

        status, body, replayed = run_once(actor=request.user, key=key, request_hash=fingerprint, create=run)
        if not replayed:
            return responses[0]
        response = self._add_created_location(Response(body, status=status))
        response["Idempotency-Replayed"] = "true"
        return response
