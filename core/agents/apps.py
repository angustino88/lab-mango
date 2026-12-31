"""Django application configuration for core.agents."""

from django.apps import AppConfig


class AgentsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core.agents"
    verbose_name = "Agents"

    def ready(self) -> None:
        from core.agents.features.commands.signing import check_signer_key, refuse_key_outside_signer
        from core.agents.features.software_jobs import receivers  # noqa: F401 - connects on import

        refuse_key_outside_signer()
        check_signer_key()
