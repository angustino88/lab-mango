from django.apps import AppConfig


class LabsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core.labs"
    label = "labs"

    def ready(self) -> None:
        from core.labs.cache_invalidation import register_cache_invalidation
        from core.labs.features.equipment.defaults import REFERENCE_LISTS
        from core.labs.features.locations.public import STATION_TYPE_KINDS_KEY, provision_station_type_kinds
        from core.reference_data.registry import register_reference_lists, register_reference_provisioner

        register_reference_lists(REFERENCE_LISTS)
        # Station types stored as "Other / unspecified" whose name says "Rack" etc. are repaired once, at startup.
        register_reference_provisioner(STATION_TYPE_KINDS_KEY, provision_station_type_kinds)
        register_cache_invalidation()

