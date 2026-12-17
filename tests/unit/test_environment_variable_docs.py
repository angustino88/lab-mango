"""docs/architecture/environment-variables.md lists every environment variable the settings read or a template sets."""

import ast
import re
from pathlib import Path

from config.settings.booking_notifications import SLOT_WATCH_INTERVALS

ROOT = Path(__file__).resolve().parents[2]
REFERENCE = ROOT / "docs" / "architecture" / "environment-variables.md"
SETTINGS_DIR = ROOT / "config" / "settings"
TEMPLATES = [ROOT / ".env.example", *sorted((ROOT / ".envs").glob("*/.*.example"))]

_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
_ENV_CASTS = {"bool", "int", "float", "str", "list", "tuple", "dict", "json", "url", "db", "db_url", "cache", "path"}


def _literal_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and _NAME.match(node.value):
        return node.value
    return None


def _is_env_call(func: ast.expr) -> bool:
    """``env(...)`` or ``env.<cast>(...)`` (django-environ)."""
    if isinstance(func, ast.Name):
        return func.id == "env"
    return (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Name)
        and func.value.id == "env"
        and func.attr in _ENV_CASTS
    )


def _is_os_environ(node: ast.expr) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "environ"
        and isinstance(node.value, ast.Name)
        and node.value.id == "os"
    )


def _is_os_call(func: ast.expr) -> bool:
    """``os.getenv(...)``, ``os.environ.get(...)``, ``os.environ.setdefault(...)``."""
    if not isinstance(func, ast.Attribute):
        return False
    if func.attr == "getenv":
        return isinstance(func.value, ast.Name) and func.value.id == "os"
    return func.attr in {"get", "setdefault"} and _is_os_environ(func.value)


def settings_variables() -> set[str]:
    names: set[str] = set()
    for path in SETTINGS_DIR.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and node.args and (_is_env_call(node.func) or _is_os_call(node.func)):
                name = _literal_name(node.args[0])
            elif isinstance(node, ast.Subscript) and _is_os_environ(node.value):
                name = _literal_name(node.slice)
            else:
                continue
            if name:
                names.add(name)
    # Read through a table, not a literal call (config/settings/booking_notifications.py).
    names.update(name for name, *_ in SLOT_WATCH_INTERVALS.values())
    return names


def template_variables() -> dict[str, set[str]]:
    """Names assigned in each template, commented-out examples included (``# NAME=``)."""
    assignment = re.compile(r"^\s*(?:#\s*)?([A-Z][A-Z0-9_]*)=", re.MULTILINE)
    return {
        str(path.relative_to(ROOT)): set(assignment.findall(path.read_text(encoding="utf-8"))) for path in TEMPLATES
    }


def documented_variables() -> set[str]:
    """First-column names of the reference tables: rows starting with ``| `NAME` |``."""
    return set(re.findall(r"^\|\s*`([A-Z][A-Z0-9_]*)`\s*\|", REFERENCE.read_text(encoding="utf-8"), re.MULTILINE))


def test_scanner_finds_known_variables():
    # Guards against a scanner that silently finds nothing.
    found = settings_variables()
    assert {"DATABASE_URL", "DB_POOL_ENABLED", "THROTTLE_AUTH_SSO_LOGIN", "LABMANGO_AUTH_TEST_PORT"} <= found
    assert "BENCH_SLOT_WATCH_COLLECT_INTERVAL_SECONDS" in found
    assert len(TEMPLATES) >= 2


def test_every_variable_read_by_settings_is_documented():
    missing = sorted(settings_variables() - documented_variables())
    assert not missing, f"Add these to {REFERENCE.relative_to(ROOT)}: {missing}"


def test_every_template_variable_is_documented():
    documented = documented_variables()
    missing = {template: sorted(names - documented) for template, names in template_variables().items()}
    missing = {template: names for template, names in missing.items() if names}
    assert not missing, f"Add these to {REFERENCE.relative_to(ROOT)}: {missing}"


def test_reference_lists_each_variable_once():
    rows = re.findall(r"^\|\s*`([A-Z][A-Z0-9_]*)`\s*\|", REFERENCE.read_text(encoding="utf-8"), re.MULTILINE)
    duplicates = sorted({name for name in rows if rows.count(name) > 1})
    assert not duplicates, f"Listed more than once: {duplicates}"
