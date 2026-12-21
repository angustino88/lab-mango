"""Strict JSON request parsing (req BDY-2, BDY-3, BDY-4, BDY-5, SAF-3, SAF-4).

`StandardJSONParser` is the project default (`REST_FRAMEWORK["DEFAULT_PARSER_CLASSES"]`): JSON objects only, so
form, multipart, XML and other media types answer 415. An upload view opts into `MultiPartParser` explicitly.
"""

import json
from typing import Any

from django.utils.http import parse_header_parameters
from rest_framework.exceptions import APIException, ParseError, UnsupportedMediaType
from rest_framework.parsers import JSONParser

from core.common.domain.errors import BadRequest, DetailMessage


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len(pairs) > 1000:
        raise ValueError("Too many keys in an object.")
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate object key.")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError("Non-finite JSON number.")


class RequestBodyTooLarge(APIException):
    """req BDY-5, LIM-1: a body over the endpoint's size limit answers 413."""

    status_code = 413
    error_code = "payload_too_large"
    default_detail = "The request body exceeds the size limit."


class StrictObjectJSONParser(JSONParser):
    """Reject ambiguous encodings/keys and non-object request bodies."""

    max_body_bytes = 262144

    def parse(self, stream: Any, media_type: str | None = None, parser_context: Any = None) -> dict[str, Any]:
        _, parameters = parse_header_parameters(media_type or "application/json")
        if parameters.get("charset", "utf-8").lower() not in {"utf-8", "utf8"}:
            raise UnsupportedMediaType(media_type or "application/json")
        request = (parser_context or {}).get("request")
        encoding = request.headers.get("Content-Encoding", "identity") if request else "identity"
        if encoding.lower() != "identity":
            raise UnsupportedMediaType(encoding)
        try:
            raw = stream.read(self.max_body_bytes + 1)
            if len(raw) > self.max_body_bytes:
                raise RequestBodyTooLarge()
            depth, quoted, escaped = 0, False, False
            for character in raw.decode("utf-8"):
                if quoted:
                    if escaped:
                        escaped = False
                    elif character == "\\":
                        escaped = True
                    elif character == '"':
                        quoted = False
                elif character == '"':
                    quoted = True
                elif character in "[{":
                    depth += 1
                    if depth > 32:
                        raise BadRequest(
                            "Maximum JSON depth exceeded.",
                            code="malformed_request",
                            details={"$": DetailMessage("Maximum nesting depth is 32.", "max_depth")},
                        )
                elif character in "]}":
                    depth -= 1
            value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_reject_constant)
            if not isinstance(value, dict):
                raise ValueError("Send a JSON object.")
            # Reject lone surrogates, including escaped surrogates accepted by json.loads.
            json.dumps(value, ensure_ascii=False).encode("utf-8")
            return value
        except (ValueError, UnicodeError, RecursionError) as error:
            raise ParseError("Request body is not a valid JSON object.") from error


class StandardJSONParser(StrictObjectJSONParser):
    """The default parser for every API view, with the LIM-1 default JSON body limit of 1 MiB."""

    max_body_bytes = 1024 * 1024
