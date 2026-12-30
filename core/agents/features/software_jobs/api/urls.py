"""Operator routes of software batches and jobs."""

from django.urls import path

from .views import (
    SoftwareBatchCancelAPIView,
    SoftwareBatchCreateAPIView,
    SoftwareBatchDetailAPIView,
    SoftwareJobCancelAPIView,
    SoftwareJobListAPIView,
)

urlpatterns = [
    path("api/software-batches", SoftwareBatchCreateAPIView.as_view(), name="software-batch-list"),
    path("api/software-batches/<uuid:batch_id>", SoftwareBatchDetailAPIView.as_view(), name="software-batch-detail"),
    path(
        "api/software-batches/<uuid:batch_id>/actions/cancel",
        SoftwareBatchCancelAPIView.as_view(),
        name="software-batch-cancel",
    ),
    path("api/software-jobs", SoftwareJobListAPIView.as_view(), name="software-job-list"),
    path(
        "api/software-jobs/<uuid:job_id>/actions/cancel",
        SoftwareJobCancelAPIView.as_view(),
        name="software-job-cancel",
    ),
]
