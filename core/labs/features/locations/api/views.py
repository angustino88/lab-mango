"""HTTP behavior shared by the room and station transport adapters."""

from core.common.api.api_views import AppListAPIView
from core.common.api.strict_json import StrictObjectJSONParser
from core.labs.features.base import CommandAPIView


class LocationJSONParser(StrictObjectJSONParser):
    """Room floor plans carry up to 10,000 tiles plus walls, so location writes allow 2 MiB of JSON."""

    max_body_bytes = 2 * 1024 * 1024


class LocationAPIView(AppListAPIView, CommandAPIView):
    """Room and station writes take one strict JSON object (SAF-3, HDR-1); image uploads keep their own parsers."""

    schema_tags = ("Locations",)
    parser_classes = [LocationJSONParser]


__all__ = ["LocationAPIView", "LocationJSONParser"]
