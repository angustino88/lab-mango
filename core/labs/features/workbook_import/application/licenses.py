"""Import license inventory and grant equipment seats through the license feature."""

from __future__ import annotations

from typing import Any

from core.labs.features.licenses.public import (
    AssignLicenseInput,
    CreateLicenseInput,
    LicenseConflict,
    UpdateLicenseInput,
    assign_license,
    create_license,
    license_catalog_entries,
    lock_license_workbook_targets,
    update_license,
)
from core.labs.models import Department, Group

from .context import ImportRun, Row
from .updates import changed_fields

_REQUIRED_CATALOG = ("vendor", "product", "type", "category")
_CATALOG_FIELDS = (*_REQUIRED_CATALOG, "restriction")
_INVENTORY_FIELDS = ("name", "remark", "seats", "max_version", "serial_number", "expiry_date")


def _sku_set(rows: list[Row], key: str) -> set[str]:
    return {value for row in rows if not row.failed and (value := row.get(key)) is not None}


def _failed_tags(rows: list[Row]) -> dict[str, int]:
    return {sku: row.number for row in rows if row.failed and (sku := row.get("sku")) is not None}


def _assignment_pair(row: Row) -> tuple[str, str] | None:
    license_sku, equipment_sku = row.get("license"), row.get("equipment")
    return (license_sku, equipment_sku) if license_sku and equipment_sku else None


def _license_values(
    run: ImportRun, row: Row, catalogs: dict[str, dict[str, int]], *, creating: bool
) -> dict[str, Any]:
    values = {key: row.get(key) for key in _INVENTORY_FIELDS if row.get(key) is not None}
    for key, entries in catalogs.items():
        name = row.get(key)
        if name is None:
            if creating and key in _REQUIRED_CATALOG:
                run.row_error(
                    row, f"{run.header_for(row.sheet, key)} is required for a new license.", key=key, code="required"
                )
            continue
        pk = entries.get(name.lower())
        if pk is None:
            run.row_error(row, f"'{name}' is not in the license catalog.", key=key, code="unknown_reference")
        else:
            values[f"{key}_id"] = pk
    seats = values.get("seats")
    if seats is not None and not 1 <= seats <= 32767:
        run.row_error(row, "Enter a whole number from 1 to 32767.", key="seats", code="invalid_value")
    if row.failed:
        return values

    for key, model in (("department", Department), ("group", Group)):
        pk = run.catalog.optional(row, key, model)
        if pk is not None:
            values[f"{key}_id"] = pk
    owner = run.catalog.user(row)
    if owner is not None:
        values["owner_id"] = owner
    return values


def import_licenses(run: ImportRun) -> None:
    inventory = run.rows("licenses")
    assignments = run.rows("license_assignments")
    if not inventory and not assignments:
        return
    equipment, licenses, active_pairs = lock_license_workbook_targets(
        equipment_skus=_sku_set(assignments, "equipment"),
        license_skus=_sku_set(inventory, "sku") | _sku_set(assignments, "license"),
    )
    catalogs = {
        field: {name.lower(): pk for pk, name, _ in license_catalog_entries(field, names=_sku_set(inventory, field))}
        for field in _CATALOG_FIELDS
    }

    def license_row(row: Row) -> str | None:
        sku = row.get("sku")
        existing = licenses.get(sku)
        if existing is not None and not run.upsert:
            raise run.fail(
                row, f"Asset tag '{sku}' already exists. Use Update existing.", key="sku", code="already_exists"
            )
        values = _license_values(run, row, catalogs, creating=existing is None)
        if row.failed:
            return None
        try:
            if existing is None:
                licenses[sku] = create_license(CreateLicenseInput(sku=sku, **values), actor=run.actor)
                return "created"
            changes = changed_fields(existing, values)
            if not changes:
                return "existing"
            update_license(UpdateLicenseInput(license_id=existing.pk, changes=changes), actor=run.actor)
            return "updated"
        except LicenseConflict as error:
            raise run.fail(row, str(error), key=error.field, code=error.reason) from error

    run.each("licenses", license_row, identity_for=lambda row: row.get("sku"))
    failed_licenses = _failed_tags(inventory)
    failed_equipment = _failed_tags(run.rows("equipment"))

    def assignment_row(row: Row) -> str:
        license_sku, equipment_sku = row.get("license"), row.get("equipment")
        for key, sku, failed_rows, sheet in (
            ("license", license_sku, failed_licenses, "Licenses"),
            ("equipment", equipment_sku, failed_equipment, "Equipment"),
        ):
            if number := failed_rows.get(sku):
                raise run.fail(
                    row, f"'{sku}' is in {sheet} row {number}, which has errors.", key=key, code="failed_reference"
                )
        license = licenses.get(license_sku)
        if license is None:
            raise run.fail(
                row, f"No active license has asset tag '{license_sku}'.", key="license", code="unknown_reference"
            )
        equipment_id = equipment.get(equipment_sku)
        if equipment_id is None:
            raise run.fail(
                row, f"No active equipment has asset tag '{equipment_sku}'.", key="equipment", code="unknown_reference"
            )
        if (license.pk, equipment_id) in active_pairs:
            return "existing"
        try:
            assign_license(
                AssignLicenseInput(equipment_id=equipment_id, license_id=license.pk, require_assignable=True),
                actor=run.actor,
            )
        except LicenseConflict as error:
            raise run.fail(row, str(error), key="license", code=error.reason) from error
        return "created"

    run.each("license_assignments", assignment_row, natural_key="equipment", identity_for=_assignment_pair)
