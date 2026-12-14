"""URL patterns for resource auditing and scoped audit sessions (clean slate, UID-canonical)."""

from django.urls import path

from . import views

urlpatterns = [
    # Offline catalog v2 for scanner & scoped audit sessions
    path(
        "audit-catalog",
        views.AuditCatalogAPIView.as_view(),
        name="resource-audit-catalog",
    ),
    # Scoped & hierarchical audit sessions
    path(
        "audit-sessions/preview",
        views.AuditSessionPreviewAPIView.as_view(),
        name="audit-session-preview",
    ),
    path(
        "audit-sessions",
        views.AuditSessionListCreateAPIView.as_view(),
        name="audit-session-list-create",
    ),
    path(
        "audit-sessions/<int:session_id>",
        views.AuditSessionDetailAPIView.as_view(),
        name="audit-session-detail",
    ),
    path(
        "audit-sessions/<int:session_id>/summary",
        views.AuditSessionSummaryAPIView.as_view(),
        name="audit-session-summary",
    ),
    path(
        "audit-sessions/<int:session_id>/items",
        views.AuditSessionItemListAPIView.as_view(),
        name="audit-session-items",
    ),
    path(
        "audit-sessions/<int:session_id>/scans",
        views.AuditSessionScanCreateAPIView.as_view(),
        name="audit-session-scans",
    ),
    path(
        "audit-sessions/<int:session_id>/actions/complete",
        views.AuditSessionCompleteActionAPIView.as_view(),
        name="audit-session-complete",
    ),
    path(
        "audit-sessions/<int:session_id>/actions/cancel",
        views.AuditSessionCancelActionAPIView.as_view(),
        name="audit-session-cancel",
    ),
    # Canonical ad-hoc single-resource audits (by immutable UID)
    path(
        "resources/uid/<uuid:uid>/audits",
        views.ResourceAuditByUidView.as_view(),
        name="resource-audit-by-uid",
    ),
    # Global audit log and detail
    path(
        "audits",
        views.AllResourceAuditListAPIView.as_view(),
        name="resource-audit-all-list",
    ),
    path(
        "audits/<int:audit_id>",
        views.ResourceAuditDetailAPIView.as_view(),
        name="resource-audit-detail",
    ),
]
