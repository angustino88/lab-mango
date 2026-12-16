"""Persistent 3D DCIM facility topology: power chain, cooling, structured cabling and thermal containment.

Owned by ``core.labs.features.dcim_topology``. Every entity belongs to a single ``Room`` (``CASCADE`` on
room hard-delete; rooms are normally soft-deleted). Cross-entity room alignment and topology invariants are
enforced in both PostgreSQL constraints and application commands.
"""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q
from model_utils.models import TimeStampedModel

from core.common.models import UserStampedModel


class DcimNodeKind(models.TextChoices):
    """Facility infrastructure asset category placed on the room floor, ceiling, or plenum."""

    UPS = "ups", "UPS"
    PDU = "pdu", "Floor PDU"
    BUSWAY = "busway", "Overhead busway"
    CRAC = "crac", "CRAC cooling unit"
    CRAH = "crah", "CRAH cooling unit"
    CABLE_TRAY = "cable_tray", "Overhead cable tray"
    PATCH_PANEL = "patch_panel", "Core switch / patch panel"
    IN_ROW_COOLER = "in_row_cooler", "In-row cooler"
    REAR_DOOR_HEAT_EXCHANGER = "rear_door_hx", "Rear-door heat exchanger"
    FIRE_PANEL = "fire_panel", "Fire alarm / suppression panel"
    LEAK_SENSOR = "leak_sensor", "Leak detection sensor"


class PowerFeedBus(models.TextChoices):
    """Electrical redundancy bus identity for A/B failover and SPOF modeling."""

    NONE = "none", "Unassigned"
    FEED_A = "feed_a", "Feed A"
    FEED_B = "feed_b", "Feed B"
    DUAL = "dual", "Dual (A + B)"


class DcimLinkType(models.TextChoices):
    """Physical connectivity medium traced between infrastructure nodes and stations."""

    POWER = "power", "Power circuit"
    FIBER = "fiber", "Fiber optic trunk"
    COPPER = "copper", "Copper patch"
    COOLING = "cooling", "Chilled water / airflow loop"


class CablePathway(models.TextChoices):
    """Physical routing plane for 3D cable and busway splines."""

    OVERHEAD = "overhead", "Overhead ladder tray"
    UNDERFLOOR = "underfloor", "Raised-floor plenum"
    DIRECT = "direct", "Direct run"


class ContainmentZoneType(models.TextChoices):
    """Thermal aisle containment classification."""

    COLD_AISLE = "cold_aisle", "Cold aisle containment"
    HOT_AISLE = "hot_aisle", "Hot aisle containment"
    AMBIENT = "ambient", "Ambient room zone"


class AshraeClass(models.TextChoices):
    """ASHRAE TC 9.9 (5th Ed.) thermal operating envelope."""

    RECOMMENDED = "recommended", "ASHRAE Recommended (18–27 °C)"
    A1 = "a1", "Class A1 (15–32 °C)"
    A2 = "a2", "Class A2 (10–35 °C)"
    A3 = "a3", "Class A3 (5–40 °C)"
    A4 = "a4", "Class A4 (5–45 °C)"
    H1 = "h1", "Class H1 High-Density (18–22 °C)"


