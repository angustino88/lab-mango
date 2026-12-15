from django.conf import settings
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateTimeRangeField, RangeOperators
from django.db import models


class KeyLocker(models.Model):
    name = models.CharField(max_length=100, unique=True)
    location = models.CharField(max_length=120)


class KeySlot(models.Model):
    locker = models.ForeignKey(KeyLocker, on_delete=models.PROTECT, related_name="slots")
    number = models.PositiveSmallIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["locker", "number"], name="unique_locker_position")]


class LabKey(models.Model):
    slot = models.OneToOneField(KeySlot, on_delete=models.PROTECT, related_name="key")
    code = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    category = models.CharField(max_length=40)
    enabled = models.BooleanField(default=True)


class KeyBooking(models.Model):
    key = models.ForeignKey(LabKey, on_delete=models.PROTECT)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    start = models.DateTimeField()
    end = models.DateTimeField()
    cancelled = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(end__gt=models.F("start")), name="key_positive_interval"),
            ExclusionConstraint(
                name="key_no_overlap",
                expressions=[
                    ("key", RangeOperators.EQUAL),
                    (
                        models.Func("start", "end", function="TSTZRANGE", output_field=DateTimeRangeField()),
                        RangeOperators.OVERLAPS,
                    ),
                ],
                condition=models.Q(cancelled=False),
            ),
        ]


class KeyLoan(models.Model):
    key = models.ForeignKey(LabKey, on_delete=models.PROTECT)
    booking = models.OneToOneField(KeyBooking, null=True, on_delete=models.PROTECT, related_name="loan")
    holder = models.CharField(max_length=150)
    taken = models.DateTimeField(auto_now_add=True)
    due = models.DateTimeField()
    returned = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["key"], condition=models.Q(returned=None), name="one_open_key_loan")
        ]


class KeyEvent(models.Model):
    request_id = models.UUIDField(unique=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    slot = models.ForeignKey(KeySlot, null=True, on_delete=models.PROTECT)
    action = models.CharField(max_length=30)
    details = models.JSONField()
    created = models.DateTimeField(auto_now_add=True)
