"""List rack stations that cannot behave as racks; repair them only with --fix."""

from typing import Any

from django.core.management.base import BaseCommand, CommandParser

from core.labs.features.locations.public import audit_rack_stations


class Command(BaseCommand):
    help = (
        "List every station whose type is a rack but which has no rack height (rack_units) or shows a model that "
        "is not a rack; with --place-shelves, also benches on it with no unit position. Changes nothing unless "
        "--fix is passed. --fix sets the rack height from the station type (or --units), shows the sized rack "
        "shell that fits the station, and places unplaced benches as shelves at the lowest free units."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--fix", action="store_true", help="Repair what can be repaired. Default: list only.")
        parser.add_argument("--station", type=int, action="append", default=[], help="Only this station id.")
        parser.add_argument("--units", type=int, help="Rack height for stations whose type has no default.")
        parser.add_argument("--place-shelves", action="store_true", help="Also check benches with no U position.")
        parser.add_argument("--shelf-units", type=int, default=2, help="Height of a placed shelf, in U (default 2).")

    def handle(self, *args: Any, **options: Any) -> None:
        rows = audit_rack_stations(
            fix=options["fix"],
            station_ids=tuple(options["station"]),
            units=options["units"],
            place_shelves=options["place_shelves"],
            shelf_units=options["shelf_units"],
        )
        if not rows:
            self.stdout.write("Every rack station has a rack height and a rack model.")
            return
        for row in rows:
            units = f"{row.rack_units} U" if row.rack_units else "no U"
            self.stdout.write(f"#{row.station_id} {row.name} ({row.type_name}, {units}): {'; '.join(row.problems)}")
            for fix in row.fixes:
                self.stdout.write(f"    fixed: {fix}" if not fix.startswith("skipped") else f"    {fix}")
        if not options["fix"]:
            self.stdout.write(f"{len(rows)} station(s) listed. Nothing changed; pass --fix to repair.")
