"""Serializers and query contracts for the laboratory dashboard API."""

from __future__ import annotations

from datetime import UTC, timedelta
from typing import Any

from django.urls import reverse
from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.common.api.pagination import PageNumberQuerySerializer
from core.common.api.search import SearchQueryMixin
from core.common.api.summary_serializers import choice_field, embedded_resource, user_reference
from core.common.api.wire_names import relation_object
from core.infrastructure.storage.urls import get_media_url
from core.labs.features.base.serializers import (
    ChoiceReferenceSerializer,
    CoordinatesSerializer,
    NamedReferenceSerializer,
    to_choice_reference,
)
from core.labs.features.equipment.public import effective_activity_status
from core.labs.features.locations.public import floor_name
from core.labs.models import ComputingActivityStatus, ResourceCondition, ResourceLifecycleStatus
from core.labs.models.telemetry import TelemetryLevel
from core.users.public import LabsPermission, has_permission


class DashboardRoomSerializer(serializers.Serializer):
    """A room to open on the 3D dashboard, with the building and floor that lead to it."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    building = serializers.SerializerMethodField(help_text="Null when the room has no building.")
    floor_name = serializers.SerializerMethodField(help_text="Display name of the floor; null when not recorded.")

    class Meta:
        ref_name = "DashboardRoom"

    @extend_schema_field(NamedReferenceSerializer(allow_null=True))
    def get_building(self, row: dict[str, Any]) -> dict[str, Any] | None:
        return {"id": row["building_id"], "name": row["building__name"]} if row["building_id"] else None

    def get_floor_name(self, row: dict[str, Any]) -> str | None:
        return floor_name(row["floor"]) if row["floor"].strip() else None


class _FootprintSerializer(serializers.Serializer):
    """Condition and capacity, the same keys for a building and a room."""

    id = serializers.IntegerField(read_only=True)  # here, not in the subclasses: REL-1 wants it first
    level = choice_field(TelemetryLevel.choices, source="footprint.level")
    station_count = serializers.IntegerField(source="footprint.station_count", read_only=True)
    rack_count = serializers.IntegerField(source="footprint.rack_count", read_only=True)
    rack_units_total = serializers.IntegerField(source="footprint.rack_units_total", read_only=True)
    rack_units_used = serializers.IntegerField(source="footprint.rack_units_used", read_only=True)
    power_w = serializers.FloatField(
        source="footprint.power_w", read_only=True, allow_null=True, help_text="Null when no power meter reports."
    )
    power_capacity_w = serializers.FloatField(
        source="footprint.power_capacity_w", read_only=True, allow_null=True, help_text="Null when not recorded."
    )
    power_usage_percent = serializers.FloatField(
        source="footprint.power_usage_percent",
        read_only=True,
        allow_null=True,
        help_text="Power used of capacity, over the rooms that have both; can exceed 100. Null when none has.",
    )
    observed_at = serializers.DateTimeField(
        source="footprint.observed_at",
        default_timezone=UTC,
        format="%Y-%m-%dT%H:%M:%SZ",
        read_only=True,
        allow_null=True,
        help_text="Newest temperature, humidity or power reading of the last 15 minutes.",
    )


class DashboardBuildingSerializer(_FootprintSerializer):
    """A building on the site map with the condition and capacity of its rooms together.

    `level` is the worst telemetry level of everything located inside; `unknown` when nothing reported for 15 minutes.
    Racks count while they are in service.
    """

    name = serializers.CharField(read_only=True)
    address = serializers.CharField(read_only=True)
    timezone = serializers.SerializerMethodField(help_text="IANA name; null when not recorded.")
    coordinates = CoordinatesSerializer(read_only=True, allow_null=True)
    city = NamedReferenceSerializer(read_only=True, allow_null=True)
    country = NamedReferenceSerializer(read_only=True, allow_null=True)
    room_count = serializers.IntegerField(read_only=True)
    critical_room_count = serializers.IntegerField(read_only=True)
    warning_room_count = serializers.IntegerField(read_only=True)
    unknown_room_count = serializers.IntegerField(read_only=True, help_text="Rooms in which nothing reports.")

    class Meta:
        ref_name = "DashboardBuilding"

    def get_timezone(self, building: Any) -> str | None:
        return building.timezone or None


@embedded_resource
class DashboardBuildingRoomSerializer(_FootprintSerializer):
    sku = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)
    length_m = serializers.FloatField(read_only=True, allow_null=True)
    width_m = serializers.FloatField(read_only=True, allow_null=True)
    temperature_c = serializers.FloatField(read_only=True, allow_null=True)
    humidity_percent = serializers.FloatField(read_only=True, allow_null=True)

    class Meta:
        ref_name = "DashboardBuildingRoom"


class DashboardBuildingFloorSerializer(serializers.Serializer):
    """The rooms on one storey, read from the rooms' floor text."""

    number = serializers.IntegerField(
        read_only=True,
        allow_null=True,
        help_text="0 = ground floor, negative = basement. Null when the rooms' floor text names no storey.",
    )
    name = serializers.CharField(read_only=True)
    level = choice_field(TelemetryLevel.choices)
    rooms = DashboardBuildingRoomSerializer(many=True, read_only=True)

    class Meta:
        ref_name = "DashboardBuildingFloor"


