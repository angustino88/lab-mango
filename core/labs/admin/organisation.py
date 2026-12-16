"""Organisation reference data: departments, groups, projects, requisition priorities, currencies."""

from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from core.common.admin import LabMangoModelAdmin
from core.labs.admin._base import ActiveNamedLookupAdmin
from core.labs.features.currencies.public import make_default_currency
from core.labs.models import (
    Currency,
    Department,
    ExchangeRateSource,
    Group,
    LabProject,
    RequisitionPriority,
    TechnicalUser,
)
from core.reference_data.admin import ProtectedReferenceAdmin

admin.site.register(Department, ActiveNamedLookupAdmin)


@admin.register(Group)
class GroupAdmin(LabMangoModelAdmin):
    list_display = ("name", "department", "active", "modified")
    list_select_related = ("department",)
    list_filter = ("department", "active")
    search_fields = ("name", "description", "department__name")
    autocomplete_fields = ("department",)
    ordering = ("department__name", "name")


@admin.register(LabProject)
class LabProjectAdmin(LabMangoModelAdmin):
    list_display = ("code", "project_name", "owner", "starts_on", "ends_on", "active")
    list_select_related = ("owner",)
    list_filter = ("active",)
    search_fields = ("code", "project_name", "owner__username", "owner__email")
    autocomplete_fields = ("owner",)


@admin.register(RequisitionPriority)
class RequisitionPriorityAdmin(ProtectedReferenceAdmin):
    list_display = ("code", "name", "rank", "is_active")
    list_editable = ("name", "rank", "is_active")
    list_filter = ("is_active",)
    search_fields = ("code", "name")


@admin.register(Currency)
class CurrencyAdmin(ProtectedReferenceAdmin):
    """Currencies new requisitions and expenses may use, and the exchange rates used to display amounts.

    Switching a currency off keeps existing records unchanged. Rates are units per 1 unit of the default currency;
    choosing another default re-quotes every rate against it.
    """

    list_display = (
        "code",
        "name",
        "symbol",
        "minor_units",
        "exchange_rate",
        "rate_source",
        "rate_updated_at",
        "is_active",
        "is_default",
    )
    list_filter = ("is_active", "is_default")
    search_fields = ("code", "name")
    readonly_fields = ("rate_updated_at",)

    def get_readonly_fields(self, request, obj=None):
        fields = ["rate_updated_at"]
        if obj is not None:
            fields.append("code")  # records store the code itself, so an existing code is never renamed
            if obj.is_default:
                fields += ["exchange_rate", "is_default"]  # the default's rate is 1; pick another default instead
        return tuple(fields)

    def save_model(self, request, obj, form, change):
        with transaction.atomic():
            make_default = obj.is_default and "is_default" in form.changed_data
            if make_default:
                obj.is_default = False  # set through make_default_currency, which re-quotes the rates
            if "exchange_rate" in form.changed_data:
                obj.rate_updated_at = timezone.now()
                if "rate_source" not in form.changed_data:
                    obj.rate_source = ExchangeRateSource.MANUAL  # a typed rate is kept until set back to feed
            super().save_model(request, obj, form, change)
            if make_default:
                try:
                    make_default_currency(obj.code)
                except ValidationError as exc:
                    transaction.set_rollback(True)
                    self.message_user(request, "; ".join(exc.messages), level=messages.ERROR)


@admin.register(TechnicalUser)
class TechnicalUserAdmin(LabMangoModelAdmin):
    list_display = ("username", "modified")
    search_fields = ("username",)
    ordering = ("username",)