class DcimInfrastructureNode(TimeStampedModel, UserStampedModel):
    """Physical facility infrastructure unit (UPS, PDU, Busway, CRAC/CRAH, Cable Tray, Patch Panel) in a room."""

    room = models.ForeignKey(
        "labs.Room",
        related_name="dcim_nodes",
        on_delete=models.CASCADE,
    )
    code = models.CharField(
        max_length=32,
        help_text="Short unique facility identifier inside the room, e.g. PDU-A1 or CRAC-01.",
    )
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=24, choices=DcimNodeKind.choices)
    power_feed = models.CharField(max_length=16, choices=PowerFeedBus.choices, default=PowerFeedBus.NONE)
    visual_model = models.ForeignKey(
        "labs.VisualModelAsset",
        related_name="dcim_nodes",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text="3D model drawn for this node; without one the room draws a box in the kind's colour.",
    )
    position_x_mm = models.IntegerField(
        validators=[MinValueValidator(-100000), MaxValueValidator(100000)],
        help_text="Node centre from the room back-left corner across room width (mm).",
    )
    position_y_mm = models.IntegerField(
        validators=[MinValueValidator(-100000), MaxValueValidator(100000)],
        help_text="Node centre from the room back-left corner along room length (mm).",
    )
    elevation_mm = models.IntegerField(
        default=0,
        validators=[MinValueValidator(-2000), MaxValueValidator(10000)],
        help_text="Vertical base elevation from finished floor (mm). Negative = underfloor plenum; >2000 = overhead.",
    )
    width_mm = models.PositiveIntegerField(
        default=800,
        validators=[MinValueValidator(100), MaxValueValidator(20000)],
    )
    depth_mm = models.PositiveIntegerField(
        default=800,
        validators=[MinValueValidator(100), MaxValueValidator(20000)],
    )
    height_mm = models.PositiveIntegerField(
        default=2000,
        validators=[MinValueValidator(50), MaxValueValidator(6000)],
    )
    orientation_degrees = models.PositiveSmallIntegerField(
        default=0,
        validators=[MaxValueValidator(359)],
    )
    rated_power_w = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Rated electrical distribution capacity in watts (UPS, PDU, busway).",
    )
    rated_cooling_w = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Rated sensible cooling capacity in watts (CRAC, CRAH).",
    )
    supply_air_temp_c = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("5.00")), MaxValueValidator(Decimal("40.00"))],
        help_text="Supply air temperature setpoint in degrees Celsius (CRAC, CRAH).",
    )
    airflow_cfm = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Design airflow volume in cubic feet per minute (CRAC, CRAH).",
    )
    is_redundant = models.BooleanField(
        default=False,
        help_text="Whether this unit participates in N+1 or 2N redundancy.",
    )
    metadata = models.JSONField(default=dict, blank=True)

    def clean(self) -> None:
        super().clean()
        self.code = self.code.strip().upper()
        self.name = self.name.strip()
        if not self.code:
            raise ValidationError({"code": "Enter a facility node code."})
        if not self.name:
            raise ValidationError({"name": "Enter a facility node name."})

    def __str__(self) -> str:
        return f"{self.code} ({self.name})"

    class Meta:
        app_label = "labs"
        ordering = ("room", "kind", "code", "id")
        constraints = [
            models.UniqueConstraint(fields=("room", "code"), name="dcim_node_room_code_uniq"),
            models.CheckConstraint(condition=Q(kind__in=DcimNodeKind.values), name="dcim_node_kind_valid"),
            models.CheckConstraint(condition=Q(power_feed__in=PowerFeedBus.values), name="dcim_node_feed_valid"),
            models.CheckConstraint(condition=Q(orientation_degrees__range=(0, 359)), name="dcim_node_orient_valid"),
            models.CheckConstraint(
                condition=Q(
                    width_mm__range=(100, 20000),
                    depth_mm__range=(100, 20000),
                    height_mm__range=(50, 6000),
                ),
                name="dcim_node_dims_valid",
            ),
        ]
        indexes = [
            models.Index(fields=("room", "kind"), name="dcim_node_room_kind_idx"),
        ]


class DcimTopologyLink(TimeStampedModel, UserStampedModel):
    """Directed power circuit, fiber/copper cable, or cooling loop connecting two endpoints inside a room."""

    room = models.ForeignKey(
        "labs.Room",
        related_name="dcim_links",
        on_delete=models.CASCADE,
    )
    label = models.CharField(max_length=64, blank=True, default="")
    link_type = models.CharField(max_length=16, choices=DcimLinkType.choices)
    power_feed = models.CharField(max_length=16, choices=PowerFeedBus.choices, default=PowerFeedBus.NONE)
    pathway = models.CharField(max_length=16, choices=CablePathway.choices, default=CablePathway.OVERHEAD)
    source_node = models.ForeignKey(
        DcimInfrastructureNode,
        related_name="outgoing_links",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    source_station = models.ForeignKey(
        "labs.Station",
        related_name="dcim_outgoing_links",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    target_node = models.ForeignKey(
        DcimInfrastructureNode,
        related_name="incoming_links",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    target_station = models.ForeignKey(
        "labs.Station",
        related_name="dcim_incoming_links",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
    )
    rated_capacity_w = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Circuit breaker or whip rating in watts for power links.",
    )
    bandwidth_gbps = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
        help_text="Nominal link speed in Gbps for fiber or copper trunks.",
    )
    source_port = models.CharField(max_length=64, blank=True, default="")
    target_port = models.CharField(max_length=64, blank=True, default="")
    waypoints_mm = models.JSONField(
        default=list,
        blank=True,
        help_text="Optional list of intermediate [x_mm, y_mm, elevation_mm] routing waypoints.",
    )

    def clean(self) -> None:
        super().clean()
        self.label = self.label.strip()
        self.source_port = self.source_port.strip()
        self.target_port = self.target_port.strip()
        errors: dict[str, str] = {}
        if (self.source_node_id is None) == (self.source_station_id is None):
            errors["source_node"] = "Specify exactly one source: either source_node or source_station."
        if (self.target_node_id is None) == (self.target_station_id is None):
            errors["target_node"] = "Specify exactly one target: either target_node or target_station."
        if self.source_node_id is not None and self.source_node_id == self.target_node_id:
            errors["target_node"] = "A topology link cannot connect a node to itself."
        if self.source_station_id is not None and self.source_station_id == self.target_station_id:
            errors["target_station"] = "A topology link cannot connect a station to itself."
        if self.room_id is not None:
            if (
                self.source_node_id is not None
                and self.source_node is not None
                and self.source_node.room_id != self.room_id
            ):
                errors["source_node"] = "Source node must belong to the same room."
            if (
                self.target_node_id is not None
                and self.target_node is not None
                and self.target_node.room_id != self.room_id
            ):
                errors["target_node"] = "Target node must belong to the same room."
            if (
                self.source_station_id is not None
                and self.source_station is not None
                and self.source_station.room_id != self.room_id
            ):
                errors["source_station"] = "Source station must belong to the same room."
            if (
                self.target_station_id is not None
                and self.target_station is not None
                and self.target_station.room_id != self.room_id
            ):
                errors["target_station"] = "Target station must belong to the same room."
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return self.label or f"{self.link_type} link #{self.pk}"

    class Meta:
        app_label = "labs"
        ordering = ("room", "link_type", "id")
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(source_node__isnull=False, source_station__isnull=True)
                    | Q(source_node__isnull=True, source_station__isnull=False)
                ),
                name="dcim_link_one_source",
            ),
            models.CheckConstraint(
                condition=(
                    Q(target_node__isnull=False, target_station__isnull=True)
                    | Q(target_node__isnull=True, target_station__isnull=False)
                ),
                name="dcim_link_one_target",
            ),
            models.CheckConstraint(
                condition=~(
                    Q(source_node=F("target_node"), source_node__isnull=False)
                    | Q(source_station=F("target_station"), source_station__isnull=False)
                ),
                name="dcim_link_no_self_loop",
            ),
            models.CheckConstraint(condition=Q(link_type__in=DcimLinkType.values), name="dcim_link_type_valid"),
            models.CheckConstraint(condition=Q(power_feed__in=PowerFeedBus.values), name="dcim_link_feed_valid"),
            models.CheckConstraint(condition=Q(pathway__in=CablePathway.values), name="dcim_link_pathway_valid"),
        ]
        indexes = [
            models.Index(fields=("room", "link_type"), name="dcim_link_room_type_idx"),
        ]


