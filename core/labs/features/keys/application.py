import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone

from core.common.domain.errors import Forbidden, ValidationFailed
from core.labs.models.keys import KeyBooking, KeyEvent, KeyLoan, KeyLocker, KeySlot, LabKey
from core.users.public import LabsPermission, effective_permissions


def operator(user):
    permissions = effective_permissions(user)
    if not permissions:
        raise Forbidden()
    return LabsPermission.LAB_OPERATIONS_MANAGE in permissions


def check(condition, message):
    if not condition:
        raise ValidationFailed(message)


@transaction.atomic
def execute(user, data):
    manager = operator(user)
    action = data["action"]
    if action not in ("book", "cancel") and not manager:
        raise Forbidden()
    payload = json.loads(json.dumps(data, cls=DjangoJSONEncoder))
    event, created = KeyEvent.objects.get_or_create(
        request_id=data["request_id"], defaults=dict(actor=user, action=action, details=payload)
    )
    if not created:
        check(
            event.actor_id == user.pk
            and {k: event.details.get(k) for k in payload} == payload
            and event.action == action,
            "Request ID already used.",
        )
        return
    if action == "locker":
        locker = KeyLocker.objects.create(name=data["name"], location=data["location"])
        KeySlot.objects.bulk_create([KeySlot(locker=locker, number=i + 1) for i in range(data["count"])])
        return
    slot = KeySlot.objects.select_for_update().get(pk=data["slot"])
    event.slot = slot
    event.save(update_fields=["slot"])
    if action == "assign":
        LabKey.objects.create(slot=slot, code=data["code"].upper(), name=data["name"], category=data["category"])
        return
    key = LabKey.objects.get(slot=slot)
    now = timezone.now()
    bookings = KeyBooking.objects.filter(key=key, cancelled=False)
    loan = KeyLoan.objects.filter(key=key, returned=None).first()
    if action == "cancel":
        booking = bookings.get(pk=data["booking"])
        if booking.owner_id != user.pk and not manager:
            raise Forbidden()
        check(booking.end > now and not hasattr(booking, "loan"), "Booking no longer cancellable.")
        booking.cancelled = True
        booking.save(update_fields=["cancelled"])
    elif action == "return":
        check(loan and loan.pk == data["loan"], "This checkout is no longer active.")
        event.details["holder"] = loan.holder
        event.save(update_fields=["details"])
        loan.returned = now
        loan.save(update_fields=["returned"])
    elif action == "toggle":
        check(not loan and not bookings.filter(end__gt=now).exists(), "Resolve checkouts and bookings first.")
        key.enabled = data["enabled"]
        key.save(update_fields=["enabled"])
    elif action == "book":
        start, end = data["start"], data["end"]
        check(
            key.enabled and end > start and end > now and start >= now - timezone.timedelta(minutes=1),
            "Choose a valid future time for an enabled key.",
        )
        check(not loan or (loan.due > now and loan.due <= start), "Key still out during this time.")
        KeyBooking.objects.create(key=key, owner=user, start=start, end=end)
    elif action == "checkout":
        check(not loan and key.enabled, "Key unavailable.")
        if data.get("booking"):
            booking = bookings.select_related("owner").get(
                pk=data["booking"], start__lte=now, end__gt=now, loan__isnull=True
            )
            event.details["holder"] = booking.owner.username
            event.save(update_fields=["details"])
            KeyLoan.objects.create(key=key, booking=booking, holder=booking.owner.username, due=booking.end)
        else:
            check(
                data["due"] > now and not bookings.filter(start__lt=data["due"], end__gt=now).exists(),
                "Choose a future return time before the next booking.",
            )
            KeyLoan.objects.create(key=key, holder=data["holder"], due=data["due"])