class DashboardBuildingDetailSerializer(DashboardBuildingSerializer):
    floors = DashboardBuildingFloorSerializer(
        many=True, read_only=True, help_text="Top storey first; floors without a number last."
    )

    class Meta:
        ref_name = "DashboardBuildingDetail"


class DashboardQueryFilterSerializer(SearchQueryMixin, PageNumberQuerySerializer):
    """Query parameter validation for dashboard bench listing.

    ``q`` searches bench name, SKU, location, host and remote user.
    """

    search_target = "search"
    bench_group = serializers.IntegerField(
        required=False,
        min_value=1,
        help_text="Filter benches by bench group identifier.",
    )
    lifecycle_status = serializers.ChoiceField(
        choices=ResourceLifecycleStatus.choices,
        required=False,
        help_text="Filter by bench lifecycle status.",
    )
    condition = serializers.ChoiceField(choices=ResourceCondition.choices, required=False)
    activity_status = serializers.ChoiceField(
        choices=ComputingActivityStatus.choices,
        required=False,
        help_text=(
            "Filter by computing activity status (free, active, inactive, offline, maintaining). "
            "maintaining follows a current in_maintenance Downtime of the computer or its bench."
        ),
    )
    is_booked = serializers.BooleanField(
        required=False,
        default=None,
        allow_null=True,
        help_text="Filter by whether the bench has an ongoing active booking.",
    )
    is_favorite = serializers.BooleanField(
        required=False,
        default=None,
        allow_null=True,
        help_text="Filter by whether the authenticated user has bookmarked this bench.",
    )
    location = serializers.IntegerField(
        required=False,
        min_value=1,
        help_text="Filter by physical station or room identifier.",
    )
    has_computing = serializers.BooleanField(
        required=False,
        default=None,
        allow_null=True,
        help_text="Filter by whether the bench has active computing equipment assigned.",
    )
    is_mapped = serializers.BooleanField(
        required=False,
        default=None,
        allow_null=True,
        help_text="Filter by whether the bench has a physical location or station mapping.",
    )


class DashboardBenchGroupSerializer(serializers.Serializer):
    """Logical bench group relation (REL-3)."""

    id = serializers.IntegerField()
    name = serializers.CharField()


class DashboardBenchTypeSerializer(serializers.Serializer):
    """Bench specialization type descriptor."""

    id = serializers.IntegerField()
    name = serializers.CharField()


class DashboardLocationSerializer(serializers.Serializer):
    """Physical location placement details."""

    station = NamedReferenceSerializer(allow_null=True)
    room = NamedReferenceSerializer(allow_null=True)
    building = NamedReferenceSerializer(allow_null=True)
    slot_label = serializers.CharField(allow_null=True, allow_blank=True)


class DashboardUserSerializer(serializers.Serializer):
    """User relation for booking ownership (REL-3)."""

    id = serializers.IntegerField()
    username = serializers.CharField(allow_blank=True)
    display_name = serializers.CharField()


@embedded_resource
class DashboardBookingSerializer(serializers.Serializer):
    """Booking information descriptor."""

    id = serializers.IntegerField()
    booking_code = serializers.CharField()  # "" unless the caller may see it: see _visible_booking_code
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()
    status = serializers.CharField()
    user = DashboardUserSerializer(allow_null=True)


