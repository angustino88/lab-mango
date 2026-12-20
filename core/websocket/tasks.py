"""Celery tasks of the websocket app, imported here so ``autodiscover_tasks`` registers them."""

from core.websocket.features.teams_delivery.tasks import deliver_teams_messages_task

__all__ = ["deliver_teams_messages_task"]
