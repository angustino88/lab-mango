"""Migration 0002 refuses, changing no data, when active titles for every agent (team empty) already repeat."""

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

BEFORE = [("service_desk", "0001_initial")]
AFTER = [("service_desk", "0002_canned_response_title_unique_for_all_teams")]


def _migrate(targets):
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(targets)
    return executor


@pytest.mark.django_db(transaction=True)
def test_migration_stops_without_changing_data_when_global_titles_repeat():
    executor = _migrate(BEFORE)
    try:
        canned = executor.loader.project_state(BEFORE).apps.get_model("service_desk", "CannedResponse")
        # Before 0002 a NULL team does not collide, so two active "every agent" rows can share a title.
        first = canned.objects.create(title="Ack", body="One", is_active=True)
        second = canned.objects.create(title="Ack", body="Two", is_active=True)

        with pytest.raises(RuntimeError, match="active more than once for every agent"):
            _migrate(AFTER)

        rows = list(canned.objects.filter(title="Ack").order_by("pk").values_list("pk", "body", "is_active"))
        assert rows == [(first.pk, "One", True), (second.pk, "Two", True)]
        recorder = MigrationExecutor(connection).recorder
        assert ("service_desk", AFTER[0][1]) not in recorder.applied_migrations()

        canned.objects.filter(pk=second.pk).update(is_active=False)
        _migrate(AFTER)  # once the owner resolves the duplicate, the migration goes through
    finally:
        _migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())
