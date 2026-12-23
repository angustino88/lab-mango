"""Reading a storey from the free text of ``Room.floor``."""

import pytest

from core.labs.features.locations.rooms.floors import floor_name, floor_number


@pytest.mark.parametrize(
    ("text", "number", "name"),
    [
        ("3", 3, "Level 3"),
        ("3F", 3, "Level 3"),
        ("L3", 3, "Level 3"),
        ("Level 3", 3, "Level 3"),
        (" floor  3 ", 3, "Level 3"),
        ("3rd floor", 3, "Level 3"),
        ("12", 12, "Level 12"),
        ("0", 0, "Ground floor"),
        ("G", 0, "Ground floor"),
        ("Ground Floor", 0, "Ground floor"),
        ("-1", -1, "Basement 1"),
        ("B2", -2, "Basement 2"),
        ("B1F", -1, "Basement 1"),
        ("B-1", -1, "Basement 1"),
        ("Basement", -1, "Basement 1"),
        ("Basement level 2", -2, "Basement 2"),
        ("Annex  east", None, "Annex east"),
        ("3-4", None, "3-4"),
        ("", None, "Floor not recorded"),
    ],
)
def test_floor_text(text, number, name):
    assert floor_number(text) == number
    assert floor_name(text) == name
