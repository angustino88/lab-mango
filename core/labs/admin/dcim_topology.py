"""Django Admin registrations for 3D DCIM facility topology models."""

from django.contrib import admin

from core.common.admin import LabMangoModelAdmin
from core.labs.admin._base import room_label_related
from core.labs.models import DcimContainmentZone, DcimInfrastructureNode, DcimTopologyLink


@admin.register(DcimInfrastructureNode)
class DcimInfrastructureNodeAdmin(LabMangoModelAdmin):
    list_display = ("code", "name", "room", "kind", "power_feed", "rated_power_w", "rated_cooling_w", "is_redundant")
    list_filter = ("kind", "power_feed", "is_redundant", "room")
    list_select_related = ("room", *room_label_related("room"))
    search_fields = ("code", "name", "room__name", "room__sku")
    raw_id_fields = ("room",)


@admin.register(DcimTopologyLink)
class DcimTopologyLinkAdmin(LabMangoModelAdmin):
    list_display = ("id", "label", "room", "link_type", "power_feed", "pathway", "rated_capacity_w", "bandwidth_gbps")
    list_filter = ("link_type", "power_feed", "pathway", "room")
    list_select_related = ("room", *room_label_related("room"))
    search_fields = ("label", "source_port", "target_port", "room__name")
    raw_id_fields = ("room", "source_node", "source_station", "target_node", "target_station")


@admin.register(DcimContainmentZone)
class DcimContainmentZoneAdmin(LabMangoModelAdmin):
    list_display = (
        "code",
        "name",
        "room",
        "zone_type",
        "ashrae_class",
        "target_temp_min_c",
        "target_temp_max_c",
        "is_enclosed",
    )
    list_filter = ("zone_type", "ashrae_class", "is_enclosed", "room")
    list_select_related = ("room", *room_label_related("room"))
    search_fields = ("code", "name", "room__name")
    raw_id_fields = ("room",)
