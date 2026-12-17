from django.urls import path

from . import views

urlpatterns = [
    path("service-records", views.ServiceRecordListCreateAPIView.as_view(), name="service-record-list-create"),
    path("service-records/due", views.ServiceRecordDueListAPIView.as_view(), name="service-record-due-list"),
    path(
        "service-records/<int:service_record_id>",
        views.ServiceRecordDetailAPIView.as_view(),
        name="service-record-detail",
    ),
    path(
        "service-records/<int:service_record_id>/certificate",
        views.ServiceRecordCertificateAPIView.as_view(),
        name="service-record-certificate",
    ),
    path(
        "service-records/<int:service_record_id>/actions/attach-certificate",
        views.ServiceRecordAttachCertificateAPIView.as_view(),
        name="service-record-attach-certificate",
    ),
]
