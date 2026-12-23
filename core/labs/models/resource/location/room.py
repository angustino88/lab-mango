from decimal import Decimal
from zoneinfo import available_timezones

from django.contrib.postgres.indexes import GinIndex
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from model_utils.models import TimeStampedModel

from core.common.models import UserStampedModel
from core.labs.models.resource.base.resource import ResourceModel, ResourceStatusRecordModel
from core.labs.models.resource.base.status import ResourceAccessPolicy, ResourceLifecycleStatus
from core.labs.models.resource.location.physical_location import PhysicalLocationNode


class Country(TimeStampedModel, UserStampedModel):
    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=100)

    def __str__(self):
        return f"{self.code} - {self.name}"

    class Meta:
        app_label = "labs"
        verbose_name_plural = "Countries"


class City(TimeStampedModel, UserStampedModel):
    """A city inside a country. The same name may exist in different countries."""

    name = models.CharField(max_length=100)
    country = models.ForeignKey(
        Country,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="cities",
    )

    def __str__(self):
        return self.name

    class Meta:
        app_label = "labs"
        verbose_name_plural = "Cities"
        ordering = ("country__code", "name")
        constraints = [
            models.UniqueConstraint(fields=("country", "name"), name="city_country_name_uniq"),
            models.UniqueConstraint(
                fields=("name",),
                condition=models.Q(country__isnull=True),
                name="city_name_without_country_uniq",
            ),
        ]
        indexes = [
            GinIndex(fields=("name",), opclasses=["gin_trgm_ops"], name="city_name_trgm_idx"),
        ]


def validate_timezone(value):
    """An IANA region name or UTC. Abbreviations such as CET are refused (request standard TYP-11)."""
    if value and (value not in available_timezones() or ("/" not in value and value != "UTC")):
        raise ValidationError("Enter an IANA time zone name, e.g. Asia/Ho_Chi_Minh.", code="invalid_choice")


class Building(TimeStampedModel, UserStampedModel):
    """A building inside a city, optionally placed on the site map by its coordinates."""

    name = models.CharField(max_length=100)
    city = models.ForeignKey(
        City,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="buildings",
    )
    address = models.CharField(max_length=255, blank=True, default="")
    latitude = models.DecimalField(
        max_digits=8,
        decimal_places=6,
        null=True,
        blank=True,
        help_text="WGS 84 latitude, -90 to 90. Set together with the longitude; empty = not on the site map.",
    )
    longitude = models.DecimalField(
        max_digits=9,
        decimal_places=6,
        null=True,
        blank=True,
        help_text="WGS 84 longitude, -180 to 180. Set together with the latitude.",
    )
    timezone = models.CharField(
        max_length=64,
        blank=True,
        default="",
        validators=[validate_timezone],
        help_text="IANA name of the local time zone, e.g. Asia/Ho_Chi_Minh. Empty = not recorded.",
    )

    def __str__(self):
        return self.name

    @property
    def coordinates(self) -> dict[str, float] | None:
        """``{"latitude", "longitude"}`` in WGS 84, or None when the building is not on the map."""
        if self.latitude is None or self.longitude is None:
            return None
        return {"latitude": float(self.latitude), "longitude": float(self.longitude)}

    class Meta:
        app_label = "labs"
        ordering = ("city__name", "name")
        constraints = [
            models.UniqueConstraint(fields=("city", "name"), name="building_city_name_uniq"),
            models.UniqueConstraint(
                fields=("name",),
                condition=models.Q(city__isnull=True),
                name="building_name_without_city_uniq",
            ),
            models.CheckConstraint(
                # The explicit "not null" matters: a check that evaluates to NULL passes in SQL, so half a position
                # would otherwise be accepted.
                condition=models.Q(latitude__isnull=True, longitude__isnull=True)
                | models.Q(
                    latitude__isnull=False,
                    longitude__isnull=False,
                    latitude__range=(-90, 90),
                    longitude__range=(-180, 180),
                ),
                name="building_coordinates_valid",
            ),
        ]
        indexes = [
            GinIndex(fields=("name",), opclasses=["gin_trgm_ops"], name="building_name_trgm_idx"),
        ]


def _validate_geometry(value):
    from core.labs.features.locations.rooms.geometry import InvalidRoomGeometry, validate_room_geometry

    try:
        validate_room_geometry(value)
    except InvalidRoomGeometry as exc:
        raise ValidationError(str(exc)) from exc


def _validate_floor_tiles(value):
    from core.labs.features.locations.rooms.geometry import InvalidRoomGeometry, validate_floor_tiles

    try:
        validate_floor_tiles(value)
    except InvalidRoomGeometry as exc:
        raise ValidationError(str(exc)) from exc


