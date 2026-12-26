"""Bench setup templates: the equipment a kind of bench set-up needs (owned by the benches feature).

A template is reference data that lab operators maintain. It lists requirement lines, each "N units that
match these criteria", and optionally the connections those units need (which line feeds or drives which).
Checking a template against the inventory, or against one bench, is a read (``equipment`` feature
``check_setup_requirements`` and ``check_required_connections``); a template never reserves, assigns or connects
anything. A bench may name the template it follows (``Bench.setup_template``).

Deletion: a template may be deleted outright; its lines go with it (they mean nothing alone). A line
protects the equipment reference data it names, like every other reference to it.
"""

from django.db import models
from django.db.models import F, Q
from model_utils.models import TimeStampedModel

from core.common.models import UserStampedModel
from core.labs.models.resource.equipment.connection import EquipmentConnectionType

MAX_TEMPLATE_ITEMS = 20
MAX_ITEM_QUANTITY = 50
MAX_TEMPLATE_CONNECTIONS = 40


class BenchSetupTemplate(TimeStampedModel, UserStampedModel):
    """A named set-up (for example "RF conducted test") and the equipment it needs."""

    name = models.CharField(max_length=255, unique=True)
    description = models.TextField(blank=True, default="")
    bench_type = models.ForeignKey(
        "labs.BenchType",
        related_name="setup_templates",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text="The kind of bench this set-up is for; optional.",
    )
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        app_label = "labs"
        ordering = ("name", "pk")
        constraints = [
            models.CheckConstraint(condition=~Q(name=""), name="bench_setup_tpl_name_not_empty"),
        ]

    def __str__(self) -> str:
        return self.name


class BenchSetupTemplateItem(TimeStampedModel):
    """One requirement line: ``quantity`` units matching every criterion that is set (at least one is).

    Criteria narrow each other: a line with a kind and a manufacturer needs units of that kind made by that
    manufacturer. ``is_optional`` lines are nice to have and never make a check fail.
    """

    template = models.ForeignKey(BenchSetupTemplate, related_name="items", on_delete=models.CASCADE)
    position = models.PositiveSmallIntegerField(default=0)
    label = models.CharField(max_length=255, blank=True, default="", help_text="Shown instead of the criteria.")
    quantity = models.PositiveSmallIntegerField(default=1)
    is_optional = models.BooleanField(default=False)
    category = models.ForeignKey(
        "labs.EquipmentCategory", related_name="+", on_delete=models.PROTECT, null=True, blank=True
    )
    kind = models.ForeignKey("labs.EquipmentKind", related_name="+", on_delete=models.PROTECT, null=True, blank=True)
    equipment_type = models.ForeignKey(
        "labs.EquipmentType", related_name="+", on_delete=models.PROTECT, null=True, blank=True
    )
    manufacturer = models.ForeignKey(
        "labs.EquipmentManufacturer", related_name="+", on_delete=models.PROTECT, null=True, blank=True
    )
    product_model = models.ForeignKey(
        "labs.EquipmentProductModel", related_name="+", on_delete=models.PROTECT, null=True, blank=True
    )

    class Meta:
        app_label = "labs"
        ordering = ("template_id", "position", "pk")
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gte=1, quantity__lte=MAX_ITEM_QUANTITY),
                name="bench_setup_item_quantity_range",
            ),
            models.CheckConstraint(
                condition=Q(category__isnull=False)
                | Q(kind__isnull=False)
                | Q(equipment_type__isnull=False)
                | Q(manufacturer__isnull=False)
                | Q(product_model__isnull=False),
                name="bench_setup_item_has_criterion",
            ),
        ]

    def __str__(self) -> str:
        return self.label or f"{self.quantity} × item {self.pk}"


class BenchSetupTemplateConnection(TimeStampedModel):
    """A connection the set-up needs: each unit of ``target_item`` is connected from a unit of ``source_item``.

    Both lines belong to the same template; ``replace_setup_template`` writes lines and connections together under
    the template's row lock. The template itself is read through the lines. ``is_optional`` connections never make
    a check fail.
    """

    source_item = models.ForeignKey(BenchSetupTemplateItem, related_name="connections_out", on_delete=models.CASCADE)
    target_item = models.ForeignKey(BenchSetupTemplateItem, related_name="connections_in", on_delete=models.CASCADE)
    connection_type = models.CharField(max_length=16, choices=EquipmentConnectionType.choices)
    is_optional = models.BooleanField(default=False)

    class Meta:
        app_label = "labs"
        ordering = ("source_item__position", "target_item__position", "connection_type", "pk")
        constraints = [
            models.CheckConstraint(
                condition=~Q(source_item=F("target_item")), name="bench_setup_connection_two_lines"
            ),
            models.CheckConstraint(
                condition=Q(connection_type__in=EquipmentConnectionType.values),
                name="bench_setup_connection_type_valid",
            ),
            models.UniqueConstraint(
                fields=("source_item", "target_item", "connection_type"), name="bench_setup_connection_unique"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.source_item_id} to {self.target_item_id} ({self.connection_type})"
