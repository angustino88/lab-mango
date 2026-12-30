"""Agents Celery task registry, imported by autodiscovery (``config/celery_app.py``)."""

from core.agents.features.commands.tasks import reconcile_commands_task, sign_command_task
from core.agents.features.software.tasks import sync_software_catalog_task

__all__ = ["reconcile_commands_task", "sign_command_task", "sync_software_catalog_task"]
