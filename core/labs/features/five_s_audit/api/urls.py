"""Routes of the 5S audit under /api/labs/ (slashless, TRN-4)."""

from django.urls import path

from . import views

urlpatterns = [
    path("five-s/templates", views.FiveSTemplateListAPIView.as_view(), name="five-s-template-list"),
    path(
        "five-s/templates/<int:template_id>", views.FiveSTemplateDetailAPIView.as_view(), name="five-s-template-detail"
    ),
    path(
        "five-s/templates/<int:template_id>/versions",
        views.FiveSTemplateDraftCreateAPIView.as_view(),
        name="five-s-template-versions",
    ),
    path(
        "five-s/template-versions/<int:version_id>",
        views.FiveSTemplateVersionDetailAPIView.as_view(),
        name="five-s-template-version-detail",
    ),
    path(
        "five-s/template-versions/<int:version_id>/actions/publish",
        views.FiveSTemplateVersionPublishActionAPIView.as_view(),
        name="five-s-template-version-publish",
    ),
    path(
        "five-s/template-versions/<int:version_id>/actions/retire",
        views.FiveSTemplateVersionRetireActionAPIView.as_view(),
        name="five-s-template-version-retire",
    ),
    path(
        "five-s/targets/<str:target_type>/<int:target_id>/reference-photo",
        views.FiveSReferencePhotoAPIView.as_view(),
        name="five-s-reference-photo",
    ),
    path(
        "five-s/templates/<int:template_id>/versions/<int:version>",
        views.FiveSTemplateVersionAPIView.as_view(),
        name="five-s-template-version",
    ),
    path("five-s/overview", views.FiveSOverviewAPIView.as_view(), name="five-s-overview"),
    path("five-s/audits", views.FiveSAuditListCreateAPIView.as_view(), name="five-s-audit-list"),
    path("five-s/audits/<int:audit_id>", views.FiveSAuditDetailAPIView.as_view(), name="five-s-audit-detail"),
    path("five-s/audits/<int:audit_id>/sheet", views.FiveSAuditSheetAPIView.as_view(), name="five-s-audit-sheet"),
    path("five-s/audits/<int:audit_id>/report", views.FiveSAuditReportAPIView.as_view(), name="five-s-audit-report"),
    path(
        "five-s/audits/<int:audit_id>/answers/<int:answer_id>",
        views.FiveSAnswerAPIView.as_view(),
        name="five-s-audit-answer",
    ),
    path(
        "five-s/audits/<int:audit_id>/photos",
        views.FiveSAuditPhotoCreateAPIView.as_view(),
        name="five-s-audit-photos",
    ),
    path(
        "five-s/audits/<int:audit_id>/actions/start",
        views.FiveSAuditStartActionAPIView.as_view(),
        name="five-s-audit-start",
    ),
    path(
        "five-s/audits/<int:audit_id>/actions/mark-printed",
        views.FiveSAuditMarkPrintedActionAPIView.as_view(),
        name="five-s-audit-mark-printed",
    ),
    path(
        "five-s/audits/<int:audit_id>/actions/submit",
        views.FiveSAuditSubmitActionAPIView.as_view(),
        name="five-s-audit-submit",
    ),
    path(
        "five-s/audits/<int:audit_id>/actions/review",
        views.FiveSAuditReviewActionAPIView.as_view(),
        name="five-s-audit-review",
    ),
    path(
        "five-s/audits/<int:audit_id>/actions/cancel",
        views.FiveSAuditCancelActionAPIView.as_view(),
        name="five-s-audit-cancel",
    ),
    path("five-s/photos/<int:photo_id>", views.FiveSPhotoDetailAPIView.as_view(), name="five-s-photo-detail"),
    path(
        "five-s/audits/<int:audit_id>/fixes",
        views.FiveSAuditFixCreateAPIView.as_view(),
        name="five-s-audit-fixes",
    ),
    path("five-s/fixes", views.FiveSFixListAPIView.as_view(), name="five-s-fix-list"),
    path("five-s/schedules", views.FiveSScheduleListCreateAPIView.as_view(), name="five-s-schedule-list"),
    path(
        "five-s/schedules/<int:schedule_id>",
        views.FiveSScheduleDetailAPIView.as_view(),
        name="five-s-schedule-detail",
    ),
    path("five-s/trends", views.FiveSTrendAPIView.as_view(), name="five-s-trends"),
    path("five-s/fixes/<int:fix_id>", views.FiveSFixDetailAPIView.as_view(), name="five-s-fix-detail"),
    path(
        "five-s/fixes/<int:fix_id>/actions/complete",
        views.FiveSFixCompleteActionAPIView.as_view(),
        name="five-s-fix-complete",
    ),
    path(
        "five-s/fixes/<int:fix_id>/actions/verify",
        views.FiveSFixVerifyActionAPIView.as_view(),
        name="five-s-fix-verify",
    ),
    path(
        "five-s/fixes/<int:fix_id>/actions/reopen",
        views.FiveSFixReopenActionAPIView.as_view(),
        name="five-s-fix-reopen",
    ),
    path(
        "five-s/fixes/<int:fix_id>/actions/raise-ticket",
        views.FiveSFixRaiseTicketActionAPIView.as_view(),
        name="five-s-fix-raise-ticket",
    ),
    path(
        "five-s/fixes/<int:fix_id>/actions/cancel",
        views.FiveSFixCancelActionAPIView.as_view(),
        name="five-s-fix-cancel",
    ),
]
