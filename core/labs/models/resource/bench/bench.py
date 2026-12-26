from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import RangeOperators
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q

from core.labs.models.resource.base.resource import ResourceModel
from core.labs.models.resource.base.status import ResourceLifecycleStatus
from core.labs.models.resource.equipment.assignment import Int4Range, RackFace
from core.labs.models.resource.location.station_slot import StationSlotStatus


class Bench(ResourceModel):
    """A virtual test workspace optionally associated with a physical station.

    ResourceModel owns identity, ownership, images and timestamped deletion.
    EquipmentAssignment owns hardware placement; a bench does not create
    equipment, status or audit records when its setup location is read.
    """

    IMAGE_UPLOAD_FOLDER = "bench"

    # Bench is virtual. Lifecycle says whether the lab runs it (RS2 revisits OD3): "out of service" is
    # a downtime window (ResourceDowntime), and condition, availability and activity are computed,
    # never stored. Only an in-service, operational bench in an available station and room accepts bookings.
    LIFECYCLE_STATUSES = tuple(ResourceLifecycleStatus.choices)

    bench_group = models.ForeignKey(
        "labs.BenchGroup",
        related_name="benches",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        help_text="Function of the bench (e.g. Radar, Video). The owning team is ResourceModel.group.",
    )
    description = models.TextField(blank=True, default="")
    documentation_url = models.URLField(max_length=500, blank=True, default="")
    type = models.ForeignKey(
        "labs.BenchType",
        related_name="benches",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
    )
    setup_template = models.ForeignKey(
        "labs.BenchSetupTemplate",
        related_name="benches",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text="The set-up this bench is meant to follow; used to check its units and connections.",
    )
    setup_location = models.ForeignKey(
        "labs.Station",
        related_name="configured_benches",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
    )
    station_slot = models.OneToOneField(
        "labs.StationSlot",
        related_name="bench",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
    )
    visual_model = models.ForeignKey(
        "labs.VisualModelAsset",
        related_name="benches",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        help_text="3D model from the shared library shown on the 3D dashboard.",
    )
    lifecycle_status = models.CharField(
        max_length=32,
        choices=LIFECYCLE_STATUSES,
        default=ResourceLifecycleStatus.IN_SERVICE,
    )
    criticality = models.CharField(max_length=32, blank=True, default="")
    requested_power_w = models.PositiveIntegerField(null=True, blank=True)
    requested_load_kg = models.PositiveIntegerField(null=True, blank=True)
    requested_cooling_w = models.PositiveIntegerField(null=True, blank=True)
    required_utilities = models.JSONField(default=dict, blank=True)
    commissioning_date = models.DateField(null=True, blank=True)

    surface_width_mm = models.IntegerField(
        null=True, blank=True, validators=[MinValueValidator(100), MaxValueValidator(10000)]
    )
    surface_depth_mm = models.IntegerField(
        null=True, blank=True, validators=[MinValueValidator(100), MaxValueValidator(10000)]
    )
    shelf_count = models.PositiveSmallIntegerField(default=0, db_default=0, validators=[MaxValueValidator(4)])
    layout_version = models.PositiveIntegerField(default=0, db_default=0, editable=False)
    # A bench at a rack station is a rack shelf: lowest unit (1 = bottom), height in units and face; all or none.
    # Checked against the station's rack units and its mounted equipment by the bench commands.
    rack_unit = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(60)]
    )
    rack_unit_height = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(60)]
    )
    rack_face = models.CharField(max_length=8, choices=RackFace.choices, blank=True, default="")

    def clean(self) -> None:
        super().clean()
        rack = (self.rack_unit, self.rack_unit_height, self.rack_face or None)
        if any(value is not None for value in rack) and None in rack:
            raise ValidationError({"rack_unit": "Rack unit, height and face are set together."})
        if self.rack_unit is not None and self.setup_location_id is None:
            raise ValidationError({"rack_unit": "A rack shelf needs a setup location."})
        if (self.surface_width_mm is None) != (self.surface_depth_mm is None):
            raise ValidationError({"surface_width_mm": "Set both surface dimensions together or clear both."})
        self.criticality = self.criticality.strip()
        if self.station_slot_id is None:
            return
        if self.setup_location_id is None:
            raise ValidationError({
                "station_slot": "A bench must have a setup location before assigning a station slot."
            })
        if self.station_slot.station_id != self.setup_location_id:
            raise ValidationError({
                "station_slot": "The assigned slot must belong to the bench setup location."
            })
        if self.station_slot.status != StationSlotStatus.IN_SERVICE:
            raise ValidationError({"station_slot": "The assigned station slot is not available for bench placement."})
        if (
            self.type_id
            and self.station_slot.compatible_bench_types.exists()
            and not self.station_slot.compatible_bench_types.filter(pk=self.type_id).exists()
        ):
            raise ValidationError({"station_slot": "The assigned station slot is not compatible with this bench type."})
        if (
            self.requested_power_w is not None
            and self.station_slot.power_capacity_w is not None
            and self.requested_power_w > self.station_slot.power_capacity_w
        ):
            raise ValidationError({"requested_power_w": "Requested power exceeds station slot capacity."})
        if (
            self.requested_load_kg is not None
            and self.station_slot.max_load_kg is not None
            and self.requested_load_kg > self.station_slot.max_load_kg
        ):
            raise ValidationError({"requested_load_kg": "Requested load exceeds station slot capacity."})

    @property
    def setup_location_path(self) -> str:
        """Return the associated physical location path without becoming a location node."""
        if self.setup_location is None:
            return ""
        return self.setup_location.get_location_path()

    def __str__(self) -> str:
        return self.name or self.sku or "Unnamed bench"

    class Meta:
        app_label = "labs"
        verbose_name_plural = "benches"
        ordering = ("sku",)
        constraints = [
            *ResourceModel.Meta.constraints,
            models.CheckConstraint(
                condition=(
                    models.Q(surface_width_mm__isnull=True, surface_depth_mm__isnull=True)
                    | models.Q(
                        surface_width_mm__isnull=False,
                        surface_depth_mm__isnull=False,
                        surface_width_mm__range=(100, 10000),
                        surface_depth_mm__range=(100, 10000),
                    )
                ),
                name="bench_surface_complete",
            ),
            models.CheckConstraint(condition=models.Q(shelf_count__range=(0, 4)), name="bench_shelf_count_valid"),
            models.CheckConstraint(
                condition=models.Q(lifecycle_status__in=ResourceLifecycleStatus.values),
                name="bench_lifecycle_valid",
            ),
            # Rack shelf position: all three fields or none, only with a setup location, within 1..60 U.
            models.CheckConstraint(
                condition=(
                    Q(rack_unit__isnull=True, rack_unit_height__isnull=True, rack_face="")
                    | Q(
                        setup_location__isnull=False,
                        rack_unit__range=(1, 60),
                        rack_unit_height__range=(1, 60),
                        rack_face__in=RackFace.values,
                    )
                ),
                name="bench_rack_position",
            ),
            # Two live shelves never share a unit of the same rack.
            ExclusionConstraint(
                name="bench_rack_no_overlap",
                expressions=[
                    ("setup_location", RangeOperators.EQUAL),
                    (Int4Range("rack_unit", F("rack_unit") + F("rack_unit_height")), RangeOperators.OVERLAPS),
                ],
                condition=Q(deleted_at__isnull=True, rack_unit__isnull=False),
            ),
        ]
        indexes = [
            models.Index(fields=("setup_location", "deleted_at"), name="bench_location_deleted_idx"),
            models.Index(fields=("bench_group", "deleted_at"), name="bench_group_deleted_idx"),
            models.Index(fields=("type", "deleted_at"), name="bench_type_deleted_idx"),
        ]
