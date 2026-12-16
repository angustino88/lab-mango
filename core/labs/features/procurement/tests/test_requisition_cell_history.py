"""Who last changed each sheet cell, derived from the requisition's audit trail."""

import pytest

from core.labs.features.procurement.tests.test_requisition_collaboration import (
    ROOT,
    add_line,
    api,
    create,
    invite,
    person,
)

pytestmark = pytest.mark.django_db


def changes(client, rid):
    response = client.get(f"{ROOT}/{rid}/line-cell-changes")
    assert response.status_code == 200, response.content
    return {(row["item_id"], row["field"]["value"]): row for row in response.json()["data"]}


def test_each_cell_names_whoever_saved_it_last():
    owner, editor = person("history-owner", display_name="Ana Ruiz"), person("history-editor", display_name="Ben Ito")
    rid = create(api(owner))
    invite(api(owner), rid, editor, "editor")
    line = add_line(api(owner), rid).json()["data"]
    removed = add_line(api(owner), rid).json()["data"]
    api(editor).patch(
        f"{ROOT}/{rid}/items/{line['id']}",
        {"quantity": 7, "notes": "Ben"},
        format="json",
        HTTP_IF_MATCH=f'"item-{line["id"]}-v1"',
    )
    api(owner).delete(f"{ROOT}/{rid}/items/{removed['id']}", HTTP_IF_MATCH=f'"item-{removed["id"]}-v1"')

    cells = changes(api(owner), rid)
    assert cells[(line["id"], "quantity")]["actor"] == {
        "id": editor.pk,
        "username": "history-editor",
        "display_name": "Ben Ito",
    }
    assert cells[(line["id"], "quantity")]["is_creation"] is False
    assert cells[(line["id"], "notes")]["actor"]["display_name"] == "Ben Ito"
    # Cells the editor did not touch still name the person who added the line.
    assert cells[(line["id"], "description")]["actor"]["display_name"] == "Ana Ruiz"
    assert cells[(line["id"], "description")]["is_creation"] is True
    assert cells[(line["id"], "quantity")]["field"] == {"value": "quantity", "label": "Quantity"}
    # Removed lines are left out.
    assert not any(item_id == removed["id"] for item_id, _ in cells)


def test_cell_history_follows_requisition_read_access():
    owner = person("history-owner-2")
    rid = create(api(owner))
    assert api(person("history-outsider", role=None)).get(f"{ROOT}/{rid}/line-cell-changes").status_code == 403
    assert api(owner).get(f"{ROOT}/999999/line-cell-changes").status_code == 404
