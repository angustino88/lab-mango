"""``python -m tools.sample_workbook``: fill a downloaded data workbook template with sample rows."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from tools.sample_workbook.generator import Options, WorkbookGenerationError, generate


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m tools.sample_workbook",
        description=(
            "Fill a data workbook template (downloaded from the app: GET /api/labs/workbook-imports/template) "
            "with consistent sample rows. Upload the result with Check, then Apply."
        ),
    )
    parser.add_argument("template", type=Path, help="the downloaded template (.xlsx)")
    parser.add_argument("-o", "--output", type=Path, required=True, help="file to write (.xlsx)")
    parser.add_argument(
        "--owner",
        help="login of the owner of rooms, stations, benches and equipment; it must be in the template's "
        "Users sheet. Leave out for no owner (works for any account)",
    )
    parser.add_argument(
        "--rows",
        type=int,
        default=100,
        help="rows per reference and space sheet: departments, groups, rooms, stations, benches ... (default 100)",
    )
    parser.add_argument(
        "--units", type=int, default=None, help="equipment units per category (default: same as --rows)"
    )
    parser.add_argument(
        "--categories",
        default="",
        help="comma-separated category names that get equipment, e.g. 'Computing,Display' (default: all)",
    )
    parser.add_argument(
        "--prefix",
        default="LAB",
        help="prefix of every asset tag and generated name, 1-8 letters or digits (default LAB). "
        "Use a new prefix to import again into the same database",
    )
    parser.add_argument("--seed", type=int, default=1, help="random seed for weights and sizes (default 1)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    options = Options(
        rows=args.rows,
        units_per_category=args.units,
        owner=args.owner,
        prefix=args.prefix,
        categories=tuple(name.strip() for name in args.categories.split(",") if name.strip()),
        seed=args.seed,
    )
    try:
        content, summary = generate(args.template.read_bytes(), options)
    except (OSError, WorkbookGenerationError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    args.output.write_bytes(content)
    total = sum(summary.rows_per_sheet.values())
    print(f"Wrote {args.output} ({total} rows, owner: {summary.owner or 'none'})")
    for name, count in summary.rows_per_sheet.items():
        print(f"  {name}: {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
