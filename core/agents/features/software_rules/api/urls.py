"""Operator routes of software rules."""

from django.urls import path

from .views import (
    SoftwareRuleComputerListAPIView,
    SoftwareRuleDetailAPIView,
    SoftwareRuleEndAPIView,
    SoftwareRuleListCreateAPIView,
    SoftwareRulePauseAPIView,
    SoftwareRuleResumeAPIView,
)

_RULE = "api/software-rules/<uuid:rule_id>"

urlpatterns = [
    path("api/software-rules", SoftwareRuleListCreateAPIView.as_view(), name="software-rule-list"),
    path(_RULE, SoftwareRuleDetailAPIView.as_view(), name="software-rule-detail"),
    path(f"{_RULE}/computers", SoftwareRuleComputerListAPIView.as_view(), name="software-rule-computers"),
    path(f"{_RULE}/actions/pause", SoftwareRulePauseAPIView.as_view(), name="software-rule-pause"),
    path(f"{_RULE}/actions/resume", SoftwareRuleResumeAPIView.as_view(), name="software-rule-resume"),
    path(f"{_RULE}/actions/end", SoftwareRuleEndAPIView.as_view(), name="software-rule-end"),
]
