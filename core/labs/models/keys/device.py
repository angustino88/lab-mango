"""Locker hardware integration: the controller behind a locker, how its identifiers map to Lab Mango, and the
durable inbox of what it reported (feature owner: ``core.labs.features.keys``).

The vendor protocol is not part of the model: adapters translate it into ``KeyDeviceObservation`` rows. No
biometric data, card numbers or face templates are stored; a person is an opaque vendor reference.
"""

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _
from model_utils.models import TimeStampedModel

from .key import LabKey
from .loan import KeyLoan
from .locker import KeyLocker, KeySlot


class KeyDeviceVendor(models.TextChoices):
    SIMULATOR = "simulator", _("Simulator")
    CYKEO = "cykeo", _("Cykeo")


class KeyDeviceMode(models.TextChoices):
    DISABLED = "disabled", _("Disabled: reports are refused")
    OBSERVE = "observe", _("Observe: reports are stored and evaluated, custody is not changed")
    APPLY = "apply", _("Apply: matching reports open and close checkouts")


class KeyLockerDevice(TimeStampedModel):
    """The controller of one locker. ``external_id`` is the vendor's device identity (serial or device ID)."""

    locker = models.OneToOneField(KeyLocker, related_name="device", on_delete=models.PROTECT)
    vendor = models.CharField(max_length=20, choices=KeyDeviceVendor.choices)
    external_id = models.CharField(max_length=100)
    mode = models.CharField(max_length=10, choices=KeyDeviceMode.choices, default=KeyDeviceMode.OBSERVE)
    poll_cursor = models.CharField(
        max_length=200, blank=True, default="", help_text="Vendor cursor after the last stored event (polling)."
    )
    last_sequence = models.BigIntegerField(null=True, blank=True)
    last_event_at = models.DateTimeField(null=True, blank=True, help_text="Device time of the latest report.")
    last_received_at = models.DateTimeField(null=True, blank=True, help_text="Server time of the latest report.")

    class Meta:
        app_label = "labs"
        constraints = [
            models.UniqueConstraint(fields=("vendor", "external_id"), name="key_device_vendor_external_uniq"),
            models.CheckConstraint(condition=Q(vendor__in=KeyDeviceVendor.values), name="key_device_valid_vendor"),
            models.CheckConstraint(condition=Q(mode__in=KeyDeviceMode.values), name="key_device_valid_mode"),
        ]

    def __str__(self) -> str:
        return f"{self.vendor}:{self.external_id}"


class KeySlotBinding(models.Model):
    """Vendor slot or port (``P05``) of a device to the Lab Mango slot. Verify each on site."""

    device = models.ForeignKey(KeyLockerDevice, related_name="slot_bindings", on_delete=models.CASCADE)
    external_slot = models.CharField(max_length=50)
    slot = models.OneToOneField(KeySlot, related_name="device_binding", on_delete=models.CASCADE)

    class Meta:
        app_label = "labs"
        constraints = [
            models.UniqueConstraint(fields=("device", "external_slot"), name="key_slot_binding_uniq"),
        ]


class KeyTagBinding(models.Model):
    """The RFID tag (or vendor key ID) fixed to a physical key."""

    key = models.OneToOneField(LabKey, related_name="tag_binding", on_delete=models.CASCADE)
    vendor = models.CharField(max_length=20, choices=KeyDeviceVendor.choices)
    tag = models.CharField(max_length=100)

    class Meta:
        app_label = "labs"
        constraints = [models.UniqueConstraint(fields=("vendor", "tag"), name="key_tag_binding_uniq")]


class KeyPersonBinding(models.Model):
    """The vendor's opaque person reference (enrolled user ID) to a Lab Mango user."""

    vendor = models.CharField(max_length=20, choices=KeyDeviceVendor.choices)
    external_person = models.CharField(max_length=100)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="key_person_bindings", on_delete=models.CASCADE)

    class Meta:
        app_label = "labs"
        constraints = [
            models.UniqueConstraint(fields=("vendor", "external_person"), name="key_person_binding_uniq"),
        ]


class KeyObservationKind(models.TextChoices):
    KEY_REMOVED = "key_removed", _("Key removed")
    KEY_RETURNED = "key_returned", _("Key returned")
    DOOR_OPENED = "door_opened", _("Door opened")
    DOOR_CLOSED = "door_closed", _("Door closed")
    ACCESS_DENIED = "access_denied", _("Access denied")
    ONLINE = "online", _("Device online")
    OFFLINE = "offline", _("Device offline")
    OTHER = "other", _("Other")


class KeyObservationStatus(models.TextChoices):
    PENDING = "pending", _("Pending")
    APPLIED = "applied", _("Applied")
    OBSERVED = "observed", _("Observed only")
    IGNORED = "ignored", _("No custody change")
    NEEDS_REVIEW = "needs_review", _("Needs review")
    RESOLVED = "resolved", _("Resolved by an operator")


class KeyDeviceObservation(models.Model):
    """One report from a device, stored before it is acted on. ``(device, external_event_id)`` is unique, so a
    redelivered report is stored once. ``outcome`` is a stable code explaining the status."""

    device = models.ForeignKey(KeyLockerDevice, related_name="observations", on_delete=models.PROTECT)
    external_event_id = models.CharField(max_length=100)
    sequence = models.BigIntegerField(null=True, blank=True)
    kind = models.CharField(max_length=20, choices=KeyObservationKind.choices)
    external_slot = models.CharField(max_length=50, blank=True, default="")
    tag = models.CharField(max_length=100, blank=True, default="")
    external_person = models.CharField(max_length=100, blank=True, default="")
    occurred_at = models.DateTimeField(help_text="Device clock.")
    received_at = models.DateTimeField(help_text="Server clock when stored.")
    payload_hash = models.CharField(max_length=64)
    payload = models.JSONField(default=dict, blank=True, encoder=DjangoJSONEncoder)
    status = models.CharField(
        max_length=15, choices=KeyObservationStatus.choices, default=KeyObservationStatus.PENDING
    )
    outcome = models.CharField(max_length=40, blank=True, default="")
    loan = models.ForeignKey(KeyLoan, related_name="observations", on_delete=models.SET_NULL, null=True, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name="resolved_key_observations",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    resolution_note = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        app_label = "labs"
        ordering = ("occurred_at", "sequence", "id")
        constraints = [
            models.UniqueConstraint(fields=("device", "external_event_id"), name="key_observation_event_uniq"),
            models.CheckConstraint(condition=Q(kind__in=KeyObservationKind.values), name="key_observation_valid_kind"),
            models.CheckConstraint(
                condition=Q(status__in=KeyObservationStatus.values), name="key_observation_valid_status"
            ),
        ]
        indexes = [
            # The worker's queue and the review list.
            models.Index(fields=("device", "status", "occurred_at"), name="key_observation_queue_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.device_id}:{self.external_event_id}"
