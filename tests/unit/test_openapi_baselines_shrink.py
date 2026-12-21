"""The baseline guard (scripts/openapi/check_baselines_shrink.py) refuses grown baselines and accepts shrunk ones."""

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "openapi" / "check_baselines_shrink.py"
_spec = importlib.util.spec_from_file_location("check_baselines_shrink", SCRIPT)
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)

CONTRACT = "core/common/openapi/contract_baseline.json"
MECHANISMS = "tests/architecture/api_mechanism_baseline.json"


def _install(monkeypatch, base, head):
    monkeypatch.setattr(guard, "_ref_exists", lambda ref: True)
    monkeypatch.setattr(guard, "_read", lambda ref, path: (head if ref is None else base).get(path))


def test_added_entry_and_raised_count_fail(monkeypatch):
    base = {CONTRACT: {"violations": ["A x"]}, MECHANISMS: {"drift": {"MECH-QUERY": {"core/a.py": 2}}}}
    head = {
        CONTRACT: {"violations": ["A x", "B y"]},
        MECHANISMS: {"drift": {"MECH-QUERY": {"core/a.py": 3, "core/b.py": 1}}},
    }
    _install(monkeypatch, base, head)
    assert guard.grown_entries("base") == [
        f"{CONTRACT}: B y (0 -> 1)",
        f"{MECHANISMS}: MECH-QUERY core/a.py (2 -> 3)",
        f"{MECHANISMS}: MECH-QUERY core/b.py (0 -> 1)",
    ]


def test_shrinking_passes(monkeypatch):
    base = {CONTRACT: {"violations": ["A x", "B y"]}, MECHANISMS: {"drift": {"MECH-QUERY": {"core/a.py": 2}}}}
    head = {CONTRACT: {"violations": ["A x"]}, MECHANISMS: {"drift": {"MECH-QUERY": {"core/a.py": 1}}}}
    _install(monkeypatch, base, head)
    assert guard.grown_entries("base") == []


def test_a_baseline_new_on_this_branch_is_left_to_its_gate(monkeypatch):
    _install(monkeypatch, {}, {MECHANISMS: {"drift": {"MECH-QUERY": {"core/a.py": 5}}}})
    assert guard.grown_entries("base") == []


def test_unknown_base_ref_fails_closed():
    import pytest

    with pytest.raises(SystemExit, match="does not exist"):
        guard.grown_entries("origin/no-such-branch-for-the-guard")
