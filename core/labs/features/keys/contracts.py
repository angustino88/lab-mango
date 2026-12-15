"""Wire representation of the locker dashboard."""

from rest_framework import serializers as s

from core.common.api.summary_serializers import embedded_resource


@embedded_resource
class Reservation(s.Serializer):
    id = s.IntegerField()
    starts_at = s.DateTimeField(source="start")
    ends_at = s.DateTimeField(source="end")
    is_mine = s.BooleanField(source="own")
    owner = s.CharField(allow_blank=True)
    is_collected = s.BooleanField(source="collected")


@embedded_resource
class OpenLoan(s.Serializer):
    id = s.IntegerField()
    due_at = s.DateTimeField(source="due")
    holder = s.CharField(allow_blank=True)


class KeyDetails(s.Serializer):
    name = s.CharField()
    code = s.CharField()
    category = s.CharField()
    is_enabled = s.BooleanField(source="enabled")
    bookings = Reservation(many=True)
    loan = OpenLoan(allow_null=True)


@embedded_resource
class LockerSlot(s.Serializer):
    id = s.IntegerField()
    number = s.IntegerField()
    key = KeyDetails(allow_null=True)


@embedded_resource
class LockerSummary(s.Serializer):
    id = s.IntegerField()
    name = s.CharField()
    location = s.CharField()
    slots = LockerSlot(many=True)


@embedded_resource
class KeyActivity(s.Serializer):
    id = s.IntegerField()
    created_at = s.DateTimeField(source="time")
    actor = s.CharField()
    action = s.CharField()
    place = s.CharField()
    holder = s.CharField(allow_blank=True)


class KeyOverview(s.Serializer):
    is_manager = s.BooleanField(source="manager")
    lockers = LockerSummary(many=True)
    history = KeyActivity(many=True)
