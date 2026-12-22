"""URL routes for Service Desk ticket feature."""

from django.urls import path

from . import views, work_logs, workflow

urlpatterns = [
    # Ticket collections and detail
    path("tickets", views.TicketListCreateAPIView.as_view(), name="ticket-list-create"),
    path("work-logs", work_logs.WorkLogReportListAPIView.as_view(), name="work-log-report-list"),
    path("work-logs/summary", work_logs.WorkLogReportSummaryAPIView.as_view(), name="work-log-report-summary"),
    path(
        "work-logs/contributors", work_logs.WorkLogContributorsAPIView.as_view(), name="work-log-report-contributors"
    ),
    path("people/options", views.ServiceDeskPeopleOptionsAPIView.as_view(), name="service-desk-people-options"),
    path("tickets/stats", views.QueueStatsAPIView.as_view(), name="ticket-queue-stats"),
    path("tickets/bulk", workflow.TicketBulkAPIView.as_view(), name="ticket-bulk"),
    path("reports", workflow.ServiceDeskReportAPIView.as_view(), name="service-desk-report"),
    path("request-templates", workflow.RequestTemplateListAPIView.as_view(), name="request-template-list"),
    path("saved-views", workflow.SavedViewListCreateAPIView.as_view(), name="saved-view-list-create"),
    path("saved-views/<int:view_id>", workflow.SavedViewDetailAPIView.as_view(), name="saved-view-detail"),
    path("tickets/<str:key>", views.TicketDetailAPIView.as_view(), name="ticket-detail"),
    path("tickets/<str:key>/actions/assign", views.TicketAssignAPIView.as_view(), name="ticket-assign"),
    path("tickets/<str:key>/actions/transition", views.TicketTransitionAPIView.as_view(), name="ticket-transition"),
    path("tickets/<str:key>/actions/submit-csat", views.TicketCsatAPIView.as_view(), name="ticket-csat"),
    path("tickets/<str:key>/actions/approve", workflow.TicketApproveAPIView.as_view(), name="ticket-approve"),
    path("tickets/<str:key>/actions/reject", workflow.TicketRejectAPIView.as_view(), name="ticket-reject"),
    path(
        "tickets/<str:key>/actions/start-outage",
        workflow.TicketStartOutageAPIView.as_view(),
        name="ticket-start-outage",
    ),
    path(
        "tickets/<str:key>/outages/<int:outage_id>/actions/record-repair",
        workflow.TicketOutageRecordRepairAPIView.as_view(),
        name="ticket-outage-record-repair",
    ),
    path(
        "tickets/<str:key>/outages/<int:outage_id>/actions/verify",
        workflow.TicketOutageVerifyAPIView.as_view(),
        name="ticket-outage-verify",
    ),
    path(
        "tickets/<str:key>/outages/<int:outage_id>/actions/cancel",
        workflow.TicketOutageCancelAPIView.as_view(),
        name="ticket-outage-cancel",
    ),
    path(
        "tickets/<str:key>/checklist-items/<int:item_id>",
        workflow.TicketChecklistItemAPIView.as_view(),
        name="ticket-checklist-item",
    ),
    path("tickets/<str:key>/presence", workflow.TicketPresenceAPIView.as_view(), name="ticket-presence"),
    path("tickets/<str:key>/resources", views.TicketResourceLinkAPIView.as_view(), name="ticket-resources"),
    path(
        "tickets/<str:key>/resources/<str:resource_type>/<str:resource_id>",
        views.TicketResourceLinkDetailAPIView.as_view(),
        name="ticket-resource-detail",
    ),
    path("tickets/<str:key>/comments", views.TicketCommentListCreateAPIView.as_view(), name="ticket-comments"),
    path(
        "tickets/<str:key>/comments/<int:comment_id>",
        views.TicketCommentDetailAPIView.as_view(),
        name="ticket-comment-detail",
    ),
    path("tickets/<str:key>/work-logs", work_logs.TicketWorkLogListCreateAPIView.as_view(), name="ticket-work-logs"),
    path(
        "tickets/<str:key>/work-logs/<int:work_log_id>",
        work_logs.TicketWorkLogDetailAPIView.as_view(),
        name="ticket-work-log-detail",
    ),
    path(
        "tickets/<str:key>/attachments", views.TicketAttachmentListCreateAPIView.as_view(), name="ticket-attachments"
    ),
    path(
        "tickets/<str:key>/attachments/<int:attachment_id>",
        views.TicketAttachmentDetailAPIView.as_view(),
        name="ticket-attachment-detail",
    ),
    path("tickets/<str:key>/watchers", views.TicketWatcherAPIView.as_view(), name="ticket-watchers"),
    path(
        "tickets/<str:key>/watchers/<int:user_id>",
        views.TicketWatcherDetailAPIView.as_view(),
        name="ticket-watcher-detail",
    ),
    path("tickets/<str:key>/links", views.TicketLinkListCreateAPIView.as_view(), name="ticket-links"),
    path("tickets/<str:key>/links/<int:link_id>", views.TicketLinkDetailAPIView.as_view(), name="ticket-link-detail"),
    path("tickets/<str:key>/activity", views.TicketActivityListAPIView.as_view(), name="ticket-activity"),
    # Direct attachments download
    path(
        "attachments/<int:attachment_id>/download",
        views.TicketAttachmentDownloadAPIView.as_view(),
        name="ticket-attachment-download",
    ),
    # Resource ticket history
    path(
        "resources/<str:resource_type>/<str:resource_id>/tickets",
        views.ResourceTicketHistoryAPIView.as_view(),
        name="resource-ticket-history",
    ),
    # Categories catalog and options
    path("categories", views.AdminCategoryListCreateAPIView.as_view(), name="category-list-create"),
    path("categories/options", views.CategoryOptionsAPIView.as_view(), name="service-desk-categories-options"),
    path("categories/<int:category_id>", views.AdminCategoryDetailAPIView.as_view(), name="category-detail"),
    # Priorities catalog and options
    path("priorities", views.AdminPriorityListCreateAPIView.as_view(), name="priority-list-create"),
    path("priorities/options", views.PriorityOptionsAPIView.as_view(), name="service-desk-priorities-options"),
    path("priorities/<int:priority_id>", views.AdminPriorityDetailAPIView.as_view(), name="priority-detail"),
    # Statuses catalog and options
    path("statuses", views.AdminStatusListCreateAPIView.as_view(), name="status-list-create"),
    path("statuses/options", views.StatusOptionsAPIView.as_view(), name="service-desk-statuses-options"),
    path("statuses/<int:status_id>", views.AdminStatusDetailAPIView.as_view(), name="status-detail"),
    # Teams catalog and options
    path("teams", views.AdminTeamListCreateAPIView.as_view(), name="team-list-create"),
    path("teams/options", views.TeamOptionsAPIView.as_view(), name="service-desk-teams-options"),
    path("teams/<int:team_id>", views.AdminTeamDetailAPIView.as_view(), name="team-detail"),
    # Labels catalog and options
    path("labels", views.AdminLabelListCreateAPIView.as_view(), name="label-list-create"),
    path("labels/options", views.LabelOptionsAPIView.as_view(), name="service-desk-labels-options"),
    path("labels/<int:label_id>", views.AdminLabelDetailAPIView.as_view(), name="label-detail"),
    path("canned-responses", views.CannedResponseListAPIView.as_view(), name="canned-response-list"),
    # Admin configuration (workflow, canned responses, settings)
    path("admin/transitions", views.AdminTransitionListCreateAPIView.as_view(), name="admin-transition-list-create"),
    path(
        "admin/transitions/<int:transition_id>",
        views.AdminTransitionDetailAPIView.as_view(),
        name="admin-transition-detail",
    ),
    path(
        "admin/canned-responses",
        views.AdminCannedResponseListCreateAPIView.as_view(),
        name="admin-canned-response-list-create",
    ),
    path(
        "admin/canned-responses/<int:response_id>",
        views.AdminCannedResponseDetailAPIView.as_view(),
        name="admin-canned-response-detail",
    ),
    path("admin/settings", views.AdminSettingsAPIView.as_view(), name="admin-settings"),
]
