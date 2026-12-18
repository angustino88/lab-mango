from typing import TYPE_CHECKING

from django.contrib.postgres.fields import ArrayField
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from model_utils.models import TimeStampedModel

from core.common.models import UserStampedModel
from core.labs.models.resource.base.resource import ResourceModel, ResourceStatusRecordModel
from core.labs.models.resource.base.status import ResourceAccessPolicy, ResourceLifecycleStatus
from core.labs.models.resource.location.physical_location import PhysicalLocationNode

if TYPE_CHECKING:
    from core.labs.models.resource.location.room import Room


class StationKind(models.TextChoices):
    """What a station physically is. Rack features (U mounting, rack shelves) apply to ``rack`` only."""

    RACK = "rack", "Rack"
    TABLE = "table", "Table / workbench"
    CABINET = "cabinet", "Cabinet"
    SHELF = "shelf", "Shelving"
    GENERIC = "generic", "Other / unspecified"


class StationType(TimeStampedModel, UserStampedModel):
    name = models.CharField(max_length=255, unique=True)
    kind = models.CharField(
        max_length=16,
        choices=StationKind.choices,
        default=StationKind.GENERIC,
        db_default=StationKind.GENERIC,
        help_text="Physical kind of stations of this type. Only rack-kind stations get rack units.",
    )
    default_rack_units = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(60)],
        help_text="Rack height in units (U) copied to a new station of this type when it has none.",
    )
    visual_model = models.ForeignKey(
        "labs.VisualModelAsset",
        related_name="station_types",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        help_text="3D model from the shared library shown on the 3D dashboard.",
    )

    def __str__(self) -> str:
        return self.name

    def normalize(self) -> None:
        """A new type created by name alone (reference-data API, workbook import) reads its kind and a rack's
        height from the name, as ``create_station_type`` does: "42U Test Rack" is a 42 U rack, not "Other"."""
        if not self._state.adding or self.kind != StationKind.GENERIC or self.default_rack_units is not None:
            return
        from core.labs.features.locations.stations.application.station_kind import classify_station_type

        self.kind, self.default_rack_units = classify_station_type(self.name)

    class Meta:
        app_label = "labs"
        ordering = ("name",)
        constraints = [
            models.CheckConstraint(condition=models.Q(kind__in=StationKind.values), name="station_type_kind_valid"),
            models.CheckConstraint(
                condition=models.Q(default_rack_units__isnull=True)
                | models.Q(kind=StationKind.RACK, default_rack_units__range=(1, 60)),
                name="station_type_rack_units_rack_only",
            ),
        ]


class Station(ResourceModel, PhysicalLocationNode):
    """A physical station optionally placed in one of its room's slots."""

    IMAGE_UPLOAD_FOLDER = "station"

    type = models.ForeignKey(
        "labs.StationType",
        related_name="stations",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
    )
    room = models.ForeignKey(
        "labs.Room",
        related_name="stations",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
    )
    slot = models.ForeignKey(
        "labs.RoomSlot",
        related_name="stations",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    visual_model = models.ForeignKey(
        "labs.VisualModelAsset",
        related_name="stations",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        help_text="3D model from the shared library shown on the 3D dashboard.",
    )
    position = ArrayField(
        models.FloatField(
            validators=[
                MinValueValidator(-1000000.0),
                MaxValueValidator(1000000.0),
            ],
        ),
        size=3,
        null=True,
        blank=True,
    )
    height_mm = models.PositiveIntegerField(null=True, blank=True)
    width_mm = models.PositiveIntegerField(null=True, blank=True)
    depth_mm = models.PositiveIntegerField(null=True, blank=True)
    orientation_degrees = models.PositiveSmallIntegerField(
        validators=[MaxValueValidator(359)],
        default=0,
    )
    max_load_kg = models.PositiveIntegerField(null=True, blank=True)
    bench_capacity = models.PositiveSmallIntegerField(null=True, blank=True)
    rack_units = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(60)],
        help_text="Usable rack height in units (U) for rack stations, e.g. 42. Empty for non-rack stations.",
    )
    max_concurrent_users = models.PositiveSmallIntegerField(null=True, blank=True)
    usable_surface_mm2 = models.PositiveBigIntegerField(null=True, blank=True)
    power_capacity_w = models.PositiveIntegerField(null=True, blank=True)
    power_reserved_w = models.PositiveIntegerField(default=0)
    cooling_capacity_w = models.PositiveIntegerField(null=True, blank=True)
    network_port_capacity = models.PositiveSmallIntegerField(null=True, blank=True)
    utilities = models.JSONField(default=dict, blank=True)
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
    safety_classification = models.CharField(max_length=64, blank=True, default="")
    storage_layout_version = models.PositiveIntegerField(default=0, db_default=0, editable=False)

    def clean(self) -> None:
        """Validate placement before writes and during explicit model validation."""
        super().clean()
        self.safety_classification = self.safety_classification.strip()
        if (
            self.power_capacity_w is not None
            and self.power_reserved_w > self.power_capacity_w
        ):
            raise ValidationError({
                "power_reserved_w": "Reserved power must not exceed station power capacity."
            })
        if self.slot_id is None:
            return
        if self.room_id is None:
            raise ValidationError({"slot": "A station must have a room before assigning a slot."})
        if self.slot.room_id != self.room_id:
            raise ValidationError({"slot": "The assigned slot must belong to the station's room."})

    @property
    def available_power_w(self) -> int | None:
        if self.power_capacity_w is None:
            return None
        return self.power_capacity_w - self.power_reserved_w

    def get_location_parent(self) -> "Room | None":
        """Return the containing room, or None for an unassigned station."""
        return self.room

    def get_location_segment(self) -> str | None:
        """Return the station's physical label, falling back to its SKU or name."""
        return self.label or self.sku or self.name

    class Meta:
        app_label = "labs"
        constraints = [*ResourceModel.Meta.constraints,
            models.CheckConstraint(
                condition=models.Q(lifecycle_status__in=ResourceLifecycleStatus.values),
                name="station_lifecycle_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(access_policy__in=ResourceAccessPolicy.values),
                name="station_access_policy_valid",
            ),
            models.UniqueConstraint(
                fields=("slot",),
                condition=models.Q(slot__isnull=False),
                name="station_slot_uniq",
            ),
        ]


class StationStatusRecord(ResourceStatusRecordModel):
    station = models.ForeignKey(
        "labs.Station",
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
            models.Index(fields=("station", "-created", "-id"), name="station_status_latest_idx"),
        ]