@embedded_resource
class DashboardComputingSerializer(serializers.Serializer):
    """Attached computing equipment and real-time remote session state."""

    id = serializers.IntegerField()
    sku = serializers.CharField(allow_blank=True, default="")
    name = serializers.CharField(allow_blank=True, default="")
    ip_address = serializers.CharField(allow_null=True)
    os_name = serializers.CharField(allow_blank=True)
    rdp_file_url = serializers.CharField(
        allow_null=True,
        help_text="Authenticated download of the .rdp file (path on this API); null when it has neither host name nor SKU.",
    )
    activity_status = serializers.CharField(
        help_text="Reported activity; maintaining while the computer or its bench has a current in_maintenance Downtime."
    )
    remote_user = serializers.CharField(allow_blank=True)
    remote_user_display_name = serializers.CharField(allow_blank=True)
    remote_computer = serializers.CharField(allow_blank=True, help_text="Client computer of the remote session.")
    remote_ip = serializers.CharField(allow_null=True)
    status_started_at = serializers.DateTimeField(
        allow_null=True,
        help_text="When the current offline or inactive status began; null for any other status.",
    )


@embedded_resource
class DashboardBookingDetailSerializer(serializers.Serializer):
    """Dashboard detail schedule fields without booking-user identity."""

    id = serializers.IntegerField()
    booking_code = serializers.CharField()  # "" unless the caller may see it: see _visible_booking_code
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()
    status = serializers.CharField()


@embedded_resource
class DashboardComputingDetailSerializer(serializers.Serializer):
    """Dashboard detail computing summary without remote-access data."""

    id = serializers.IntegerField()
    sku = serializers.CharField(allow_blank=True, default="")
    name = serializers.CharField(allow_blank=True, default="")
    activity_status = serializers.CharField(
        help_text="Reported activity; maintaining while the computer or its bench has a current in_maintenance Downtime."
    )
    last_agent_report_at = serializers.DateTimeField(allow_null=True)
    is_stale = serializers.BooleanField(allow_null=True)
    status_started_at = serializers.DateTimeField(
        allow_null=True,
        help_text="When the current offline or inactive status began; null for any other status.",
    )


@embedded_resource
class DashboardEquipmentReferenceSerializer(serializers.Serializer):
    """Compact standard reference shape for attached equipment and licenses."""

    id = serializers.IntegerField()
    sku = serializers.CharField(allow_blank=True, default="")
    name = serializers.CharField(allow_blank=True, default="")


class DashboardEquipmentCategoryReferenceSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField(allow_blank=True)


class DashboardEquipmentActivitySerializer(serializers.Serializer):
    status = serializers.CharField(
        help_text=(
            "Reported activity; maintaining while the computer or its bench has a current in_maintenance Downtime."
        ),
    )
    last_agent_report_at = serializers.DateTimeField(allow_null=True)
    is_stale = serializers.BooleanField(allow_null=True)


def _visible_booking_code(booking: Any, request: Any) -> str:
    """The booking code is the agent login credential: only its creator and coordinators see it.

    Same rule as ``BenchBookingSerializer``; everyone else gets ``""`` (the field stays in the schema).
    Without a request in the context (internal projection) the code is returned unchanged.
    """
    if request is None:
        return booking.booking_code
    actor = getattr(request, "user", None)
    if getattr(actor, "is_authenticated", False) and (
        booking.creator_id == actor.pk or has_permission(actor, LabsPermission.BENCH_BOOKING_MANAGE_ANY)
    ):
        return booking.booking_code
    return ""


def _status_started_at(activity: Any, effective_status: str | None = None) -> Any:
    """Start of the current offline or inactive spell, so the UI can show how long it has lasted.

    ``effective_status`` is the status shown; while maintenance overrides it, no spell is reported.
    """
    if activity is None:
        return None
    if effective_status == ComputingActivityStatus.MAINTAINING:
        return None
    if activity.status == ComputingActivityStatus.OFFLINE:
        return activity.offline_at
    if activity.status == ComputingActivityStatus.INACTIVE:
        return activity.inactive_at
    return None


def _equipment_activity_summary(equipment: Any, *conditions: str | None) -> dict[str, Any] | None:
    """Live computing state; ``conditions`` are the Downtime conditions of the computer and its bench."""
    if getattr(equipment, "computing_profile", None) is None:
        return None
    activity = getattr(equipment, "activity", None)
    heartbeat = activity.last_agent_report_at if activity else None
    stale = None if heartbeat is None else heartbeat < timezone.now() - timedelta(minutes=10)
    return {
        "status": effective_activity_status(activity.status if activity else None, *conditions),
        "last_agent_report_at": heartbeat,
        "is_stale": stale,
    }


