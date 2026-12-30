"""Runtime code may import only packages that the production image installs (``uv sync --no-dev``).

CI installs the dev group too, so a runtime import of a dev-only package passes there and stops the production
image from starting.
"""

import ast
import re
import tomllib
from importlib.metadata import packages_distributions
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RUNTIME_ROOTS = ("core", "config")
NOT_RUNTIME = {"__pycache__", "tests"}


def _normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _production_distributions() -> set[str]:
    """The project's locked dependencies and theirs, extras included, without the dev group."""
    packages = {
        package["name"]: package for package in tomllib.loads((PROJECT_ROOT / "uv.lock").read_text("utf-8"))["package"]
    }
    pending = [("labmango-backend", "")]
    seen: set[tuple[str, str]] = set()
    while pending:
        name, extra = pending.pop()
        if (name, extra) in seen:
            continue
        seen.add((name, extra))
        package = packages[name]
        dependencies = (
            package.get("optional-dependencies", {}).get(extra, []) if extra else package.get("dependencies", [])
        )
        for dependency in dependencies:
            pending.append((dependency["name"], ""))
            pending.extend((dependency["name"], wanted) for wanted in dependency.get("extra", []))
    return {name for name, _ in seen}


def _unconditional_imports(tree: ast.Module):
    """Top-level names of modules imported whenever the file is loaded (not under ``if``, ``try`` or a function)."""
    for node in tree.body:
        if isinstance(node, ast.Import):
            yield from ((node.lineno, alias.name.partition(".")[0]) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.lineno, node.module.partition(".")[0]


def test_runtime_code_does_not_import_dev_only_packages():
    production = _production_distributions()
    dev_only = {
        module: sorted(set(distributions))
        for module, distributions in packages_distributions().items()
        if not production.intersection(map(_normalized, distributions))
    }
    assert "pytest" in dev_only and "django" not in dev_only  # the lockfile and the environment were both read

    violations = [
        f"{path.relative_to(PROJECT_ROOT)}:{line}: imports {module} ({', '.join(dev_only[module])})"
        for root in RUNTIME_ROOTS
        for path in sorted((PROJECT_ROOT / root).rglob("*.py"))
        if not NOT_RUNTIME.intersection(path.relative_to(PROJECT_ROOT).parts)
        for line, module in _unconditional_imports(ast.parse(path.read_text("utf-8-sig"), filename=str(path)))
        if module in dev_only
    ]
    assert not violations, "Runtime code imports packages missing from production:\n" + "\n".join(violations)
