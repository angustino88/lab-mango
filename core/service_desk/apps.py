from django.apps import AppConfig


class ServiceDeskConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core.service_desk"
    verbose_name = "Service Desk"

    def ready(self) -> None:
        from core.reference_data.registry import register_reference_provisioner
        from core.service_desk.features.tickets.defaults import (
            PROVISIONER_KEY,
            provision_service_desk_defaults,
        )

        register_reference_provisioner(PROVISIONER_KEY, provision_service_desk_defaults)
