"""Bench setup templates: the equipment a kind of bench set-up needs (owned by the benches feature).

A template is reference data that lab operators maintain. It lists requirement lines, each "N units that
match these criteria". Checking a template against the inventory, or against one bench, is a read
(``equipment`` feature ``check_setup_requirements``); a template never reserves or assigns anything.

Deletion: a template may be deleted outright; its lines go with it (they mean nothing alone). A line
protects the equipment reference data it names, like every other reference to it.
"""

from django.db import models
from django.db.models import Q
from model_utils.models import TimeStampedModel

from core.common.models import UserStampedModel

MAX_TEMPLATE_ITEMS = 20
MAX_ITEM_QUANTITY = 50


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
