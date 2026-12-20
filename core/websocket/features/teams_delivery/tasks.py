"""Celery entry point for the shared Teams outbox (beat: ``teams-notifications-delivery``)."""

from celery import shared_task

from .service import deliver_teams_messages


@shared_task(name="websocket.deliver_teams_messages", soft_time_limit=80, time_limit=90)
def deliver_teams_messages_task(limit: int = 20) -> dict[str, int]:
    return deliver_teams_messages(limit=limit)


__all__ = ["deliver_teams_messages_task"]
