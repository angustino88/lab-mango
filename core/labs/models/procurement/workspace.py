"""Order-specific access and short-lived presence leases."""

from django.conf import settings
from django.db import models


class PurchaseGrant(models.Model):
    purchase = models.ForeignKey("labs.Purchase", on_delete=models.CASCADE, related_name="grants")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    granted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    role = models.CharField(max_length=6, choices=(("viewer", "Viewer"), ("editor", "Editor")))
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "purchase"], name="purchase_grant_unique"),
            models.CheckConstraint(condition=models.Q(role__in=["viewer", "editor"]), name="purchase_grant_role"),
        ]


class PurchasePresence(models.Model):
    purchase = models.ForeignKey("labs.Purchase", on_delete=models.CASCADE, related_name="presence")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    seen = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["purchase", "user"], name="purchase_presence_unique")]
