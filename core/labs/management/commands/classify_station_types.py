"""List station types stored as "Other / unspecified" whose name says their kind; repair them only with --fix."""

from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from core.labs.features.locations.public import audit_station_type_kinds


class Command(BaseCommand):
    help = (
        "List every station type of kind 'Other / unspecified' whose name reads as a rack, table, cabinet or "
        "shelving (e.g. '42U Test Rack'). Changes nothing unless --fix is passed. --fix sets that kind (and a "
        "rack's height from the name) and gives the type's stations with no rack height that height. Models are "
        "never changed."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--fix", action="store_true", help="Repair the listed types. Default: list only.")
        parser.add_argument("--type", type=int, action="append", default=[], help="Only this station type id.")

    def handle(self, *args: Any, **options: Any) -> None:
        rows = audit_station_type_kinds(fix=options["fix"], type_ids=tuple(options["type"]))
        if not rows:
            self.stdout.write("Every station type's kind matches its name.")
            return
        for row in rows:
            units = f", {row.default_rack_units} U" if row.default_rack_units else ""
            self.stdout.write(f"#{row.type_id} {row.name}: generic, name reads as {row.kind}{units}")
            for fix in row.fixes:
                self.stdout.write(f"    fixed: {fix}")
        if not options["fix"]:
            self.stdout.write(f"{len(rows)} type(s) listed. Nothing changed; pass --fix to repair.")
