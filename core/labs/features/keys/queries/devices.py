"""Locker device selectors (operators)."""

from django.db.models import Count, Q, QuerySet

from core.labs.models.keys import KeyDeviceObservation, KeyLockerDevice, KeyObservationStatus


def list_key_devices() -> QuerySet[KeyLockerDevice]:
    return (
        KeyLockerDevice.objects.select_related("locker")
        .annotate(
            pending_count=Count(
                "observations", filter=Q(observations__status=KeyObservationStatus.PENDING), distinct=True
            ),
            review_count=Count(
                "observations", filter=Q(observations__status=KeyObservationStatus.NEEDS_REVIEW), distinct=True
            ),
            slot_binding_count=Count("slot_bindings", distinct=True),
        )
        .order_by("locker__name", "id")
    )


def list_key_device_observations(
    *, status: str | None = None, device_id: int | None = None
) -> QuerySet[KeyDeviceObservation]:
    observations = KeyDeviceObservation.objects.select_related("device__locker", "loan")
    if status:
        observations = observations.filter(status=status)
    if device_id is not None:
        observations = observations.filter(device_id=device_id)
    return observations.order_by("-occurred_at", "-id")


def get_key_device_observation(*, observation_id: int) -> KeyDeviceObservation:
    return list_key_device_observations().get(pk=observation_id)
