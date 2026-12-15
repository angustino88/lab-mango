"""Who, besides its creator, works on a requisition draft.

A requisition draft belongs to the person who created it. The creator invites other lab coordinators or
administrators as collaborators: an editor may change the draft's header and lines and send it on, a viewer
follows it. Everything after the draft stage (receiving, payments, references) keeps its finance permissions.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils.translation import gettext_lazy as _


class RequisitionCollaboratorRole(models.TextChoices):
    EDITOR = "editor", _("Editor")
    VIEWER = "viewer", _("Viewer")


class RequisitionCollaborator(models.Model):
    """One invited person on one requisition. Rows are removed when access is revoked (audited)."""

    requisition = models.ForeignKey("labs.Requisition", related_name="collaborators", on_delete=models.CASCADE)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="+", on_delete=models.CASCADE)
    role = models.CharField(max_length=8, choices=RequisitionCollaboratorRole.choices)
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, related_name="+", null=True, blank=True, on_delete=models.SET_NULL
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "labs"
        ordering = ("id",)
        indexes = [models.Index(fields=("user", "-updated_at"), name="rqn_collaborator_user_idx")]
        constraints = [
            models.UniqueConstraint(fields=("requisition", "user"), name="rqn_collaborator_unique"),
            models.CheckConstraint(
                condition=Q(role__in=RequisitionCollaboratorRole.values), name="rqn_collaborator_role_valid"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.requisition_id}:{self.user_id}:{self.role}"


class RequisitionComment(models.Model):
    """Append-only discussion. Keep the original line ID even after a draft line is removed."""

    requisition = models.ForeignKey("labs.Requisition", related_name="comments", on_delete=models.CASCADE)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, related_name="+", on_delete=models.PROTECT)
    client_id = models.UUIDField()
    item_id = models.PositiveBigIntegerField(null=True)
    body = models.CharField(max_length=2000)
    mentions = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "labs"
        constraints = [
            models.UniqueConstraint(fields=["requisition", "author", "client_id"], name="rq_comment_retry"),
        ]
        indexes = [models.Index(fields=["requisition", "-id"], name="rq_comment_recent")]
