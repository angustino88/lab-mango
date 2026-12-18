"""Where a piece of equipment is: on a bench, at a station, in a room, or at an untracked place.

One table holds every placement so PostgreSQL can guarantee one active placement per unit
(``one_active_bench_per_equipment``; the name predates non-bench placements and is kept so
existing error mapping keeps working). ``EquipmentAssignment.objects`` returns bench placements
only, which is what every pre-existing reader means by "assignment". New code that needs every
placement uses ``EquipmentAssignment.all_placements`` or the ``EquipmentPlacement`` proxy.
See docs/proposals/equipment-management-redesign.md, step 1.
"""

from typing import ClassVar

from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import IntegerRangeField, RangeOperators
from django.db import models
from django.db.models import F, Q
from model_utils.models import TimeStampedModel

from core.common.models import UserStampedModel

LOCATION_NOTE_MAX_LENGTH = 255
STORAGE_COMPARTMENT_MAX_LENGTH = 64


class RackFace(models.TextChoices):
    FRONT = "front", "Front"
    REAR = "rear", "Rear"


class RackMountType(models.TextChoices):
    """How a rack-mounted unit is held: on slide rails, standing on a shelf, by its ears only, or in a 0U side channel."""

    RAILS = "rails", "Rails"
    SHELF = "shelf", "Shelf"
    EARS = "ears", "Ears"
    ZERO_U = "zero_u", "0U side channel"


class RackSide(models.TextChoices):
    LEFT = "left", "Left"
    RIGHT = "right", "Right"


RACK_DEPTH_MAX_MM = 1500


class Int4Range(models.Func):
    """SQL ``int4range(lower, upper, '[)')`` for exclusion constraints."""

    function = "INT4RANGE"
    output_field = IntegerRangeField()


class BenchPlacementManager(models.Manager):
    """Bench placements only: the historic meaning of an equipment assignment."""

    def get_queryset(self):
        return super().get_queryset().filter(bench__isnull=False)


