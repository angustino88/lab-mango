"""Starts the next software job of a computer as soon as its command has ended."""

from django.dispatch import receiver

from core.agents.features.commands.public import command_finished

from .application import enqueue_next_jobs


@receiver(command_finished, dispatch_uid="software_jobs.start_next")
def start_next_after_command(*, agent_id: int, **kwargs) -> None:
    enqueue_next_jobs([agent_id])
