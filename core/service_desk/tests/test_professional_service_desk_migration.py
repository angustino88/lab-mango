"""Migration 0003 keeps existing tickets and settings, starts with every new behavior off, and reverses."""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

BEFORE = [("service_desk", "0002_canned_response_title_unique_for_all_teams")]
AFTER = [("service_desk", "0003_professional_service_desk")]


def _migrate(targets):
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(targets)
    return MigrationExecutor(connection).loader.project_state(targets).apps


@pytest.mark.django_db(transaction=True)
def test_existing_rows_survive_and_new_behavior_is_off():
    try:
        apps = _migrate(BEFORE)
        apps.get_model("service_desk", "ServiceDeskSettings").objects.update_or_create(
            pk=1, defaults={"sla_at_risk_percent": 95}
        )

        apps = _migrate(AFTER)
        settings = apps.get_model("service_desk", "ServiceDeskSettings").objects.get(pk=1)
        assert (settings.sla_at_risk_percent, settings.sla_escalation_percent) == (95, 95)
        assert settings.business_hours_enabled is False
        assert settings.repair_verification_required is False
        assert settings.holidays == []

        apps = _migrate(BEFORE)
        assert apps.get_model("service_desk", "ServiceDeskSettings").objects.get(pk=1).sla_at_risk_percent == 95
        assert "service_desk_ticketresourceoutage" not in connection.introspection.table_names()
    finally:
        _migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())
