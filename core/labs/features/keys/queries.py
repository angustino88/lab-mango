from django.utils import timezone

from core.labs.models.keys import KeyBooking, KeyEvent, KeyLoan, KeyLocker

from .application import operator


def overview(user):
    manager = operator(user)
    now = timezone.now()
    loans = {x.key_id: x for x in KeyLoan.objects.filter(returned=None)}
    schedule = {}
    for b in KeyBooking.objects.filter(cancelled=False, end__gt=now).select_related("owner", "loan").order_by("start"):
        own = b.owner_id == user.pk
        schedule.setdefault(b.key_id, []).append(
            dict(
                id=b.pk,
                start=b.start,
                end=b.end,
                own=own,
                owner=b.owner.username if manager or own else "",
                collected=hasattr(b, "loan"),
            )
        )
    lockers = []
    for locker in KeyLocker.objects.prefetch_related("slots__key").order_by("name"):
        slots = []
        for s in sorted(locker.slots.all(), key=lambda s: s.number):
            item = dict(id=s.pk, number=s.number, key=None)
            slots.append(item)
            if not hasattr(s, "key"):
                continue
            k = s.key
            loan = loans.get(k.pk)
            item["key"] = dict(
                name=k.name,
                code=k.code,
                category=k.category,
                enabled=k.enabled,
                bookings=schedule.get(k.pk, []),
                loan=dict(id=loan.pk, due=loan.due, holder=loan.holder if manager else "") if loan else None,
            )
        lockers.append(dict(id=locker.pk, name=locker.name, location=locker.location, slots=slots))
    history = []
    if manager:
        for e in KeyEvent.objects.select_related("actor", "slot__locker").order_by("-pk")[:100]:
            history.append(
                dict(
                    id=e.pk,
                    time=e.created,
                    actor=e.actor.username,
                    holder=e.details.get("holder", ""),
                    action=e.action,
                    place=f"{e.slot.locker.name} / {e.slot.number}" if e.slot else e.details["name"],
                )
            )
    return dict(manager=manager, lockers=lockers, history=history)
