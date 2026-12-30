"""The sample workbook generator fills the served template so that Check and Apply import it without errors."""

from __future__ import annotations

import io
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from openpyxl import load_workbook
from rest_framework.test import APIClient

from tests.factories import UserFactory, grant_labs_role
from tools.sample_workbook.__main__ import main
from tools.sample_workbook.generator import Options, WorkbookGenerationError, generate

TEMPLATE_URL = "/api/labs/workbook-imports/template"


@pytest.fixture()
def admin_client(db) -> APIClient:
    call_command("provision_reference_data")
    user: Any = UserFactory(username="sampleadmin")
    grant_labs_role(user, "admin")
    client = APIClient()
    client.force_authenticate(user)
    return client


def _template(client: APIClient) -> bytes:
    response = client.get(TEMPLATE_URL)
    assert response.status_code == 200
    return response.content


def _send(client: APIClient, content: bytes, action: str) -> dict[str, Any]:
    upload = SimpleUploadedFile("sample.xlsx", content)
    response = client.post(f"/api/labs/workbook-imports/actions/{action}", {"file": upload}, format="multipart")
    assert response.status_code == 200, response.content
    return response.json()["data"]


def _column(content: bytes, sheet: str, header: str) -> list[Any]:
    worksheet = load_workbook(io.BytesIO(content))[sheet]
    headers = [str(cell.value or "").rstrip(" *") for cell in worksheet[2]]
    index = headers.index(header)
    return [row[index] for row in worksheet.iter_rows(min_row=4, values_only=True) if row[0] is not None]


def test_generated_workbook_applies_without_errors(admin_client):
    content, summary = generate(_template(admin_client), Options(rows=3, units_per_category=2, owner="SampleAdmin"))

    report = _send(admin_client, content, "apply")

    assert report["problems"] == []
    assert report["is_valid"] is True
    assert summary.owner == "sampleadmin"
    assert summary.rows_per_sheet["Rooms"] == 3
    assert set(_column(content, "Equipment", "Owner ID")) == {"sampleadmin"}
    sheets = {sheet["name"]: sheet for sheet in report["sheets"]}
    assert sheets["Equipment"]["created"] == summary.rows_per_sheet["Equipment"]
    assert sheets["Bench Placements"]["created"] == 2
    assert sheets["Connections"]["created"] == 2 * 4


def test_a_second_run_needs_a_new_prefix(admin_client):
    _send(admin_client, generate(_template(admin_client), Options(rows=2, units_per_category=1))[0], "apply")
    template = _template(admin_client)

    with pytest.raises(WorkbookGenerationError, match="prefix 'LAB'"):
        generate(template, Options(rows=2))
    report = _send(admin_client, generate(template, Options(rows=2, units_per_category=1, prefix="B2"))[0], "check")

    assert report["problems"] == []


def test_without_owner_the_owner_column_stays_blank(admin_client):
    content, summary = generate(_template(admin_client), Options(rows=2, units_per_category=1))

    assert summary.owner is None
    assert _column(content, "Rooms", "Owner ID") == [None, None]


def test_unknown_owner_and_oversized_requests_are_refused(admin_client):
    template = _template(admin_client)

    with pytest.raises(WorkbookGenerationError, match="No user 'nobody'"):
        generate(template, Options(rows=2, owner="nobody"))
    with pytest.raises(WorkbookGenerationError, match="exceeds 5000 Equipment rows"):
        generate(template, Options(rows=2, units_per_category=5000))
    with pytest.raises(WorkbookGenerationError, match="Unknown categories"):
        generate(template, Options(rows=2, categories=("Spaceships",)))


def test_command_line_writes_the_file(admin_client, tmp_path, capsys):
    template = tmp_path / "template.xlsx"
    template.write_bytes(_template(admin_client))
    output = tmp_path / "sample.xlsx"

    assert main([str(template), "-o", str(output), "--rows", "2", "--units", "1", "--categories", "Computing"]) == 0
    assert _column(output.read_bytes(), "Equipment", "Category") == ["Computing"]
    assert "owner: none" in capsys.readouterr().out
    assert main([str(template), "-o", str(output), "--owner", "nobody"]) == 2
