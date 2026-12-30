"""Geographic catalog and options serializers (ADR 002)."""

from datetime import UTC

from rest_framework import serializers

from core.common.api.options import OptionsQueryMixin
from core.labs.features.base.serializers import (
    AppModelSerializer,
    CoordinatesSerializer,
    NamedReferenceSerializer,
)
from core.labs.models import Building, City, Country
from core.labs.models.resource.location.room import validate_timezone


class CountrySerializer(AppModelSerializer):
    class Meta:
        model = Country
        fields = ("id", "code", "name")
        ref_name = "CountryCatalogItem"


class CitySerializer(AppModelSerializer):
    country = NamedReferenceSerializer(read_only=True, allow_null=True)  # REL-3, REL-7
    country_id = serializers.IntegerField(write_only=True, required=False)

    class Meta:
        model = City
        fields = ("id", "name", "country", "country_id")
        ref_name = "CityCatalogItem"


class BuildingSerializer(AppModelSerializer):
    city = NamedReferenceSerializer(read_only=True, allow_null=True)  # REL-3, REL-7
    city_id = serializers.IntegerField(write_only=True, required=False)
    coordinates = CoordinatesSerializer(read_only=True, allow_null=True)
    timezone = serializers.SerializerMethodField(help_text="IANA name; null when not recorded.")
    created_at = serializers.DateTimeField(  # STR-2
        source="created", read_only=True, default_timezone=UTC, format="%Y-%m-%dT%H:%M:%SZ"
    )
    updated_at = serializers.DateTimeField(
        source="modified", read_only=True, default_timezone=UTC, format="%Y-%m-%dT%H:%M:%SZ"
    )

    class Meta:
        model = Building
        fields = (
            "id",
            "name",
            "address",
            "city",
            "city_id",
            "coordinates",
            "timezone",
            "created_at",
            "updated_at",
        )
        ref_name = "BuildingCatalogItem"

    def get_timezone(self, building: Building) -> str | None:
        return building.timezone or None


class BuildingWriteSerializer(serializers.Serializer):
    """A building and where it stands. On PATCH an omitted key is unchanged."""

    name = serializers.CharField(max_length=100, help_text="Unique in its city.")
    city_id = serializers.IntegerField(min_value=1)
    address = serializers.CharField(required=False, allow_blank=True, max_length=255)
    coordinates = CoordinatesSerializer(
        required=False, allow_null=True, help_text="Both numbers together; null takes the building off the map."
    )
    timezone = serializers.CharField(
        required=False,
        allow_null=True,
        max_length=64,
        validators=[validate_timezone],
        help_text="IANA name, e.g. Asia/Ho_Chi_Minh.",
    )

    class Meta:
        ref_name = "BuildingWrite"


class CityOptionsQuerySerializer(OptionsQueryMixin):
    country_id = serializers.IntegerField(required=False, min_value=1)


class BuildingOptionsQuerySerializer(OptionsQueryMixin):
    city_id = serializers.IntegerField(required=False, min_value=1)


__all__ = [
    "BuildingOptionsQuerySerializer",
    "BuildingSerializer",
    "BuildingWriteSerializer",
    "CityOptionsQuerySerializer",
    "CitySerializer",
    "CountrySerializer",
]
