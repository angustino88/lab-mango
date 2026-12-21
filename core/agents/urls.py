"""Agent URL exports."""

from .api.urls import urlpatterns as _agent_urlpatterns
from .features.commands.urls import urlpatterns as _command_urlpatterns

urlpatterns = [*_agent_urlpatterns, *_command_urlpatterns]

__all__ = ("urlpatterns",)
