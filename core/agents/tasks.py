"""Agents Celery task registry, imported by autodiscovery (``config/celery_app.py``)."""

from core.agents.features.commands.tasks import reconcile_commands_task, sign_command_task
from core.agents.features.software.tasks import sync_software_catalog_task
from core.agents.features.software_jobs.tasks import start_next_jobs_task, start_waiting_jobs_task
from core.agents.features.software_rules.tasks import apply_software_rule_task, apply_software_rules_task

__all__ = [
    "apply_software_rule_task",
    "apply_software_rules_task",
    "reconcile_commands_task",
    "sign_command_task",
    "start_next_jobs_task",
    "start_waiting_jobs_task",
    "sync_software_catalog_task",
]
