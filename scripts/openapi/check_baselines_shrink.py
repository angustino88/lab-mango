"""Fail when a pull request grows a standards baseline instead of fixing the code.

The API standards gates and the pip-audit gate keep known drift in shrink-only baseline files. Each gate checks that the code matches
its committed baseline, so regenerating the baseline (``--write-baseline``, ``*_WRITE_BASELINE=1``) would hide new
violations from those gates. This check compares every baseline with the base branch: an added entry, or a raised
count, fails. Removing entries is always allowed.

Usage (CI runs it on pull requests): ``python scripts/openapi/check_baselines_shrink.py origin/main``.
Growing a baseline needs a change to the standard first (response standard GEN-8) and owner approval; the pull
request then carries the label ``standards-baseline-approved`` and CI skips this check (the label is the record).
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

BASELINES = {
    "core/common/openapi/contract_baseline.json": "violations",
    "core/common/openapi/runtime_baseline.json": "violations",
    "tests/architecture/api_mechanism_baseline.json": "drift",
    "scripts/security/pip_audit_baseline.json": "violations",
}


def _entries(payload: dict[str, Any], key: str) -> dict[str, int]:
    value = payload.get(key, [])
    if isinstance(value, list):
        return dict.fromkeys(value, 1)
    return {f"{rule} {path}": count for rule, files in value.items() for path, count in files.items()}


def _read(ref: str | None, path: str) -> dict[str, Any] | None:
    if ref is None:
        try:
            with open(path, encoding="utf-8") as handle:
                return json.load(handle)
        except FileNotFoundError:
            return None
    result = subprocess.run(["git", "show", f"{ref}:{path}"], capture_output=True, text=True, check=False)
    return json.loads(result.stdout) if result.returncode == 0 else None


def _ref_exists(ref: str) -> bool:
    result = subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], capture_output=True)
    return result.returncode == 0


def grown_entries(base_ref: str) -> list[str]:
    if not _ref_exists(base_ref):
        # Fail closed: an unknown base would make every baseline look new and skip the comparison.
        raise SystemExit(f"Base ref {base_ref!r} does not exist; fetch it first.")
    problems = []
    for path, key in BASELINES.items():
        head = _read(None, path)
        if head is None:
            continue
        base = _read(base_ref, path)
        before = _entries(base, key) if base is not None else {}
        after = _entries(head, key)
        if base is None:
            # A new gate starts with the drift it found on the base branch; the gate's own test proves the match.
            continue
        for entry, count in sorted(after.items()):
            if count > before.get(entry, 0):
                problems.append(f"{path}: {entry} ({before.get(entry, 0)} -> {count})")
    return problems


def main(argv: list[str]) -> int:
    base_ref = argv[1] if len(argv) > 1 else "origin/main"
    problems = grown_entries(base_ref)
    for line in problems:
        print(f"GROWN {line}")
    if problems:
        print(
            f"\n{len(problems)} baseline entries were added or raised against {base_ref}. Fix the code with the "
            "shared mechanism in docs/api/mechanisms.md instead of extending a baseline."
        )
        return 1
    print(f"Baselines only shrink against {base_ref}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
