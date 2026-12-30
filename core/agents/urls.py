"""Agent URL exports."""

from .api.urls import urlpatterns as _agent_urlpatterns
from .features.commands.urls import urlpatterns as _command_urlpatterns
from .features.software.urls import urlpatterns as _software_urlpatterns
from .features.software_jobs.urls import urlpatterns as _software_job_urlpatterns

urlpatterns = [*_agent_urlpatterns, *_command_urlpatterns, *_software_urlpatterns, *_software_job_urlpatterns]

__all__ = ("urlpatterns",)
