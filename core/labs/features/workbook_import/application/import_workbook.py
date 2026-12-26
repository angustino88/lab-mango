"""Check or apply one data workbook: every sheet in one transaction, all or nothing."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

from django.db import OperationalError, connection, transaction

from ..contracts import MODE_CREATE, MODES, ImportReport, SheetRows
from ..exceptions import WorkbookImportNotAllowed, WorkbookRejected
from ..queries.sheets import SHEETS
from .connections import import_connections, lock_named_units
from .context import ImportRun
from .equipment import import_equipment
from .licenses import import_licenses
from .policies import can_import_workbook
from .progress import ProgressTracker
from .references import import_references
from .spaces import import_spaces

_IMPORT_LOCK_KEY = "labs.workbook_import.apply"
_CONCURRENT_WRITE_STATES = frozenset({"40001", "40P01"})


def _acquire_apply_lock() -> None:
    """Serialize workbook applies, and checks of connections and licenses, across dependent sheets."""
    if connection.vendor != "postgresql":
        return
    number = int.from_bytes(hashlib.sha256(_IMPORT_LOCK_KEY.encode()).digest()[:8], "big", signed=True)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [number])


@dataclass(frozen=True, slots=True)
class ImportWorkbookInput:
    sheets: tuple[SheetRows, ...]
    # SHA-256 of the uploaded file; makes the reference writes of one file replay-safe.
    file_digest: str
    dry_run: bool = True
    template_version: str | None = None
    # ``create`` (default): every asset tag must be new. ``upsert``: an existing asset tag updates its record.
    mode: str = MODE_CREATE
    # Optional client-generated UUID key for live progress polling via GET /workbook-imports/progress/{progress_key}.
    progress_key: str | None = None


class _Rollback(Exception):
    pass


def import_workbook(command: ImportWorkbookInput, *, actor: Any) -> ImportReport:
    """Create every row of the workbook in sheet order, or nothing.

    ``dry_run`` runs the same writes and rolls them back, so the check sees exactly what applying would do
    (references created earlier in the file are visible to later sheets). Applying a workbook with any error
    raises ``WorkbookRejected`` with the full report and saves nothing.

    Race guard: a transaction-scoped advisory lock serializes applies, and checks that lock many
    records (connections, licenses). Each owning
    feature also enforces its invariants using row locks and database constraints.
    """
    if not can_import_workbook(actor):
        raise WorkbookImportNotAllowed("Only Labs administrators can import workbooks.")
    if command.mode not in MODES:
        raise ValueError(f"Unknown import mode {command.mode!r}.")
    tracker = (
        ProgressTracker(command.progress_key, actor=actor, dry_run=command.dry_run) if command.progress_key else None
    )
    report = ImportReport(dry_run=command.dry_run, template_version=command.template_version, mode=command.mode)
    run = ImportRun(
        actor=actor,
        report=report,
        file_digest=command.file_digest,
        mode=command.mode,
        dry_run=command.dry_run,
        progress=tracker,
    )
    try:
        try:
            with transaction.atomic():
                run.bind(command.sheets, SHEETS)
                if not command.dry_run or any(
                    run.rows(key) for key in ("connections", "licenses", "license_assignments")
                ):
                    if tracker is not None:
                        tracker.waiting_lock()
                    _acquire_apply_lock()
                run.start_progress()
                if not run.bound:
                    run.problem("Workbook", "No sheet of the data template was found in the file.", code="no_sheets")
                lock_named_units(run)
                import_references(run)
                import_spaces(run)
                import_equipment(run)
                import_connections(run)
                import_licenses(run)
                if tracker is not None:
                    tracker.finalizing()
                if command.dry_run or not report.valid:
                    raise _Rollback
        except _Rollback:
            run.discard_written_files()
    except Exception as error:
        run.discard_written_files()
        sqlstate = getattr(error.__cause__, "sqlstate", None)
        if not isinstance(error, OperationalError) or sqlstate not in _CONCURRENT_WRITE_STATES:
            if tracker is not None:
                tracker.fail()
            raise
        run.problem(
            "Workbook",
            "A concurrent write interrupted the import. Run Check again and retry Apply.",
            code="concurrent_write",
        )
    if not command.dry_run and not report.valid:
        if tracker is not None:
            tracker.fail("Nothing was imported: the workbook has errors.")
        raise WorkbookRejected(report)
    if tracker is not None:
        tracker.complete()
    return report


__all__ = ["ImportWorkbookInput", "import_workbook"]
