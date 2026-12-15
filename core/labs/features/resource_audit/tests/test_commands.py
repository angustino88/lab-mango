"""Unit tests for UID-canonical resource audit commands and selectors."""

import pytest

from core.labs.features.resource_audit.exceptions import (
    AuditPermissionDeniedError,
    InvalidAuditResultError,
    ResourceAuditNotFoundError,
    ResourceNotFoundError,
)
from core.labs.features.resource_audit.public import (
    RecordAuditByUidInput,
    UpdateResourceAuditInput,
    delete_resource_audit,
    get_audit_result_options,
    get_latest_audit_by_uid,
    get_resource_audit,
    list_all_resource_audits,
    list_audits_by_uid,
    record_audit_by_uid,
    update_resource_audit,
)
from core.labs.models.auditing.resource_change_log import ResourceChangeLog
from tests.factories import BenchFactory, LabComputerFactory, UserFactory


@pytest.fixture
def auditor_user(db):
    return UserFactory(username="auditor_jane", email="auditor_jane@example.com")


@pytest.mark.django_db
class TestResourceAuditCommands:
    def test_record_resource_audit_by_uid(self, auditor_user):
        bench = BenchFactory(sku="BENCH-AUD-UID-01", name="Audited Bench 01")

        cmd = RecordAuditByUidInput(
            uid=bench.uid,
            result="FAIL",
            remarks="Audited via UID",
        )
        audit = record_audit_by_uid(cmd, actor=auditor_user)

        assert audit.id is not None
        assert audit.result == "FAIL"
        assert audit.resource_uid == bench.uid
        assert audit.resource_object_id == bench.pk
        assert audit.auditor == auditor_user

        audits = list_audits_by_uid(bench.uid)
        assert audits.count() == 1
        assert audits.first().id == audit.id

        log = ResourceChangeLog.objects.filter(resource_object_id=str(bench.id)).first()
        assert log is not None
        assert log.action == ResourceChangeLog.Action.CREATE

    def test_record_missing_result(self, auditor_user):
        comp = LabComputerFactory(sku="COMP-AUD-MISS-01")
        audit = record_audit_by_uid(
            RecordAuditByUidInput(uid=comp.uid, result="MISSING", remarks="Not on bench"),
            actor=auditor_user,
        )
        assert audit.result == "MISSING"
        assert get_latest_audit_by_uid(comp.uid).id == audit.id

    def test_record_resource_audit_invalid_result_raises(self, auditor_user):
        bench = BenchFactory(sku="BENCH-AUD-02")
        with pytest.raises(InvalidAuditResultError):
            record_audit_by_uid(RecordAuditByUidInput(uid=bench.uid, result="INVALID_RESULT"), actor=auditor_user)

    def test_record_resource_audit_unauthenticated_raises(self):
        bench = BenchFactory(sku="BENCH-AUD-03")
        with pytest.raises(AuditPermissionDeniedError):
            record_audit_by_uid(RecordAuditByUidInput(uid=bench.uid, result="PASS"), actor=None)

    def test_record_resource_audit_nonexistent_uid_raises(self, auditor_user):
        with pytest.raises(ResourceNotFoundError):
            record_audit_by_uid(
                RecordAuditByUidInput(uid="00000000-0000-0000-0000-000000000000", result="PASS"),
                actor=auditor_user,
            )

    def test_update_and_delete_resource_audit(self, auditor_user):
        bench = BenchFactory(sku="BENCH-AUD-04")
        audit = record_audit_by_uid(
            RecordAuditByUidInput(uid=bench.uid, result="FAIL", remarks="Needs fix"),
            actor=auditor_user,
        )

        updated = update_resource_audit(
            UpdateResourceAuditInput(audit_id=audit.id, result="PASS", remarks="Fixed and re-tested"),
            actor=auditor_user,
        )
        assert updated.result == "PASS"
        assert updated.remarks == "Fixed and re-tested"

        delete_resource_audit(audit.id, actor=auditor_user)
        assert get_resource_audit(audit.id) is None

        with pytest.raises(ResourceAuditNotFoundError):
            delete_resource_audit(audit.id, actor=auditor_user)

    def test_global_list_filtering_and_options(self, auditor_user):
        bench = BenchFactory(sku="BENCH-AUD-05")
        record_audit_by_uid(
            RecordAuditByUidInput(uid=bench.uid, result="PASS", remarks="First check"),
            actor=auditor_user,
        )
        record_audit_by_uid(
            RecordAuditByUidInput(uid=bench.uid, result="MISSING", remarks="Not present"),
            actor=auditor_user,
        )

        assert list_audits_by_uid(bench.uid).count() == 2
        assert list_all_resource_audits(result="MISSING").count() >= 1
        assert list_all_resource_audits(resource_type="bench").count() >= 2
        assert list_all_resource_audits(auditor_id=auditor_user.id).count() >= 2

        options = get_audit_result_options()
        assert [o["sku"] for o in options] == ["PASS", "FAIL", "MISSING", "NOT_ASSESSED"]
