import os

from celery import Celery
from celery.signals import worker_init
from django.conf import settings

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.local")

app = Celery("labmango")

# Using a string here means the worker doesn't have to serialize
# the configuration object to child processes.
# - namespace='CELERY' means all celery-related configuration keys
#   should have a `CELERY_` prefix.
app.config_from_object("django.conf:settings", namespace="CELERY")

# Load task modules from all registered Django app configs.
app.autodiscover_tasks()

SIGNER_TASKS = frozenset({"agents.commands.sign"})


@worker_init.connect
def keep_only_signing_on_the_signer(sender=None, **_kwargs) -> None:
    """The worker that holds the command signing key knows no other task, whatever is put on its queue."""
    if getattr(settings, "AGENT_COMMAND_IS_SIGNER", False):
        for name in [name for name in app.tasks if name not in SIGNER_TASKS]:
            app.tasks.unregister(name)


# Connect Celery signals to WebSocket pub/sub bridge
import core.websocket.celery_signals  # noqa: F401, E402
