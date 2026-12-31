"""Operator routes of software batches and jobs."""

from django.urls import path

from .views import (
    SoftwareBatchCancelAPIView,
    SoftwareBatchComputerListAPIView,
    SoftwareBatchDetailAPIView,
    SoftwareBatchListCreateAPIView,
    SoftwareBatchRetryAPIView,
    SoftwareJobCancelAPIView,
    SoftwareJobListAPIView,
)

urlpatterns = [
    path("api/software-batches", SoftwareBatchListCreateAPIView.as_view(), name="software-batch-list"),
    path("api/software-batches/<uuid:batch_id>", SoftwareBatchDetailAPIView.as_view(), name="software-batch-detail"),
    path(
        "api/software-batches/<uuid:batch_id>/actions/cancel",
        SoftwareBatchCancelAPIView.as_view(),
        name="software-batch-cancel",
    ),
    path(
        "api/software-batches/<uuid:batch_id>/actions/retry",
        SoftwareBatchRetryAPIView.as_view(),
        name="software-batch-retry",
    ),
    path(
        "api/software-batches/<uuid:batch_id>/computers",
        SoftwareBatchComputerListAPIView.as_view(),
        name="software-batch-computers",
    ),
    path("api/software-jobs", SoftwareJobListAPIView.as_view(), name="software-job-list"),
    path(
        "api/software-jobs/<uuid:job_id>/actions/cancel",
        SoftwareJobCancelAPIView.as_view(),
        name="software-job-cancel",
    ),
]
