import re

from drf_api_contracts import ResponseContract, ResponseSchemaFactory
from drf_spectacular.openapi import AutoSchema
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse
from rest_framework import serializers
from rest_framework.generics import GenericAPIView
from rest_framework.parsers import MultiPartParser
from rest_framework.views import APIView

from core.common.api.options import IncludeIDsField
from core.common.openapi.problem_responses import DESCRIPTIONS as PROBLEM_DESCRIPTIONS
from core.common.openapi.problem_responses import reachable_problem_statuses


class ProjectAutoSchema(AutoSchema):
    def get_operation(self, *args, **kwargs):
        operation = super().get_operation(*args, **kwargs)
        responses = (operation or {}).get("responses", {})
        contract = getattr(self.view, "get_contract", None) if self.method.upper() == "GET" else None
        if contract is not None and contract.responses.success.is_paginated and "404" not in responses:
            # The page-number paginator answers a page past the last one with 404 not_found.
            responses["404"] = self._get_response_for_code(
                OpenApiResponse(
                    response=ResponseContract.not_found().document()[404],
                    description="The requested page does not exist (page beyond the last page).",
                ),
                "404",
            )
        if operation and getattr(self.view, "documents_created_location", False):
            self._document_created_location(operation)
        if operation:
            self._document_problem_responses(operation)
        return operation

    @staticmethod
    def _document_created_location(operation):
        """resp HTTP-4, opt-in per view: ``AppAPIView`` sends ``Location`` on ``201``; document the header."""
        created = operation.get("responses", {}).get("201")
        if isinstance(created, dict):
            created.setdefault("headers", {})["Location"] = {
                "description": "URL of the created resource.",
                "schema": {"type": "string", "format": "uri"},
            }

    def _document_problem_responses(self, operation):
        """resp DOC-2: add each reachable problem response the operation does not declare yet."""
        responses = operation.setdefault("responses", {})
        for status_code in reachable_problem_statuses(self.view, self.path, self.method, operation):
            if status_code in responses or f"{status_code[0]}XX" in responses or "default" in responses:
                continue
            responses[status_code] = self._get_response_for_code(
                OpenApiResponse(
                    response=ResponseContract.problem(int(status_code)).document()[int(status_code)],
                    description=PROBLEM_DESCRIPTIONS[status_code],
                ),
                status_code,
            )
        operation["responses"] = dict(sorted(responses.items(), key=lambda item: str(item[0])))

    def _map_serializer_field(self, field, direction, bypass_extensions=False):
        schema = super()._map_serializer_field(field, direction, bypass_extensions)
        if direction == "request" and isinstance(field, serializers.FileField) and self._accepts_multipart():
            # req UPL: an upload's file part is binary content, not a URL (drf-spectacular documents `binary` only
            # with COMPONENT_SPLIT_REQUEST, which would rename every component).
            schema = {key: value for key, value in schema.items() if key not in {"format", "nullable"}}
            schema.update(type="string", format="binary")
        return schema

    def _accepts_multipart(self):
        return any(issubclass(parser, MultiPartParser) for parser in getattr(self.view, "parser_classes", ()))

    def get_override_parameters(self):
        parameters = super().get_override_parameters()
        contract = getattr(self.view, f"{self.method.lower()}_contract", None)
        if contract is None:
            return parameters
        # Header parameters declared on the contract (Idempotency-Key, If-Match) are documented too.
        declared = [parameter for parameter in contract.parameters if parameter not in parameters]
        if contract.query is not None:
            return [contract.query, *parameters, *declared]
        return [*parameters, *declared]

    def _process_override_parameters(self, direction="request"):
        parameters = super()._process_override_parameters(direction)
        contract = getattr(self.view, f"{self.method.lower()}_contract", None)
        if contract is None or contract.query is None:
            return parameters
        query = contract.query() if isinstance(contract.query, type) else contract.query
        explicit_names = {
            parameter.name
            for parameter in self.get_override_parameters()
            if isinstance(parameter, OpenApiParameter) and parameter.location == OpenApiParameter.QUERY
        }
        for name, field in query.fields.items():
            key = (name, OpenApiParameter.QUERY)
            if isinstance(field, IncludeIDsField) and name not in explicit_names and parameters.get(key):
                # IncludeIDsField maps to an array, but serializer expansion omits
                # parameter-level form encoding. Leave explicit annotations untouched.
                parameters[key]["style"] = "form"
                parameters[key]["explode"] = False
        return parameters

    def get_request_serializer(self):
        view = self.view
        method = self.method.upper()
        contract = getattr(view, f"{method.lower()}_contract", None)
        if contract is not None and contract.request is not None:
            request = contract.request
            return request() if isinstance(request, type) else request
        if (
            contract is not None
            and contract.request is None
            and not any(
                getattr(view, attribute, None) is not None
                for attribute in (
                    "request_serializer_class",
                    "create_serializer_class",
                    "update_serializer_class",
                    "serializer_class",
                )
            )
        ):
            return None
        serializer_class = None
        if method == "POST":
            serializer_class = getattr(view, "create_serializer_class", None)
        elif method in {"PUT", "PATCH"}:
            serializer_class = getattr(view, "update_serializer_class", None)
        if serializer_class is None:
            serializer_class = getattr(view, "request_serializer_class", None)
        if serializer_class:
            return serializer_class()
        return super().get_request_serializer()

    def get_response_serializers(self):
        view = self.view
        method = self.method.upper()
        view_name = view.__class__.__name__
        error_responses = {}
        get_errors = getattr(view, "get_openapi_error_responses", None)
        if callable(get_errors):
            error_responses = get_errors()
        contract = getattr(view, f"{method.lower()}_contract", None)
        if contract is not None:
            return {**contract.responses.document_configured(), **error_responses}
        list_serializer_class = getattr(view, "list_serializer_class", None)
        response_serializer_class = getattr(view, "response_serializer_class", None)
        reference_serializer_class = getattr(view, "serializer_class", None)
        if response_serializer_class is None:
            response_serializer_class = getattr(view, "read_serializer_class", None)

        if getattr(view, "openapi_list_response", False) and method == "GET" and reference_serializer_class:
            return {
                200: ResponseSchemaFactory.success(view_name, reference_serializer_class, many=True),
                **error_responses,
            }

        if list_serializer_class:
            if method == "GET":
                return {
                    200: ResponseSchemaFactory.polymorphic(
                    component_name=f"{view_name}ListResponseVariant",
                    response_serializers=[
                        ResponseSchemaFactory.success(view_name, list_serializer_class, many=True),
                        ResponseSchemaFactory.paginated(view_name, list_serializer_class),
                    ],
                    ),
                    **error_responses,
                }
            if method == "POST":
                return {200: ResponseSchemaFactory.success(view_name, list_serializer_class), **error_responses}

        if response_serializer_class and method in {"GET", "POST", "PUT", "PATCH"}:
            return {200: ResponseSchemaFactory.success(view_name, response_serializer_class), **error_responses}

        if method == "DELETE" and response_serializer_class:
            return {
                200: ResponseSchemaFactory.empty(f"{view_name}Delete"),
                **error_responses,
            }

        return super().get_response_serializers()

    def _get_response_bodies(self, direction="response"):
        if self.method.upper() == "DELETE" and getattr(self.view, "response_serializer_class", None):
            method = self.method
            self.method = "GET"
            try:
                return super()._get_response_bodies(direction)
            finally:
                self.method = method
        return super()._get_response_bodies(direction)

    def _get_serializer(self):
        view = self.view
        if (
            isinstance(view, APIView)
            and not isinstance(view, GenericAPIView)
            and not hasattr(view, "serializer_class")
            and not callable(getattr(view, "get_serializer", None))
            and not callable(getattr(view, "get_serializer_class", None))
        ):
            return OpenApiTypes.ANY
        return super()._get_serializer()

    def _tokenize_path(self):
        tokens = super()._tokenize_path()
        if tokens and tokens[0] == "api" and self.path.startswith("/api/"):
            # Remove only the transport mount when the base tokenizer retained it.
            # A configured path prefix may already have removed the mount.
            prefix_match = re.match(self.path_prefix, self.path, flags=re.IGNORECASE)
            if prefix_match is None or prefix_match.end() <= 1:
                return tokens[1:]
        return tokens

    def get_operation_id(self):
        operation_id = super().get_operation_id()
        path_parameters = re.findall(r"\{([\w-]+)\}", self.path)
        if path_parameters:
            operation_id += "_by_" + "_".join(path_parameters)
        return operation_id
