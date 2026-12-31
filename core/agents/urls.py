"""Agent URL exports."""

from .api.urls import urlpatterns as _agent_urlpatterns
from .features.commands.urls import urlpatterns as _command_urlpatterns
from .features.software.urls import urlpatterns as _software_urlpatterns
from .features.software_jobs.urls import urlpatterns as _software_job_urlpatterns
from .features.software_overview.urls import urlpatterns as _software_overview_urlpatterns
from .features.software_rules.urls import urlpatterns as _software_rule_urlpatterns

urlpatterns = [
    *_agent_urlpatterns,
    *_command_urlpatterns,
    *_software_urlpatterns,
    *_software_job_urlpatterns,
    *_software_rule_urlpatterns,
    *_software_overview_urlpatterns,
]

__all__ = ("urlpatterns",)
