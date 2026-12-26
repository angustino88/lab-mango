"""What is connected to what: one cable, lead or radio link between two units of equipment (owned by the equipment feature).

A connection stores no bench. A bench shows every connection with at least one end on it, so one power supply or
PC can serve several benches without a second record of where it stands. ``source`` is the supply (power),
the host (data) or the unit that sends (video, signals): PC to debugger, power supply to ECU, camera to ECU.

A connection ends when a user disconnects it or when one of its units leaves its place; ended rows stay as history.
It says nothing about lifecycle, condition, booking or activity.
See core/labs/features/equipment/docs/connections.md.
"""

from django.db import models
from django.db.models import F, Q
from django.utils.translation import gettext_lazy as _
from model_utils.models import TimeStampedModel

from core.common.models import UserStampedModel

CONNECTION_PORT_MAX_LENGTH = 64
CONNECTION_CABLE_LABEL_MAX_LENGTH = 64
CONNECTION_NOTE_MAX_LENGTH = 255


class EquipmentConnectionType(models.TextChoices):
    POWER = "power", _("DC power")
    AC_POWER = "ac_power", _("AC power")
    WIRE = "wire", _("Wire (single)")
    GROUND = "ground", _("Ground (earth)")
    USB = "usb", _("USB")
    DEBUG = "debug", _("Debug (JTAG/SWD)")
    SERIAL = "serial", _("Serial")
    CAN = "can", _("CAN")
    LIN = "lin", _("LIN")
    FLEXRAY = "flexray", _("FlexRay")
    ETHERNET_T1 = "ethernet_t1", _("T1 Ethernet (automotive)")
    ETHERNET = "ethernet", _("Ethernet")
    FIBER = "fiber", _("Fiber (optical)")
    WIFI = "wifi", _("Wi-Fi")
    BLUETOOTH = "bluetooth", _("Bluetooth")
    VIDEO = "video", _("Video (HDMI, DisplayPort)")
    CAMERA_LINK = "camera_link", _("Camera link (GMSL, FPD-Link)")
    MEASUREMENT = "measurement", _("Measurement")
    DIGITAL_IO = "digital_io", _("Digital I/O")
    TRIGGER = "trigger", _("Trigger (sync)")
    RF = "rf", _("RF (coax, antenna)")
    OTHER = "other", _("Other")


class EquipmentConnectionEndReason(models.TextChoices):
    REMOVED = "removed", _("Disconnected")
    UNIT_MOVED = "unit_moved", _("A unit moved")
    UNIT_GONE = "unit_gone", _("A unit left the inventory")


class EquipmentConnection(TimeStampedModel, UserStampedModel):
    source = models.ForeignKey(
        "labs.Equipment",
        related_name="connections_out",
        on_delete=models.PROTECT,
        help_text="The supply (power), the host (data) or the unit that sends (video, signals).",
    )
    target = models.ForeignKey(
        "labs.Equipment",
        related_name="connections_in",
        on_delete=models.PROTECT,
        help_text="The consumer (power), the device (data) or the unit that receives (video, signals).",
    )
    connection_type = models.CharField(max_length=16, choices=EquipmentConnectionType.choices)
    source_port = models.CharField(max_length=CONNECTION_PORT_MAX_LENGTH, blank=True, default="")
    target_port = models.CharField(max_length=CONNECTION_PORT_MAX_LENGTH, blank=True, default="")
    cable_label = models.CharField(max_length=CONNECTION_CABLE_LABEL_MAX_LENGTH, blank=True, default="")
    note = models.CharField(max_length=CONNECTION_NOTE_MAX_LENGTH, blank=True, default="")
    connected_at = models.DateTimeField()
    disconnected_at = models.DateTimeField(null=True, blank=True)
    end_reason = models.CharField(max_length=16, choices=EquipmentConnectionEndReason.choices, blank=True, default="")

    class Meta:
        app_label = "labs"
        ordering = ("-connected_at", "-pk")
        constraints = [
            models.CheckConstraint(condition=~Q(source=F("target")), name="equipment_connection_two_units"),
            models.CheckConstraint(
                condition=Q(connection_type__in=EquipmentConnectionType.values),
                name="equipment_connection_type_valid",
            ),
            models.CheckConstraint(
                condition=(
                    Q(disconnected_at__isnull=True, end_reason="")
                    | Q(disconnected_at__isnull=False, end_reason__in=EquipmentConnectionEndReason.values)
                ),
                name="equipment_connection_end_reason",
            ),
            models.CheckConstraint(
                condition=Q(disconnected_at__isnull=True) | Q(disconnected_at__gte=F("connected_at")),
                name="equipment_connection_end_after",
            ),
            # Two outputs of one supply to the same unit are two connections with different ports. The index also
            # serves the lookup of a unit's active connections by source.
            models.UniqueConstraint(
                fields=("source", "target", "connection_type", "source_port", "target_port"),
                condition=Q(disconnected_at__isnull=True),
                name="one_active_equipment_connection",
            ),
        ]
        indexes = [
            models.Index(
                fields=("target",),
                condition=Q(disconnected_at__isnull=True),
                name="equipment_connection_target",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.source_id} to {self.target_id} ({self.connection_type})"
