"""Static boundary tests: the public surface and the layers' imports."""

import ast
from pathlib import Path

FEATURE_ROOT = Path(__file__).resolve().parents[1]
FEATURE = "core.labs.features.five_s_audit"


def _module(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))


def _exports(path: Path) -> set[str]:
    for node in _module(path).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "__all__" for t in node.targets):
            return set(ast.literal_eval(node.value))
    raise AssertionError(f"{path} must declare __all__")


def _imports(path: Path) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(_module(path)):
        if isinstance(node, ast.ImportFrom) and node.module is not None and node.level == 0:
            modules.add(node.module)
            modules.update(f"{node.module}.{alias.name}" for alias in node.names)
    return modules


def test_public_surface():
    assert _exports(FEATURE_ROOT / "public.py") == {
        "FiveSAuditError",
        "FiveSAuditNotFoundError",
        "FiveSTargetScore",
        "latest_score_for_target",
    }


def test_internal_layers_do_not_import_the_public_facade_or_urls():
    for layer in ("api", "application", "queries"):
        for path in (FEATURE_ROOT / layer).rglob("*.py"):
            imported = _imports(path)
            assert f"{FEATURE}.public" not in imported, path
            assert f"{FEATURE}.urls" not in imported, path


def test_queries_and_contracts_stay_below_application_and_api():
    for path in (FEATURE_ROOT / "queries").rglob("*.py"):
        assert not any(m.startswith((f"{FEATURE}.application", f"{FEATURE}.api")) for m in _imports(path)), path
    contracts = _imports(FEATURE_ROOT / "contracts.py")
    assert not any(m.startswith(("django", "rest_framework", "core.labs")) for m in contracts)