@embedded_resource
class DashboardEquipmentItemSerializer(serializers.Serializer):
    """Assigned equipment resource descriptor."""

    id = serializers.IntegerField()
    sku = serializers.CharField()
    name = serializers.CharField()
    category = serializers.SerializerMethodField()
    role = serializers.CharField()
    position = serializers.IntegerField()
    assigned_at = serializers.DateTimeField()
    computing_activity = serializers.SerializerMethodField()
    licenses = DashboardEquipmentReferenceSerializer(many=True)

    @extend_schema_field(DashboardEquipmentCategoryReferenceSerializer(allow_null=True))
    def get_category(self, obj: Any) -> dict[str, Any] | None:
        if isinstance(obj, dict):
            return obj.get("category")
        category = getattr(getattr(obj, "kind", None), "category", None)
        return {"id": category.pk, "name": category.name} if category else None

    @extend_schema_field(DashboardEquipmentActivitySerializer(allow_null=True))
    def get_computing_activity(self, obj: Any) -> dict[str, Any] | None:
        if isinstance(obj, dict):
            return obj.get("computing_activity")
        return _equipment_activity_summary(obj)


@embedded_resource
class DashboardEquipmentCategoryGroupSerializer(serializers.Serializer):
    id = serializers.IntegerField(allow_null=True)
    name = serializers.CharField()
    equipment = DashboardEquipmentItemSerializer(many=True)