class Room(ResourceModel, PhysicalLocationNode):
    """Static room configuration, separate from timestamped RoomObservation data.

    ResourceModel owns identity, ownership, images, remarks and soft deletion.
    """

    IMAGE_UPLOAD_FOLDER = "room"

    map_url = models.URLField(max_length=500, blank=True, default="")
    length_m = models.DecimalField(
        max_digits=9,
        decimal_places=3,
        validators=[MinValueValidator(Decimal("0.001"))],
        null=True,
        blank=True,
    )
    width_m = models.DecimalField(
        max_digits=9,
        decimal_places=3,
        validators=[MinValueValidator(Decimal("0.001"))],
        null=True,
        blank=True,
    )
    country = models.ForeignKey(
        Country,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="rooms",
    )
    city = models.ForeignKey(
        City,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="rooms",
    )
    building = models.ForeignKey(
        Building,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="rooms",
    )
    floor = models.CharField(max_length=50, blank=True, default="")
    layout_rows = models.PositiveIntegerField(validators=[MinValueValidator(1)], null=True, blank=True)
    layout_columns = models.PositiveIntegerField(validators=[MinValueValidator(1)], null=True, blank=True)
    usable_height_m = models.DecimalField(
        max_digits=9,
        decimal_places=3,
        validators=[MinValueValidator(Decimal("0.001"))],
        null=True,
        blank=True,
    )
    floor_load_kn_m2 = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
        null=True,
        blank=True,
        help_text="Rated distributed floor load in kN/m².",
    )
    geometry = models.JSONField(
        default=dict,
        blank=True,
        validators=[_validate_geometry],
        help_text="Walls with door and window openings, and columns, in mm (see rooms/geometry.py). {} = not recorded.",
    )
    floor_tiles = models.JSONField(
        default=dict,
        blank=True,
        validators=[_validate_floor_tiles],
        help_text="Raised-floor tiles that are not plain solid tiles (see rooms/geometry.py). {} = not recorded.",
    )
    coordinate_unit = models.CharField(max_length=8, default="mm", editable=False)
    floor_plan_revision = models.CharField(max_length=64, blank=True, default="")
    floor_plan_url = models.URLField(max_length=500, blank=True, default="")
    lifecycle_status = models.CharField(
        max_length=32,
        choices=ResourceLifecycleStatus.choices,
        default=ResourceLifecycleStatus.IN_SERVICE,
        db_index=True,
        help_text="Whether the lab runs it. Changed only by the change-lifecycle command; history is in status_records.",
    )
    access_policy = models.CharField(
        max_length=16,
        choices=ResourceAccessPolicy.choices,
        default=ResourceAccessPolicy.OPEN,
        help_text="Who may use it. Not a status: a restricted resource can be fully working.",
    )
    max_occupancy = models.PositiveSmallIntegerField(null=True, blank=True)
    power_capacity_w = models.PositiveIntegerField(null=True, blank=True)
    cooling_capacity_w = models.PositiveIntegerField(null=True, blank=True)
    network_port_capacity = models.PositiveSmallIntegerField(null=True, blank=True)
    utilities = models.JSONField(default=dict, blank=True)

    @property
    def area_m2(self) -> Decimal | None:
        """Return floor area in square metres when both dimensions are known."""
        if self.length_m is None or self.width_m is None:
            return None
        return Decimal(str(self.length_m)) * Decimal(str(self.width_m))

    @property
    def slot_capacity(self) -> int | None:
        """Derive capacity from the grid rather than storing a second value."""
        if self.layout_rows is None or self.layout_columns is None:
            return None
        return self.layout_rows * self.layout_columns

    def clean(self) -> None:
        super().clean()
        self.floor_plan_revision = self.floor_plan_revision.strip()
        if (self.layout_rows is None) != (self.layout_columns is None):
            missing = "layout_rows" if self.layout_rows is None else "layout_columns"
            raise ValidationError({missing: "Layout rows and columns must be provided together."})
        self._sync_location_hierarchy()

    def _sync_location_hierarchy(self) -> None:
        """Keep country > city > building consistent (derive upwards from the building)."""
        if self.building_id and self.building.city_id:
            city = self.building.city
            if self.city_id and self.city_id != city.pk:
                raise ValidationError({"building": "The building is not in the selected city."})
            self.city = city
        if self.city_id and self.city.country_id:
            country = self.city.country
            if self.country_id and self.country_id != country.pk:
                raise ValidationError({"city": "The city is not in the selected country."})
            self.country = country

    def get_location_parent(self) -> None:
        return None

    def get_location_segment(self) -> str | None:
        """Return this room's geographic and local identifier."""
        parts = (
            self.country.code if self.country else None,
            self.city.name if self.city else None,
            self.building.name if self.building else None,
            f"{self.floor}F" if self.floor else None,
            super().get_location_segment(),
        )
        return self.LOCATION_SEPARATOR.join(part for part in parts if part) or None

    def __str__(self) -> str:
        return self.get_location_segment() or "Unnamed room"

    class Meta:
        app_label = "labs"
        ordering = ("sku",)
        constraints = [
            *ResourceModel.Meta.constraints,
            models.CheckConstraint(
                condition=models.Q(lifecycle_status__in=ResourceLifecycleStatus.values),
                name="room_lifecycle_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(access_policy__in=ResourceAccessPolicy.values),
                name="room_access_policy_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(layout_rows__isnull=True, layout_columns__isnull=True)
                    | models.Q(
                        layout_rows__isnull=False,
                        layout_columns__isnull=False,
                        layout_rows__gt=0,
                        layout_columns__gt=0,
                    )
                ),
                name="room_layout_positive_pair",
            ),
            models.CheckConstraint(
                condition=models.Q(length_m__isnull=True) | models.Q(length_m__gt=0),
                name="room_length_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(width_m__isnull=True) | models.Q(width_m__gt=0),
                name="room_width_positive",
            ),
        ]


class RoomStatusRecord(ResourceStatusRecordModel):
    room = models.ForeignKey(
        "labs.Room",
        related_name="status_records",
        on_delete=models.PROTECT,
    )
    status = models.CharField(
        max_length=255,
        choices=ResourceLifecycleStatus.choices,
    )

    class Meta:
        app_label = "labs"
        ordering = ("-created", "-id")
        indexes = [
            models.Index(fields=("room", "-created", "-id"), name="room_status_latest_idx"),
        ]