class DcimContainmentZone(TimeStampedModel, UserStampedModel):
    """Hot/cold aisle thermal containment envelope and ASHRAE TC 9.9 operating target inside a room."""

    room = models.ForeignKey(
        "labs.Room",
        related_name="dcim_containment_zones",
        on_delete=models.CASCADE,
    )
    code = models.CharField(max_length=32)
    name = models.CharField(max_length=120)
    zone_type = models.CharField(max_length=24, choices=ContainmentZoneType.choices)
    ashrae_class = models.CharField(
        max_length=16,
        choices=AshraeClass.choices,
        default=AshraeClass.RECOMMENDED,
    )
    x_mm = models.IntegerField(
        validators=[MinValueValidator(-100000), MaxValueValidator(100000)],
        help_text="Zone centre from the room back-left corner across room width (mm).",
    )
    y_mm = models.IntegerField(
        validators=[MinValueValidator(-100000), MaxValueValidator(100000)],
        help_text="Zone centre from the room back-left corner along room length (mm).",
    )
    width_mm = models.PositiveIntegerField(validators=[MinValueValidator(200), MaxValueValidator(50000)])
    depth_mm = models.PositiveIntegerField(validators=[MinValueValidator(200), MaxValueValidator(50000)])
    height_mm = models.PositiveIntegerField(
        default=2400,
        validators=[MinValueValidator(500), MaxValueValidator(6000)],
    )
    target_temp_min_c = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("18.00"),
        validators=[MinValueValidator(Decimal("0.00")), MaxValueValidator(Decimal("60.00"))],
    )
    target_temp_max_c = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("27.00"),
        validators=[MinValueValidator(Decimal("0.00")), MaxValueValidator(Decimal("65.00"))],
    )
    is_enclosed = models.BooleanField(
        default=True,
        help_text="Whether physical containment doors and roof panels enclose this aisle.",
    )

    def clean(self) -> None:
        super().clean()
        self.code = self.code.strip().upper()
        self.name = self.name.strip()
        errors: dict[str, str] = {}
        if not self.code:
            errors["code"] = "Enter a containment zone code."
        if not self.name:
            errors["name"] = "Enter a containment zone name."
        if self.target_temp_max_c <= self.target_temp_min_c:
            errors["target_temp_max_c"] = "Maximum target temperature must exceed minimum target temperature."
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.code} ({self.name})"

    class Meta:
        app_label = "labs"
        ordering = ("room", "zone_type", "code", "id")
        constraints = [
            models.UniqueConstraint(fields=("room", "code"), name="dcim_zone_room_code_uniq"),
            models.CheckConstraint(condition=Q(zone_type__in=ContainmentZoneType.values), name="dcim_zone_type_valid"),
            models.CheckConstraint(condition=Q(ashrae_class__in=AshraeClass.values), name="dcim_zone_ashrae_valid"),
            models.CheckConstraint(
                condition=Q(target_temp_max_c__gt=F("target_temp_min_c")),
                name="dcim_zone_temp_range_valid",
            ),
            models.CheckConstraint(
                condition=Q(
                    width_mm__range=(200, 50000),
                    depth_mm__range=(200, 50000),
                    height_mm__range=(500, 6000),
                ),
                name="dcim_zone_dims_valid",
            ),
        ]
        indexes = [
            models.Index(fields=("room", "zone_type"), name="dcim_zone_room_type_idx"),
        ]