class DashboardBenchSerializer(serializers.Serializer):
    """Comprehensive representation of a bench item on the operational dashboard."""

    include_remote_details = True

    id = serializers.IntegerField()
    sku = serializers.CharField()
    name = serializers.CharField()
    lifecycle_status = ChoiceReferenceSerializer(read_only=True)
    condition = ChoiceReferenceSerializer(read_only=True)
    bench_group = DashboardBenchGroupSerializer(allow_null=True)
    bench_type = DashboardBenchTypeSerializer(allow_null=True)
    location = DashboardLocationSerializer(allow_null=True)
    is_favorite = serializers.BooleanField(default=False)
    current_booking = DashboardBookingSerializer(allow_null=True)
    computing = DashboardComputingSerializer(
        allow_null=True, help_text="The first computer of `computers`; null when the bench has none."
    )
    computers = DashboardComputingSerializer(
        many=True, help_text="Every computer on the bench, in the order of its position there."
    )
    samples = DashboardEquipmentReferenceSerializer(many=True)
    licenses = DashboardEquipmentReferenceSerializer(many=True)
    assigned_equipment_count = serializers.IntegerField()
    image_url = serializers.CharField(allow_null=True)
    updated_at = serializers.DateTimeField()

    def _computer_data(self, bench: Any, assignment: Any) -> dict[str, Any]:
        """One computer of the bench; its remote-access data only where ``include_remote_details`` allows it."""
        equipment = assignment.equipment
        computing = equipment.computing_profile
        activity = getattr(equipment, "activity", None)
        shown_status = effective_activity_status(
            activity.status if activity else None,
            getattr(bench, "condition", None),
            getattr(assignment, "equipment_condition", None),
        )
        data = {
            "id": equipment.id,
            "sku": equipment.sku or "",
            "name": equipment.name or "",
            "activity_status": shown_status,
            "status_started_at": _status_started_at(activity, shown_status),
        }
        if self.include_remote_details:
            # Never the stored file's own URL: nginx does not serve it, and an object store would need no sign-in.
            rdp_url = None
            if computing.rdp_host:
                rdp_url = reverse("api:dashboard-computer-rdp-file", kwargs={"equipment_id": equipment.id})
            data.update(
                {
                    "ip_address": computing.ip_address,
                    "os_name": computing.os_name or "",
                    "rdp_file_url": rdp_url,
                    "remote_user": activity.remote_user if activity else "",
                    "remote_user_display_name": activity.remote_user_display_name if activity else "",
                    "remote_computer": activity.remote_computer if activity else "",
                    "remote_ip": str(activity.remote_ip) if (activity and activity.remote_ip) else None,
                }
            )
        else:
            heartbeat = activity.last_agent_report_at if activity else None
            data["last_agent_report_at"] = heartbeat
            data["is_stale"] = None if heartbeat is None else heartbeat < timezone.now() - timedelta(minutes=10)
        return data

    def to_representation(self, instance: Any) -> dict[str, Any]:
        if isinstance(instance, dict):
            return super().to_representation(instance)

        bench_group_data = None
        if instance.bench_group_id:
            group = instance.bench_group
            bench_group_data = {"id": group.id, "name": group.name}  # REL-3

        bench_type_data = None
        if instance.type_id:
            btype = instance.type
            bench_type_data = {
                "id": btype.id,
                "name": btype.name,
            }

        station = getattr(instance, "setup_location", None)
        room = getattr(station, "room", None) if station else None
        building = getattr(room, "building", None) if room else None
        slot = getattr(instance, "station_slot", None)

        location_data = None
        if station or slot:
            location_data = {
                "station": relation_object(station),  # REL-3, REL-4
                "room": relation_object(room),
                "building": relation_object(building),
                "slot_label": (slot.label or slot.slot_code) if slot else None,
            }

        active_bookings = getattr(instance, "_active_bookings", None)
        current_booking_data = None
        if active_bookings:
            booking = active_bookings[0]
            current_booking_data = {
                "id": booking.id,
                "booking_code": _visible_booking_code(booking, self.context.get("request")),
                "starts_at": booking.starts_at,
                "ends_at": booking.ends_at,
                "status": booking.status,
            }
            if self.include_remote_details:
                creator = getattr(booking, "creator", None)
                current_booking_data["user"] = (
                    user_reference(creator) if creator else None  # REL-3
                )

        active_assignments = getattr(instance, "_active_equipment_assignments", None)
        computers_data: list[dict[str, Any]] = []
        samples_data: list[dict[str, Any]] = []
        licenses_map: dict[int, dict[str, Any]] = {}

        if active_assignments:
            for assignment in active_assignments:
                equipment = assignment.equipment
                if equipment is None:
                    continue

                # Computing
                if getattr(equipment, "computing_profile", None) is not None:
                    computers_data.append(self._computer_data(instance, assignment))

                # Samples
                kind = getattr(equipment, "kind", None)
                category = getattr(kind, "category", None) if kind else None
                is_sample = bool(
                    category and (category.effective_key == "sample" or category.name.lower() in ("sample", "samples"))
                )

                if is_sample:
                    samples_data.append(
                        {
                            "id": equipment.id,
                            "sku": equipment.sku or "",
                            "name": equipment.name or "",
                        }
                    )

                # Licenses
                active_lic_assignments = getattr(equipment, "_active_license_assignments", None)
                if active_lic_assignments is None:
                    try:
                        active_lic_assignments = equipment.license_assignments.filter(
                            unassigned_at__isnull=True,
                            license__deleted_at__isnull=True,
                        ).select_related("license")
                    except Exception:
                        active_lic_assignments = []

                for lic_assign in active_lic_assignments:
                    lic = getattr(lic_assign, "license", None)
                    if lic and lic.id not in licenses_map:
                        licenses_map[lic.id] = {
                            "id": lic.id,
                            "sku": lic.sku or "",
                            "name": lic.name or "",
                        }

        equipment_count = getattr(instance, "equipment_count", None)
        if equipment_count is None:
            equipment_count = len(active_assignments) if active_assignments is not None else 0

        image_url = get_media_url(instance.image, request=self.context.get("request"))

        return {
            "id": instance.id,
            "sku": instance.sku,
            "name": instance.name,
            "lifecycle_status": to_choice_reference(instance.lifecycle_status, ResourceLifecycleStatus.choices),
            "condition": to_choice_reference(
                getattr(instance, "condition", ResourceCondition.OPERATIONAL), ResourceCondition.choices
            ),
            "bench_group": bench_group_data,
            "bench_type": bench_type_data,
            "location": location_data,
            "is_favorite": bool(getattr(instance, "is_favorite", False)),
            "current_booking": current_booking_data,
            "computing": computers_data[0] if computers_data else None,
            "computers": computers_data,
            "samples": samples_data,
            "licenses": list(licenses_map.values()),
            "assigned_equipment_count": equipment_count,
            "image_url": image_url,
            "updated_at": instance.modified,
        }


