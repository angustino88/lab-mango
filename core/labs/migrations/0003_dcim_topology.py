"""Super DCIM 3D facility topology: infrastructure nodes, topology links and containment zones
(core/labs/features/dcim_topology/docs/architecture.md).

Written plan (AGENTS.md rule 6). Additive only: three new tables with their constraints and indexes; no existing
table or row changes, so deployed clients are unaffected. Ordered after the telemetry migration only to keep
one linear history; the two do not depend on each other.

Rollback: `migrate labs 0002` drops the three tables (topology entered since is lost; nothing else references
them).
"""

from decimal import Decimal

import django.core.validators
import django.db.models.deletion
import django.utils.timezone
import model_utils.fields
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("labs", "0002_telemetry_history"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="DcimInfrastructureNode",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                (
                    "code",
                    models.CharField(
                        help_text="Short unique facility identifier inside the room, e.g. PDU-A1 or CRAC-01.",
                        max_length=32,
                    ),
                ),
                ("name", models.CharField(max_length=120)),
                (
                    "kind",
                    models.CharField(
                        choices=[
                            ("ups", "UPS"),
                            ("pdu", "Floor PDU"),
                            ("busway", "Overhead busway"),
                            ("crac", "CRAC cooling unit"),
                            ("crah", "CRAH cooling unit"),
                            ("cable_tray", "Overhead cable tray"),
                            ("patch_panel", "Core switch / patch panel"),
                        ],
                        max_length=24,
                    ),
                ),
                (
                    "power_feed",
                    models.CharField(
                        choices=[
                            ("none", "Unassigned"),
                            ("feed_a", "Feed A"),
                            ("feed_b", "Feed B"),
                            ("dual", "Dual (A + B)"),
                        ],
                        default="none",
                        max_length=16,
                    ),
                ),
                (
                    "position_x_mm",
                    models.IntegerField(
                        help_text="Node centre from the room back-left corner across room width (mm).",
                        validators=[
                            django.core.validators.MinValueValidator(-100000),
                            django.core.validators.MaxValueValidator(100000),
                        ],
                    ),
                ),
                (
                    "position_y_mm",
                    models.IntegerField(
                        help_text="Node centre from the room back-left corner along room length (mm).",
                        validators=[
                            django.core.validators.MinValueValidator(-100000),
                            django.core.validators.MaxValueValidator(100000),
                        ],
                    ),
                ),
                (
                    "elevation_mm",
                    models.IntegerField(
                        default=0,
                        help_text="Vertical base elevation from finished floor (mm). Negative = underfloor plenum; >2000 = overhead.",
                        validators=[
                            django.core.validators.MinValueValidator(-2000),
                            django.core.validators.MaxValueValidator(10000),
                        ],
                    ),
                ),
                (
                    "width_mm",
                    models.PositiveIntegerField(
                        default=800,
                        validators=[
                            django.core.validators.MinValueValidator(100),
                            django.core.validators.MaxValueValidator(20000),
                        ],
                    ),
                ),
                (
                    "depth_mm",
                    models.PositiveIntegerField(
                        default=800,
                        validators=[
                            django.core.validators.MinValueValidator(100),
                            django.core.validators.MaxValueValidator(20000),
                        ],
                    ),
                ),
                (
                    "height_mm",
                    models.PositiveIntegerField(
                        default=2000,
                        validators=[
                            django.core.validators.MinValueValidator(50),
                            django.core.validators.MaxValueValidator(6000),
                        ],
                    ),
                ),
                (
                    "orientation_degrees",
                    models.PositiveSmallIntegerField(
                        default=0,
                        validators=[django.core.validators.MaxValueValidator(359)],
                    ),
                ),
                (
                    "rated_power_w",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Rated electrical distribution capacity in watts (UPS, PDU, busway).",
                        null=True,
                    ),
                ),
                (
                    "rated_cooling_w",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Rated sensible cooling capacity in watts (CRAC, CRAH).",
                        null=True,
                    ),
                ),
                (
                    "supply_air_temp_c",
                    models.DecimalField(
                        blank=True,
                        decimal_places=2,
                        help_text="Supply air temperature setpoint in degrees Celsius (CRAC, CRAH).",
                        max_digits=5,
                        null=True,
                        validators=[
                            django.core.validators.MinValueValidator(Decimal("5.00")),
                            django.core.validators.MaxValueValidator(Decimal("40.00")),
                        ],
                    ),
                ),
                (
                    "airflow_cfm",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Design airflow volume in cubic feet per minute (CRAC, CRAH).",
                        null=True,
                    ),
                ),
                (
                    "is_redundant",
                    models.BooleanField(
                        default=False,
                        help_text="Whether this unit participates in N+1 or 2N redundancy.",
                    ),
                ),
                ("metadata", models.JSONField(blank=True, default=dict)),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "room",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="dcim_nodes",
                        to="labs.room",
                    ),
                ),
            ],
            options={
                "ordering": ("room", "kind", "code", "id"),
            },
        ),
        migrations.CreateModel(
            name="DcimTopologyLink",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("label", models.CharField(blank=True, default="", max_length=64)),
                (
                    "link_type",
                    models.CharField(
                        choices=[
                            ("power", "Power circuit"),
                            ("fiber", "Fiber optic trunk"),
                            ("copper", "Copper patch"),
                            ("cooling", "Chilled water / airflow loop"),
                        ],
                        max_length=16,
                    ),
                ),
                (
                    "power_feed",
                    models.CharField(
                        choices=[
                            ("none", "Unassigned"),
                            ("feed_a", "Feed A"),
                            ("feed_b", "Feed B"),
                            ("dual", "Dual (A + B)"),
                        ],
                        default="none",
                        max_length=16,
                    ),
                ),
                (
                    "pathway",
                    models.CharField(
                        choices=[
                            ("overhead", "Overhead ladder tray"),
                            ("underfloor", "Raised-floor plenum"),
                            ("direct", "Direct run"),
                        ],
                        default="overhead",
                        max_length=16,
                    ),
                ),
                (
                    "rated_capacity_w",
                    models.PositiveIntegerField(
                        blank=True,
                        help_text="Circuit breaker or whip rating in watts for power links.",
                        null=True,
                    ),
                ),
                (
                    "bandwidth_gbps",
                    models.DecimalField(
                        blank=True,
                        decimal_places=2,
                        help_text="Nominal link speed in Gbps for fiber or copper trunks.",
                        max_digits=8,
                        null=True,
                        validators=[django.core.validators.MinValueValidator(Decimal("0.01"))],
                    ),
                ),
                (
                    "source_port",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                (
                    "target_port",
                    models.CharField(blank=True, default="", max_length=64),
                ),
                (
                    "waypoints_mm",
                    models.JSONField(
                        blank=True,
                        default=list,
                        help_text="Optional list of intermediate [x_mm, y_mm, elevation_mm] routing waypoints.",
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "room",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="dcim_links",
                        to="labs.room",
                    ),
                ),
                (
                    "source_node",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="outgoing_links",
                        to="labs.dciminfrastructurenode",
                    ),
                ),
                (
                    "source_station",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="dcim_outgoing_links",
                        to="labs.station",
                    ),
                ),
                (
                    "target_node",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="incoming_links",
                        to="labs.dciminfrastructurenode",
                    ),
                ),
                (
                    "target_station",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="dcim_incoming_links",
                        to="labs.station",
                    ),
                ),
            ],
            options={
                "ordering": ("room", "link_type", "id"),
            },
        ),
        migrations.CreateModel(
            name="DcimContainmentZone",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "created",
                    model_utils.fields.AutoCreatedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="created",
                    ),
                ),
                (
                    "modified",
                    model_utils.fields.AutoLastModifiedField(
                        default=django.utils.timezone.now,
                        editable=False,
                        verbose_name="modified",
                    ),
                ),
                ("code", models.CharField(max_length=32)),
                ("name", models.CharField(max_length=120)),
                (
                    "zone_type",
                    models.CharField(
                        choices=[
                            ("cold_aisle", "Cold aisle containment"),
                            ("hot_aisle", "Hot aisle containment"),
                            ("ambient", "Ambient room zone"),
                        ],
                        max_length=24,
                    ),
                ),
                (
                    "ashrae_class",
                    models.CharField(
                        choices=[
                            ("recommended", "ASHRAE Recommended (18–27 °C)"),
                            ("a1", "Class A1 (15–32 °C)"),
                            ("a2", "Class A2 (10–35 °C)"),
                            ("a3", "Class A3 (5–40 °C)"),
                            ("a4", "Class A4 (5–45 °C)"),
                            ("h1", "Class H1 High-Density (18–22 °C)"),
                        ],
                        default="recommended",
                        max_length=16,
                    ),
                ),
                (
                    "x_mm",
                    models.IntegerField(
                        help_text="Zone centre from the room back-left corner across room width (mm).",
                        validators=[
                            django.core.validators.MinValueValidator(-100000),
                            django.core.validators.MaxValueValidator(100000),
                        ],
                    ),
                ),
                (
                    "y_mm",
                    models.IntegerField(
                        help_text="Zone centre from the room back-left corner along room length (mm).",
                        validators=[
                            django.core.validators.MinValueValidator(-100000),
                            django.core.validators.MaxValueValidator(100000),
                        ],
                    ),
                ),
                (
                    "width_mm",
                    models.PositiveIntegerField(
                        validators=[
                            django.core.validators.MinValueValidator(200),
                            django.core.validators.MaxValueValidator(50000),
                        ]
                    ),
                ),
                (
                    "depth_mm",
                    models.PositiveIntegerField(
                        validators=[
                            django.core.validators.MinValueValidator(200),
                            django.core.validators.MaxValueValidator(50000),
                        ]
                    ),
                ),
                (
                    "height_mm",
                    models.PositiveIntegerField(
                        default=2400,
                        validators=[
                            django.core.validators.MinValueValidator(500),
                            django.core.validators.MaxValueValidator(6000),
                        ],
                    ),
                ),
                (
                    "target_temp_min_c",
                    models.DecimalField(
                        decimal_places=2,
                        default=Decimal("18.00"),
                        max_digits=5,
                        validators=[
                            django.core.validators.MinValueValidator(Decimal("0.00")),
                            django.core.validators.MaxValueValidator(Decimal("60.00")),
                        ],
                    ),
                ),
                (
                    "target_temp_max_c",
                    models.DecimalField(
                        decimal_places=2,
                        default=Decimal("27.00"),
                        max_digits=5,
                        validators=[
                            django.core.validators.MinValueValidator(Decimal("0.00")),
                            django.core.validators.MaxValueValidator(Decimal("65.00")),
                        ],
                    ),
                ),
                (
                    "is_enclosed",
                    models.BooleanField(
                        default=True,
                        help_text="Whether physical containment doors and roof panels enclose this aisle.",
                    ),
                ),
                (
                    "creator",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_creator",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created by",
                    ),
                ),
                (
                    "last_modified_by",
                    models.ForeignKey(
                        blank=True,
                        editable=False,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(app_label)s_%(class)s_last_modified_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last modified by",
                    ),
                ),
                (
                    "room",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="dcim_containment_zones",
                        to="labs.room",
                    ),
                ),
            ],
            options={
                "ordering": ("room", "zone_type", "code", "id"),
                "indexes": [models.Index(fields=["room", "zone_type"], name="dcim_zone_room_type_idx")],
                "constraints": [
                    models.UniqueConstraint(fields=("room", "code"), name="dcim_zone_room_code_uniq"),
                    models.CheckConstraint(
                        condition=models.Q(("zone_type__in", ["cold_aisle", "hot_aisle", "ambient"])),
                        name="dcim_zone_type_valid",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            (
                                "ashrae_class__in",
                                ["recommended", "a1", "a2", "a3", "a4", "h1"],
                            )
                        ),
                        name="dcim_zone_ashrae_valid",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("target_temp_max_c__gt", models.F("target_temp_min_c"))),
                        name="dcim_zone_temp_range_valid",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("depth_mm__range", (200, 50000)),
                            ("height_mm__range", (500, 6000)),
                            ("width_mm__range", (200, 50000)),
                        ),
                        name="dcim_zone_dims_valid",
                    ),
                ],
            },
        ),
        migrations.AddIndex(
            model_name="dciminfrastructurenode",
            index=models.Index(fields=["room", "kind"], name="dcim_node_room_kind_idx"),
        ),
        migrations.AddConstraint(
            model_name="dciminfrastructurenode",
            constraint=models.UniqueConstraint(fields=("room", "code"), name="dcim_node_room_code_uniq"),
        ),
        migrations.AddConstraint(
            model_name="dciminfrastructurenode",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "kind__in",
                        [
                            "ups",
                            "pdu",
                            "busway",
                            "crac",
                            "crah",
                            "cable_tray",
                            "patch_panel",
                        ],
                    )
                ),
                name="dcim_node_kind_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="dciminfrastructurenode",
            constraint=models.CheckConstraint(
                condition=models.Q(("power_feed__in", ["none", "feed_a", "feed_b", "dual"])),
                name="dcim_node_feed_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="dciminfrastructurenode",
            constraint=models.CheckConstraint(
                condition=models.Q(("orientation_degrees__range", (0, 359))),
                name="dcim_node_orient_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="dciminfrastructurenode",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("depth_mm__range", (100, 20000)),
                    ("height_mm__range", (50, 6000)),
                    ("width_mm__range", (100, 20000)),
                ),
                name="dcim_node_dims_valid",
            ),
        ),
        migrations.AddIndex(
            model_name="dcimtopologylink",
            index=models.Index(fields=["room", "link_type"], name="dcim_link_room_type_idx"),
        ),
        migrations.AddConstraint(
            model_name="dcimtopologylink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("source_node__isnull", False), ("source_station__isnull", True)),
                    models.Q(("source_node__isnull", True), ("source_station__isnull", False)),
                    _connector="OR",
                ),
                name="dcim_link_one_source",
            ),
        ),
        migrations.AddConstraint(
            model_name="dcimtopologylink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("target_node__isnull", False), ("target_station__isnull", True)),
                    models.Q(("target_node__isnull", True), ("target_station__isnull", False)),
                    _connector="OR",
                ),
                name="dcim_link_one_target",
            ),
        ),
        migrations.AddConstraint(
            model_name="dcimtopologylink",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("source_node", models.F("target_node")),
                        ("source_node__isnull", False),
                    ),
                    models.Q(
                        ("source_station", models.F("target_station")),
                        ("source_station__isnull", False),
                    ),
                    _connector="OR",
                    _negated=True,
                ),
                name="dcim_link_no_self_loop",
            ),
        ),
        migrations.AddConstraint(
            model_name="dcimtopologylink",
            constraint=models.CheckConstraint(
                condition=models.Q(("link_type__in", ["power", "fiber", "copper", "cooling"])),
                name="dcim_link_type_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="dcimtopologylink",
            constraint=models.CheckConstraint(
                condition=models.Q(("power_feed__in", ["none", "feed_a", "feed_b", "dual"])),
                name="dcim_link_feed_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="dcimtopologylink",
            constraint=models.CheckConstraint(
                condition=models.Q(("pathway__in", ["overhead", "underfloor", "direct"])),
                name="dcim_link_pathway_valid",
            ),
        ),
    ]
