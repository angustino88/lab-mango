"""What agent commands announce to other features. Receivers get IDs only and must not assume they hear every one."""

from django.dispatch import Signal

command_finished = Signal()
"""A command reached its end and its computer may take the next one. Sent after commit with ``agent_id``. Commands that
expire or time out in ``reconcile_commands`` are not announced."""

__all__ = ["command_finished"]