class EquipmentAssignment(TimeStampedModel, UserStampedModel):
    bench = models.ForeignKey(
        "labs.Bench",
        related_name="equipment_assignments",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
    )
    station = models.ForeignKey(
        "labs.Station",
        related_name="equipment_placements",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
    )
    room = models.ForeignKey(
        "labs.Room",
        related_name="equipment_placements",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
    )
    location_note = models.CharField(
        max_length=LOCATION_NOTE_MAX_LENGTH,
        blank=True,
        default="",
        help_text="Required when no bench, station or room is set; otherwise an optional detail such as a shelf.",
    )
    equipment = models.ForeignKey(
        "labs.Equipment",
        related_name="bench_assignments",
        on_delete=models.PROTECT,
    )
    role = models.CharField(max_length=64, default="default")
    position = models.PositiveIntegerField(
        default=0,
        help_text="Display order of this equipment assignment within the bench; lower values appear first.",
    )
    monitor = models.BooleanField(default=False)
    storage_compartment = models.CharField(
        max_length=STORAGE_COMPARTMENT_MAX_LENGTH,
        blank=True,
        default="",
        help_text="Compartment ID (drawer, shelf, locker, tray) within a storage station.",
    )
    layout_x_mm = models.IntegerField(null=True, blank=True)
    layout_y_mm = models.IntegerField(null=True, blank=True)
    layout_level = models.SmallIntegerField(null=True, blank=True)
    layout_rotation_deg = models.SmallIntegerField(default=0, db_default=0)
    # Rack-mounted equipment at a station: lowest occupied unit (1 = bottom), height in units, mounting face.
    rack_unit = models.PositiveSmallIntegerField(null=True, blank=True)
    rack_unit_height = models.PositiveSmallIntegerField(null=True, blank=True)
    rack_face = models.CharField(max_length=8, choices=RackFace.choices, blank=True, default="")
    # How the unit is held (blank when not rack-mounted). A 0U unit sits in a side channel, uses no rack units and
    # spans rack_unit..rack_unit+rack_unit_height-1 of that channel.
    rack_mount_type = models.CharField(max_length=8, choices=RackMountType.choices, blank=True, default="")
    rack_zero_u_side = models.CharField(max_length=8, choices=RackSide.choices, blank=True, default="")
    # Depth from the mounting face, for half-depth units sharing units on both faces, and for depth clearance.
    rack_depth_mm = models.PositiveSmallIntegerField(null=True, blank=True)
    # A unit standing on a shelf: how far behind the mounting face its front sits.
    rack_shelf_offset_mm = models.PositiveSmallIntegerField(null=True, blank=True)
    assigned_at = models.DateTimeField()
    unassigned_at = models.DateTimeField(null=True, blank=True)

    objects: ClassVar[models.Manager] = BenchPlacementManager()
    all_placements: ClassVar[models.Manager] = models.Manager()

    @property
    def computer(self):
        return self.equipment

    @computer.setter
    def computer(self, val):
        self.equipment = val

    @property
    def target_type(self) -> str:
        if self.bench_id is not None:
            return "bench"
        if self.station_id is not None:
            return "station"
        if self.room_id is not None:
            return "room"
        return "note"

    class Meta:
        app_label = "labs"
        default_manager_name = "objects"
        base_manager_name = "all_placements"
        constraints = [
            models.UniqueConstraint(
                fields=("equipment",),
                condition=Q(unassigned_at__isnull=True),
                name="one_active_bench_per_equipment",
            ),
            models.CheckConstraint(
                condition=(Q(unassigned_at__isnull=True) | Q(unassigned_at__gte=F("assigned_at"))),
                name="assignment_end_after_start",
            ),
            models.CheckConstraint(
                condition=(
                    Q(bench__isnull=False, station__isnull=True, room__isnull=True)
                    | Q(bench__isnull=True, station__isnull=False, room__isnull=True)
                    | Q(bench__isnull=True, station__isnull=True, room__isnull=False)
                    | (Q(bench__isnull=True, station__isnull=True, room__isnull=True) & ~Q(location_note=""))
                ),
                name="equipment_placement_one_target",
            ),
            models.CheckConstraint(
                condition=(Q(bench__isnull=False) | Q(role="default", position=0, monitor=False)),
                name="equipment_placement_bench_fields",
            ),
            models.CheckConstraint(
                condition=Q(storage_compartment="") | Q(station__isnull=False, rack_unit__isnull=True),
                name="equipment_placement_storage_not_rack",
            ),
            models.CheckConstraint(
                condition=(
                    Q(layout_x_mm__isnull=True)
                    | Q(bench__isnull=False, unassigned_at__isnull=True)
                    | (
                        Q(station__isnull=False, unassigned_at__isnull=True, rack_unit__isnull=True)
                        & ~Q(storage_compartment="")
                    )
                ),
                name="equipment_placement_layout_bench_only",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        layout_x_mm__isnull=True,
                        layout_y_mm__isnull=True,
                        layout_level__isnull=True,
                        layout_rotation_deg=0,
                    )
                    | Q(
                        bench__isnull=False,
                        layout_x_mm__isnull=False,
                        layout_y_mm__isnull=False,
                        layout_level__isnull=False,
                    )
                    | Q(
                        station__isnull=False,
                        layout_x_mm__isnull=False,
                        layout_y_mm__isnull=False,
                        layout_level__isnull=True,
                    )
                ),
                name="equipment_placement_layout_complete",
            ),
            models.CheckConstraint(
                condition=(
                    (Q(layout_x_mm__isnull=True) | Q(layout_x_mm__range=(0, 10000)))
                    & (Q(layout_y_mm__isnull=True) | Q(layout_y_mm__range=(0, 10000)))
                    # A tier level: up to 4 shelves on a bench, or one of a rack model's (at most 32) compartments.
                    & (Q(layout_level__isnull=True) | Q(layout_level__range=(0, 31)))
                    & Q(layout_rotation_deg__range=(0, 359))
                ),
                name="equipment_placement_layout_range",
            ),
            # Rack position: all three fields or none, only for station placements, within 1..60 U.
            models.CheckConstraint(
                condition=(
                    Q(
                        rack_unit__isnull=True,
                        rack_unit_height__isnull=True,
                        rack_face="",
                        rack_mount_type="",
                        rack_zero_u_side="",
                        rack_depth_mm__isnull=True,
                        rack_shelf_offset_mm__isnull=True,
                    )
                    | Q(
                        station__isnull=False,
                        rack_unit__gte=1,
                        rack_unit_height__gte=1,
                        rack_unit_height__lte=60,
                        rack_face__in=RackFace.values,
                        rack_mount_type__in=RackMountType.values,
                    )
                ),
                name="equipment_placement_rack_position",
            ),
            # Mount details: a side only for 0U, a shelf offset only on a shelf, depths within 1..1500 mm.
            models.CheckConstraint(
                condition=(
                    (
                        Q(rack_mount_type=RackMountType.ZERO_U, rack_zero_u_side__in=RackSide.values)
                        | (~Q(rack_mount_type=RackMountType.ZERO_U) & Q(rack_zero_u_side=""))
                    )
                    & (Q(rack_shelf_offset_mm__isnull=True) | Q(rack_mount_type=RackMountType.SHELF))
                    & (Q(rack_shelf_offset_mm__isnull=True) | Q(rack_shelf_offset_mm__lte=RACK_DEPTH_MAX_MM))
                    & (Q(rack_depth_mm__isnull=True) | Q(rack_depth_mm__range=(1, RACK_DEPTH_MAX_MM)))
                ),
                name="equipment_placement_rack_mount",
            ),
            # Two active units in the rack never share a unit on the same face. Units on opposite faces may share
            # units when both are shallow enough; place_equipment checks their depths under the station lock.
            ExclusionConstraint(
                name="equipment_placement_rack_no_overlap",
                expressions=[
                    ("station", RangeOperators.EQUAL),
                    ("rack_face", RangeOperators.EQUAL),
                    (Int4Range("rack_unit", F("rack_unit") + F("rack_unit_height")), RangeOperators.OVERLAPS),
                ],
                condition=Q(unassigned_at__isnull=True, rack_unit__isnull=False) & ~Q(rack_mount_type="zero_u"),
            ),
            # Two 0U units never overlap in the same side channel.
            ExclusionConstraint(
                name="equipment_placement_zero_u_no_overlap",
                expressions=[
                    ("station", RangeOperators.EQUAL),
                    ("rack_zero_u_side", RangeOperators.EQUAL),
                    (Int4Range("rack_unit", F("rack_unit") + F("rack_unit_height")), RangeOperators.OVERLAPS),
                ],
                condition=Q(unassigned_at__isnull=True, rack_mount_type="zero_u"),
            ),
        ]
        indexes = [
            models.Index(
                fields=("bench", "position"),
                condition=Q(unassigned_at__isnull=True),
                name="equipment_assign_bench_idx",
            ),
            models.Index(
                fields=("station", "storage_compartment"),
                condition=Q(unassigned_at__isnull=True, station__isnull=False),
                name="equipment_assign_station_idx",
            ),
        ]


class EquipmentPlacement(EquipmentAssignment):
    """Every placement (bench, station, room, untracked place); same table as ``EquipmentAssignment``."""

    objects: ClassVar[models.Manager] = models.Manager()

    class Meta:
        proxy = True
        app_label = "labs"
        default_manager_name = "objects"
