"""Cell parsing and the formula guard of the spreadsheet writer."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal

import pytest

from core.infrastructure.spreadsheets import safe_cell_value, unguarded_cell_value
from core.labs.features.workbook_import.application.cells import CellError, parse
from core.labs.features.workbook_import.queries.sheets import BOOL, CHOICE, DATE, DECIMAL, INT, TEXT, UTILITIES, Column


@pytest.mark.parametrize(
    ("kind", "value", "expected"),
    [
        (TEXT, 12345.0, "12345"),
        (TEXT, "  HC-C-005QJ ", "HC-C-005QJ"),
        (INT, 3.0, 3),
        (INT, "4", 4),
        (DECIMAL, "96,49", Decimal("96.49")),
        (BOOL, "yes", True),
        (BOOL, "No", False),
        (DATE, "2026-Q2", date(2026, 4, 1)),
        (DATE, "2026-10-29", date(2026, 10, 29)),
        (UTILITIES, "230V, ethernet=2, gas=N2", {"230V": True, "ethernet": 2, "gas": "N2"}),
        (TEXT, None, None),
        (TEXT, "   ", None),
    ],
)
def test_parse(kind, value, expected):
    assert parse(value, Column("x", "X", kind)) == expected


def test_choice_accepts_labels_case_and_separators():
    column = Column("condition", "Condition", CHOICE, choice_list="condition")
    assert parse("In-Maintenance", column) == "in_maintenance"
    with pytest.raises(CellError, match="Pick one of"):
        parse("Broken", column)


@pytest.mark.parametrize(("kind", "value"), [(INT, 2.5), (INT, "two"), (DATE, "29/10/2026"), (BOOL, "maybe")])
def test_parse_rejects(kind, value):
    with pytest.raises(CellError):
        parse(value, Column("x", "X", kind))


@pytest.mark.parametrize("value", [datetime(2026, 1, 2), time(1, 1), timedelta(hours=30)])
def test_a_port_that_excel_turned_into_a_date_or_time_is_rejected(value):
    with pytest.raises(CellError, match="date or time"):
        parse(value, Column("x", "X", TEXT, text_cells=True))


def test_text_with_a_nul_character_is_rejected():
    with pytest.raises(CellError, match="unprintable"):
        parse("A\0B", Column("x", "X", TEXT))


def test_text_longer_than_the_field_is_rejected():
    with pytest.raises(CellError, match="at most 3"):
        parse("abcd", Column("x", "X", TEXT, max_length=3))


@pytest.mark.parametrize(
    ("written", "value"),
    [("DC Power", "power"), ("dc-power", "power"), ("AC_POWER", "ac_power"), ("wifi", "wifi"), ("Wi-Fi", "wifi"),
     ("Debug", "debug"), ("Debug (JTAG/SWD)", "debug"), ("T1 Ethernet", "ethernet_t1")],
)  # fmt: skip
def test_connection_type_accepts_the_label_with_or_without_brackets_and_the_api_value(written, value):
    assert parse(written, Column("type", "Type", CHOICE, choice_list="connection_type")) == value


def test_power_alone_is_refused_because_it_does_not_say_dc_or_ac():
    with pytest.raises(CellError, match="DC power, AC power"):
        parse("Power", Column("type", "Type", CHOICE, choice_list="connection_type"))


@pytest.mark.parametrize("value", ["=HYPERLINK(1)", "+1", "-1", "@SUM(A1)", "'=1", "''+1"])
def test_written_text_never_becomes_a_formula(value):
    assert safe_cell_value(value) == "'" + value
    assert unguarded_cell_value(safe_cell_value(value)) == value
    assert parse(safe_cell_value(value), Column("x", "X", TEXT)) == value


@pytest.mark.parametrize("value", ["'quoted", "'", "plain", 5])
def test_other_text_keeps_its_quote(value):
    assert unguarded_cell_value(value) == value