class DashboardOperationalSummarySerializer(serializers.Serializer):
    """Aggregate metrics and status distributions for dashboard summary."""

    total_benches = serializers.IntegerField(help_text="Total number of active, non-deleted laboratory benches.")
    active_bookings_count = serializers.IntegerField(help_text="Total number of currently active bench bookings.")
    favorited_benches_count = serializers.IntegerField(help_text="Number of benches favorited by the current user.")
    lifecycle_distribution = serializers.DictField(
        child=serializers.IntegerField(),
        help_text="Breakdown of bench counts by lifecycle status.",
    )
    condition_distribution = serializers.DictField(
        child=serializers.IntegerField(),
        help_text="Breakdown of bench counts by condition.",
    )
    activity_distribution = serializers.DictField(
        child=serializers.IntegerField(),
        help_text="Breakdown of computing equipment counts by operational activity status.",
    )
    bench_activity_distribution = serializers.DictField(
        child=serializers.IntegerField(),
        help_text=(
            "For each activity status, the number of benches with at least one computer in it: what the "
            "activity_status filter lists. A bench whose computers differ counts under each of their statuses, "
            "so the values can add up to more than total_benches."
        ),
    )
    utilization_rate = serializers.FloatField(
        help_text="Percentage of benches currently reserved or in-progress.",
    )


class DashboardBenchDetailSerializer(DashboardBenchSerializer):
    """Detailed operational bench representation including equipment and upcoming schedule."""

    include_remote_details = False

    current_booking = DashboardBookingDetailSerializer(allow_null=True)
    computing = DashboardComputingDetailSerializer(
        allow_null=True, help_text="The first computer of `computers`; null when the bench has none."
    )
    computers = DashboardComputingDetailSerializer(
        many=True, help_text="Every computer on the bench, in the order of its position there."
    )
    description = serializers.CharField(allow_blank=True, default="")
    documentation_url = serializers.CharField(allow_blank=True, default="")
    criticality = serializers.CharField(allow_blank=True, default="")
    equipment_by_category = DashboardEquipmentCategoryGroupSerializer(many=True)
    upcoming_bookings = DashboardBookingDetailSerializer(many=True)

    def to_representation(self, instance: Any) -> dict[str, Any]:
        data = super().to_representation(instance)

        data["description"] = getattr(instance, "description", "") or ""
        data["documentation_url"] = getattr(instance, "documentation_url", "") or ""
        data["criticality"] = getattr(instance, "criticality", "") or ""

        equipment_groups: dict[int | None, dict[str, Any]] = {}
        for assignment in getattr(instance, "_active_equipment_assignments", []):
            equipment = assignment.equipment
            if equipment is None:
                continue
            category = getattr(getattr(equipment, "kind", None), "category", None)
            category_id = category.pk if category else None
            group = equipment_groups.setdefault(
                category_id,
                {"id": category_id, "name": category.name if category else "Uncategorized", "equipment": []},
            )
            active_licenses = getattr(equipment, "_active_license_assignments", [])
            group["equipment"].append(
                {
                    "id": equipment.id,
                    "sku": equipment.sku,
                    "name": equipment.name,
                    "category": {"id": category_id, "name": category.name} if category else None,
                    "role": assignment.role,
                    "position": assignment.position,
                    "assigned_at": assignment.assigned_at,
                    "computing_activity": _equipment_activity_summary(
                        equipment,
                        getattr(instance, "condition", None),
                        getattr(assignment, "equipment_condition", None),
                    ),
                    "licenses": [
                        {
                            "id": item.license.id,
                            "sku": item.license.sku or "",
                            "name": item.license.name or "",
                        }
                        for item in active_licenses
                        if item.license is not None
                    ],
                }
            )
        data["equipment_by_category"] = sorted(
            equipment_groups.values(), key=lambda group: (group["name"].casefold(), group["id"] or 0)
        )

        upcoming_list = []
        for booking in getattr(instance, "_upcoming_bookings", []):
            booking_data = {
                "id": booking.id,
                "booking_code": _visible_booking_code(booking, self.context.get("request")),
                "starts_at": booking.starts_at,
                "ends_at": booking.ends_at,
                "status": booking.status,
            }
            if self.include_remote_details:
                creator = getattr(booking, "creator", None)
                booking_data["user"] = (
                    user_reference(creator) if creator else None  # REL-3
                )
            upcoming_list.append(booking_data)
        data["upcoming_bookings"] = upcoming_list

        return data


__all__ = (
    "DashboardBenchDetailSerializer",
    "DashboardBenchGroupSerializer",
    "DashboardBenchSerializer",
    "DashboardBenchTypeSerializer",
    "DashboardBookingSerializer",
    "DashboardComputingSerializer",
    "DashboardEquipmentItemSerializer",
    "DashboardEquipmentCategoryGroupSerializer",
    "DashboardEquipmentReferenceSerializer",
    "DashboardLocationSerializer",
    "DashboardOperationalSummarySerializer",
    "DashboardQueryFilterSerializer",
    "DashboardUserSerializer",
)
