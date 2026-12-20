"""Fail CI when a locked dependency has a known vulnerability that is not already listed for an upgrade.

Purpose and owner: docs/ai-team/quality-gates.md "Supply chain and secrets". It audits ``uv.lock`` (exported as a
requirements file, so nothing is installed) with pip-audit against the PyPI advisory data, and compares the result
with ``scripts/security/pip_audit_baseline.json``:

* an advisory not in the baseline fails: upgrade the package (``uv lock --upgrade-package <name>``);
* an advisory in the baseline that no longer applies fails until it is removed, so a fix stays fixed;
* the baseline lists only advisories whose fix needs a planned major upgrade. It may only shrink
  (``scripts/openapi/check_baselines_shrink.py``); adding one needs owner approval.

Usage: ``python scripts/security/pip_audit_gate.py`` (needs ``uv``). ``--prune`` removes fixed entries.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

PIP_AUDIT = "pip-audit==2.9.0"
BASELINE_PATH = Path(__file__).with_name("pip_audit_baseline.json")


def _requirements() -> str:
    exported = subprocess.run(
        ["uv", "export", "--frozen", "--no-hashes", "--no-emit-project", "--format", "requirements-txt"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    # Local path packages (``-e ./packages/...``) have no advisories and pip-audit cannot version them.
    return "\n".join(line for line in exported.splitlines() if not line.startswith("-e "))


def audit() -> dict[str, str]:
    """``{"<package> <advisory id>": "<package> <version>, fixed in <versions>"}`` for the locked dependencies."""
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as handle:
        handle.write(_requirements())
    result = subprocess.run(
        ["uvx", PIP_AUDIT, "-r", handle.name, "--no-deps", "--disable-pip", "--progress-spinner", "off", "-f", "json"],
        capture_output=True,
        text=True,
        check=False,
    )
    Path(handle.name).unlink(missing_ok=True)
    try:
        report = json.loads(result.stdout)
    except ValueError:
        raise SystemExit(f"pip-audit did not produce a report:\n{result.stderr}") from None
    found = {}
    for dependency in report.get("dependencies", []):
        for vuln in dependency.get("vulns", []):
            fixes = ", ".join(vuln.get("fix_versions", [])) or "no fix yet"
            found[f"{dependency['name']} {vuln['id']}"] = (
                f"{dependency['name']} {dependency['version']}, fixed in {fixes}"
            )
    return found


def load_baseline() -> set[str]:
    if not BASELINE_PATH.exists():
        return set()
    return set(json.loads(BASELINE_PATH.read_text(encoding="utf-8"))["violations"])


def write_baseline(keys: set[str]) -> None:
    payload = {
        "description": (
            "Known advisories whose fix needs a planned major upgrade (scripts/security/pip_audit_gate.py). "
            "Shrinks only; never add an entry to make CI pass: upgrade the package."
        ),
        "violations": sorted(keys),
    }
    BASELINE_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    found = audit()
    baseline = load_baseline()
    if "--prune" in argv:
        write_baseline(baseline & set(found))
        baseline = load_baseline()
    new = sorted(key for key in found if key not in baseline)
    fixed = sorted(baseline - set(found))
    for key in new:
        print(f"NEW   {key}: {found[key]}")
    for key in fixed:
        print(f"FIXED {key}: remove it from {BASELINE_PATH.name} (--prune)")
    print(f"{len(found)} advisories, {len(new)} new, {len(fixed)} fixed but still listed")
    return 1 if new or fixed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
