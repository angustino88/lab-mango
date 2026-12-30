"""Rooms, benches, equipment and licenses of the demo lab, and what happened to them: services, downtime, loans."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from functools import cached_property
from typing import Any

from tools.stubs.demo.people import People
from tools.stubs.demo.timeline import FIRST_DAY, Calendar, Event, load, moment


@dataclass(frozen=True, slots=True)
class Unit:
    """One piece of equipment: where it belongs, and the requisition that bought it (``via``) when that is told."""

    sku: str
    model: str
    bench: str | None
    room: str | None
    via: str | None


class Benches(dict[str, Any]):
    """Benches by their key in the story. Asking for one that somebody deleted fails like any other missing row."""

    def __missing__(self, key: str) -> Any:
        from core.labs.models import Bench

        raise Bench.DoesNotExist(f"The demo bench {key!r} has been deleted.")


class Inventory:
    def __init__(self, calendar: Calendar, people: People) -> None:
        self.calendar = calendar
        self.people = people
        self.spec = load("inventory")
        self.units = self._plan_units()
        self.bench_specs: dict[str, dict[str, Any]] = {item["key"]: item for item in self.spec["benches"]}
        bought = {
            line["model"] for item in load("procurement")["requisitions"] for line in item["lines"] if "model" in line
        }
        # Equipment that a requisition buys is registered when it is received (procurement.py), the rest at the start.
        self.initial_units = [unit for unit in self.units if unit.model not in bought or self._came_with_the_lab(unit)]

    # Plan -------------------------------------------------------------------------------------------------

    def _plan_units(self) -> list[Unit]:
        numbers: dict[str, int] = defaultdict(int)
        units = []

        def add(model: str, *, bench: str | None = None, room: str | None = None, via: str | None = None) -> None:
            prefix = self.spec["models"][model]["prefix"]
            numbers[prefix] += 1
            units.append(Unit(f"{prefix}-{numbers[prefix]:03d}", model, bench, room, via))

        for bench in self.spec["benches"]:
            for model in self.spec["kits"][bench["kit"]]:
                add(model, bench=bench["key"])
        for extra in self.spec["extra_units"]:
            for _ in range(extra.get("count", 1)):
                add(extra["model"], bench=extra.get("bench"), room=extra.get("room"), via=extra.get("via"))
        return units

    @staticmethod
    def _came_with_the_lab(unit: Unit) -> bool:
        return unit.model == "debugger" and unit.via is None  # only the spare probes were bought later

    def units_bought(self, requisition: str, model: str) -> list[Unit]:
        """The units a requisition line paid for: those that name it, else the ones that name no requisition."""
        units = [unit for unit in self.units if unit.model == model]
        return [unit for unit in units if unit.via == requisition] or [unit for unit in units if unit.via is None]

    # Lookups ----------------------------------------------------------------------------------------------

    def room(self, key: str) -> Any:
        from core.labs.models import Room

        sku = next(item["sku"] for item in self.spec["rooms"] if item["key"] == key)
        return Room.objects.get(sku=sku, deleted_at__isnull=True)

    @cached_property
    def benches(self) -> Benches:
        """The demo benches by key. Read once: call it only after they exist."""
        from core.labs.models import Bench

        by_sku = {bench.sku: bench for bench in Bench.objects.filter(deleted_at__isnull=True)}
        return Benches({key: by_sku[item["sku"]] for key, item in self.bench_specs.items() if item["sku"] in by_sku})

    def equipment(self, sku: str) -> Any:
        from core.labs.models import Equipment

        return Equipment.objects.filter(sku=sku, deleted_at__isnull=True).first()

    def computers(self) -> dict[str, Any]:
        """The test computer of each bench by bench key."""
        by_sku = {unit.sku: unit.bench for unit in self.units if unit.model == "workstation" and unit.bench}
        from core.labs.models import Equipment

        found = Equipment.objects.filter(sku__in=by_sku, deleted_at__isnull=True).select_related("computing_profile")
        return {by_sku[item.sku]: item for item in found}

    # Events -----------------------------------------------------------------------------------------------

    def events(self) -> list[Event]:
        at = self.calendar.at
        events = [
            # The exact day, weekend or not: a later run counts back from it to find the anchor.
            Event(moment(self.calendar.day(FIRST_DAY), 9), "rooms", self._rooms),
            Event(moment(self.calendar.day(FIRST_DAY), 10), "benches", self._benches),
            Event(moment(self.calendar.day(FIRST_DAY), 11), "equipment", lambda: self.register(self.initial_units)),
            Event(moment(self.calendar.day(FIRST_DAY), 14), "licenses", self._licenses),
            Event(at(-330, 9), "licenses", self._assign_licenses),
            *(
                Event(moment(self.calendar.day(item["expires_in_days"] + 1), 9), "licenses", self._expire(item["sku"]))
                for item in self.spec["licenses"]
                if item["expires_in_days"] is not None
            ),
        ]
        for spec in self.spec["services"]:
            for unit in self.units:
                if unit.model == spec["model"] and unit.sku not in spec.get("except", ()):
                    events += [self._service(spec, unit, day) for day in spec["days"]]
        events += [self._downtime(spec) for spec in self.spec["downtimes"]]
        lent: dict[str, int] = defaultdict(int)
        for spec in sorted(self.spec["loans"], key=lambda item: item["days"]):
            shelf = [unit for unit in self.units if unit.model == spec["model"] and unit.room == "store"]
            unit = shelf[lent[spec["model"]] % len(shelf)]
            lent[spec["model"]] += 1
            events += self._loan(spec, unit)
        return events

    def _rooms(self) -> bool:
        from core.labs.features.locations.public import create_building, create_room, generate_room_slots
        from core.labs.features.locations.rooms.geometry import validate_room_geometry
        from core.labs.models import Building, City, Country, Department, Group, LabProject, Room

        actor = self.people["adam"]
        if Room.objects.filter(sku=self.spec["rooms"][0]["sku"], deleted_at__isnull=True).exists():
            return False
        department, _ = Department.objects.get_or_create(
            name=self.spec["department"]["name"], defaults={"description": self.spec["department"]["description"]}
        )
        for name in self.spec["groups"]:
            Group.objects.get_or_create(name=name, defaults={"department": department})
        for item in self.spec["projects"]:
            LabProject.objects.get_or_create(
                code=item["code"], defaults={"project_name": item["name"], "active": True}
            )
        country, _ = Country.objects.get_or_create(
            code=self.spec["country"]["code"], defaults={"name": self.spec["country"]["name"]}
        )
        buildings = {}
        for item in self.spec["buildings"]:
            city, _ = City.objects.get_or_create(name=item["city"], country=country)
            building = Building.objects.filter(name=item["name"], city=city).first()
            buildings[item["key"]] = building or create_building(
                actor=actor,
                name=item["name"],
                city_id=city.pk,
                address=item["address"],
                timezone=item["timezone"],
                coordinates={"latitude": Decimal(item["latitude"]), "longitude": Decimal(item["longitude"])},
            )
        for item in self.spec["rooms"]:
            building = buildings[item["building"]]
            width, length = Decimal(item["width_m"]), Decimal(item["length_m"])
            room = create_room(
                actor=actor,
                sku=item["sku"],
                name=item["name"],
                building_id=building.pk,
                city_id=building.city_id,
                country_id=country.pk,
                department_id=department.pk,
                floor=item["floor"],
                width_m=width,
                length_m=length,
                usable_height_m=Decimal("3.0"),
                layout_rows=item["rows"],
                layout_columns=item["columns"],
                max_occupancy=item["max_occupancy"],
                power_capacity_w=item["power_capacity_w"],
                geometry=validate_room_geometry(_walls(int(width * 1000), int(length * 1000))),
            )
            generate_room_slots(room_id=room.pk, actor=actor)
            self._place_slots(room, item)
        return True

    def _place_slots(self, room: Any, spec: dict[str, Any]) -> None:
        """Stand the slots in rows on the floor plan, so the room is drawn to scale."""
        from core.labs.features.locations.rooms.application.services import place_room_slots
        from core.labs.models import RoomSlot

        step_x = Decimal(spec["width_m"]) * 1000 / spec["columns"]
        step_y = Decimal(spec["length_m"]) * 1000 / spec["rows"]
        slots = [
            {
                "slot_id": slot.pk,
                "x_mm": round(step_x * (slot.col_index + Decimal("0.5"))),
                "y_mm": round(step_y * (slot.row_index + Decimal("0.5"))),
                "width_mm": 1800,
                "depth_mm": 800,
                "orientation_degrees": 0,
            }
            for slot in RoomSlot.objects.filter(room=room)
        ]
        place_room_slots(room_id=room.pk, actor=self.people["adam"], slots=slots)

    def _benches(self) -> bool:
        from core.labs.features.benches.public import create_bench
        from core.labs.features.locations.public import create_station, create_station_type
        from core.labs.models import Bench, BenchGroup, BenchType, Group, RoomSlot, StationType

        if Bench.objects.filter(sku=self.spec["benches"][0]["sku"], deleted_at__isnull=True).exists():
            return False
        actor = self.people["adam"]
        types = {}
        for key, name in self.spec["station_types"].items():
            types[key] = StationType.objects.filter(name=name).first() or create_station_type(actor=actor, name=name)
        bench_types = {
            item["key"]: BenchType.objects.get_or_create(
                name=item["name"], defaults={"description": item["description"]}
            )[0]
            for item in self.spec["bench_types"]
        }
        slots = {
            item["key"]: list(RoomSlot.objects.filter(room=self.room(item["key"])).order_by("row_index", "col_index"))
            for item in self.spec["rooms"]
        }

        def station(room: str, sku: str, name: str, kind: str, height_mm: int) -> Any:
            slot = slots[room].pop(0)
            return create_station(
                actor=actor,
                sku=sku,
                name=name,
                type_id=types[kind].pk,
                room_id=slot.room_id,
                slot_id=slot.pk,
                width_mm=1800,
                depth_mm=800,
                height_mm=height_mm,
                orientation_degrees=0,
            )

        for item in self.spec["benches"]:
            place = station(item["room"], f"ST-{item['sku']}", f"Workbench for {item['sku']}", "workbench", 750)
            kind = bench_types[item["type"]]
            create_bench(
                actor=actor,
                sku=item["sku"],
                name=item["name"],
                type_id=kind.pk,
                bench_group_id=BenchGroup.objects.get_or_create(name=item["bench_group"])[0].pk,
                group_id=Group.objects.get(name=item["group"]).pk,
                setup_location_id=place.pk,
                description=kind.description,
            )
        for number in (1, 2):
            station("store", f"CAB-{number:02d}", f"Instrument cabinet {number}", "cabinet", 1950)
        return True

    # Equipment --------------------------------------------------------------------------------------------

    def register(self, units: list[Unit]) -> bool:
        """Create the units that do not exist yet and put each one where it belongs."""
        from core.labs.models import Equipment

        known = set(Equipment.objects.filter(sku__in=[unit.sku for unit in units]).values_list("sku", flat=True))
        new = [unit for unit in units if unit.sku not in known]
        for unit in new:
            self._register(unit)
        return bool(new)

    def _register(self, unit: Unit) -> None:
        from django.utils import timezone

        from core.labs.features.equipment.public import (
            CreateEquipmentInput,
            PlaceEquipmentInput,
            create_equipment,
            place_equipment,
        )

        spec = self.spec["models"][unit.model]
        name = spec["name"]
        fields: dict[str, Any] = {
            "sku": unit.sku,
            **self._references(spec),
            "serial_number": serial_number(unit),
            "warranty_until": timezone.localdate() + timedelta(days=365 * spec.get("warranty_years", 2)),
            "calibration_required": "calibrate_months" in spec,
            "calibration_interval_months": spec.get("calibrate_months"),
            **self._typed_fields(spec),
        }
        if unit.bench:
            name = f"{name} ({self.bench_specs[unit.bench]['sku']})"
        if spec["category"] == "computing":
            fields["computing"] = {"hostname": self._hostname(unit)}
        equipment = create_equipment(
            CreateEquipmentInput(fields=tuple({**fields, "name": name}.items())), actor=self.people["adam"]
        )
        target = (
            {"bench_id": self.benches[unit.bench].pk}
            if unit.bench
            else {"room_id": self.room(unit.room or "store").pk}
        )
        place_equipment(PlaceEquipmentInput(equipment_id=equipment.pk, **target), actor=self.people["adam"])
        if spec["category"] == "computing":
            self._report_profile(unit, equipment)

    @staticmethod
    def _references(spec: dict[str, Any]) -> dict[str, Any]:
        from core.labs.models import (
            EquipmentCategory,
            EquipmentKind,
            EquipmentManufacturer,
            EquipmentProductModel,
            EquipmentType,
        )

        category = EquipmentCategory.objects.get(key=spec["category"])
        kind, _ = EquipmentKind.objects.get_or_create(category=category, name=spec["kind"])
        kind_type, _ = EquipmentType.objects.get_or_create(kind=kind, name=spec["kind"])
        if spec["maker"] is None:
            return {"kind": kind, "type": kind_type}
        maker, _ = EquipmentManufacturer.objects.get_or_create(name=spec["maker"])
        maker.categories.add(category)
        product, _ = EquipmentProductModel.objects.get_or_create(
            manufacturer=maker, name=spec["model"], defaults={"equipment_type": kind_type}
        )
        return {"kind": kind, "type": kind_type, "manufacturer": maker, "product_model": product}

    @staticmethod
    def _typed_fields(spec: dict[str, Any]) -> dict[str, Any]:
        from core.labs.models.resource.equipment.display import DisplayResolution, DisplaySize

        fields = dict(spec.get("extra", {}))
        if "size" in fields:
            fields["size"], _ = DisplaySize.objects.get_or_create(size=fields["size"])
        if "resolution" in fields:
            fields["resolution"], _ = DisplayResolution.objects.get_or_create(resolution=fields["resolution"])
        return fields

    def _hostname(self, unit: Unit) -> str:
        return f"{self.bench_specs[unit.bench]['sku']}-PC" if unit.bench else f"FIELD-{unit.sku}"

    def _report_profile(self, unit: Unit, equipment: Any) -> None:
        """What the agent on the computer reports about it."""
        from core.labs.features.equipment.public import SyncComputingProfileInput, sync_computing_profile

        number = int(unit.sku.rsplit("-", 1)[1])
        disks = [("C:", 512, 38 + number * 3 % 25), ("D:", 2048, 96 if unit.bench == "ivi1" else 41 + number * 7 % 40)]
        sync_computing_profile(
            SyncComputingProfileInput(
                computing_id=equipment.pk,
                fields=(
                    ("ip_address", f"10.40.{12 if unit.bench else 30}.{20 + number}"),
                    ("os_name", "Windows 11 Enterprise 24H2"),
                    ("disk_usage", [_disk(name, size, percent) for name, size, percent in disks]),
                ),
            ),
            actor=None,
        )

    # Licenses ---------------------------------------------------------------------------------------------

    def _licenses(self) -> bool:
        from core.labs.features.licenses.public import CreateLicenseInput, create_license
        from core.labs.models import License
        from core.labs.models.resource.license.license import (
            LicenseCategory,
            LicenseProduct,
            LicenseType,
            LicenseVendor,
        )

        changed = False
        for item in self.spec["licenses"]:
            if License.objects.filter(sku=item["sku"]).exists():
                continue
            vendor, _ = LicenseVendor.objects.get_or_create(name=item["vendor"])
            product, _ = LicenseProduct.objects.get_or_create(name=item["product"], defaults={"vendor": vendor})
            days = item["expires_in_days"]
            create_license(
                CreateLicenseInput(
                    sku=item["sku"],
                    name=item["product"],
                    product_id=product.pk,
                    vendor_id=vendor.pk,
                    type_id=LicenseType.objects.get_or_create(name=item["type"])[0].pk,
                    category_id=LicenseCategory.objects.get_or_create(name=item["category"])[0].pk,
                    seats=item["seats"],
                    serial_number=f"DEMO-{item['sku'].removeprefix('LIC-')}",
                    expiry_date=None if days is None else moment(self.calendar.day(days), 23.75),
                ),
                actor=self.people["adam"],
            )
            changed = True
        return changed

    def _assign_licenses(self) -> bool:
        from core.labs.features.licenses.public import AssignLicenseInput, assign_license
        from core.labs.models import License

        computers = self.computers()
        changed = False
        for item in self.spec["licenses"]:
            record = License.objects.filter(sku=item["sku"], deleted_at__isnull=True).first()
            if record is None or record.equipment_assignments.exists():
                continue
            for bench in item["assign"]:
                if bench in computers:
                    assign_license(
                        AssignLicenseInput(equipment_id=computers[bench].pk, license_id=record.pk),
                        actor=self.people["adam"],
                    )
                    changed = True
        return changed

    def _expire(self, sku: str) -> Callable[[], bool]:
        """Mark a license expired on the morning after its last day, as the lab administrator would."""

        def run() -> bool:
            from django.utils import timezone

            from core.labs.features.licenses.public import ChangeLicenseStatusInput, change_license_status
            from core.labs.models import License
            from core.labs.models.resource.license.license import LicenseStatus

            record = License.objects.filter(sku=sku, deleted_at__isnull=True).first()
            # A license renewed by hand since then keeps its status.
            if record is None or record.expiry_date is None or record.expiry_date > timezone.now():
                return False
            if record.status_records.filter(status=LicenseStatus.EXPIRED).exists():
                return False
            change_license_status(
                ChangeLicenseStatusInput(license_id=record.pk, status=LicenseStatus.EXPIRED),
                actor=self.people["adam"],
            )
            return True

        return run

    # Upkeep -----------------------------------------------------------------------------------------------

    def _service(self, spec: dict[str, Any], unit: Unit, day: int) -> Event:
        from core.labs.features.maintenance.public import RecordServiceInput, ServiceRecordExists, record_service

        performed_at = self.calendar.at(day, 14)

        def run() -> bool:
            equipment = self.equipment(unit.sku)
            if equipment is None:
                return False
            try:
                record_service(
                    RecordServiceInput(
                        resource_type="equipment",
                        resource_id=equipment.pk,
                        kind=spec["kind"],
                        performed_at=performed_at,
                        result=spec["result"],
                        next_due_at=performed_at + timedelta(days=round(spec["due_months"] * 30.4)),
                        vendor=spec["vendor"],
                        certificate_no=(
                            f"DEMO-{unit.sku}-{performed_at:%y%m}" if spec["kind"] == "calibration" else ""
                        ),
                    ),
                    actor=self.people["sam"],
                )
            except ServiceRecordExists:
                return False
            return True

        # A certificate that came with a unit is filed once all first deliveries are registered.
        filed = performed_at if unit in self.initial_units else max(performed_at, self.calendar.at(-285, 14))
        return Event(filed + timedelta(hours=2), "service records", run)

    def _downtime(self, spec: dict[str, Any]) -> Event:
        from core.labs.features.downtime.public import ScheduleDowntimeInput, schedule_downtime
        from core.labs.models import ResourceDowntime

        starts_at = self.calendar.at(spec["days"], 7)

        def run() -> bool:
            bench = self.benches[spec["bench"]]
            if ResourceDowntime.objects.for_resource(bench).filter(starts_at=starts_at).exists():
                return False
            schedule_downtime(
                ScheduleDowntimeInput(
                    resource_type="bench",
                    resource_id=bench.pk,
                    condition=spec["condition"],
                    reason=spec["reason"],
                    starts_at=starts_at,
                    ends_at=starts_at + timedelta(days=spec["length_days"], hours=5),
                    notes=spec["notes"],
                    cancel_conflicting_bookings=True,
                ),
                actor=self.people["carol"],
            )
            return True

        return Event(starts_at, "downtime", run)

    def _loan(self, spec: dict[str, Any], unit: Unit) -> list[Event]:
        from core.labs.features.equipment.public import (
            LendEquipmentBatchInput,
            ReturnEquipmentInput,
            lend_equipment_batch,
            return_equipment,
        )
        from core.labs.models import EquipmentLoan

        borrower = self.people[spec["to"]]
        lent_at = self.calendar.at(spec["days"], 9.5)
        loans = EquipmentLoan.objects.filter(equipment__sku=unit.sku)

        def lend() -> bool:
            equipment = self.equipment(unit.sku)
            if equipment is None or loans.filter(handed_over_at=lent_at).exists():
                return False
            lend_equipment_batch(
                LendEquipmentBatchInput(
                    equipment_ids=(equipment.pk,),
                    due_at=self.calendar.at(spec["due"], 17),
                    borrower_id=borrower.pk,
                    purpose=spec["purpose"],
                ),
                actor=self.people["sam"],
            )
            return True

        def give_back() -> bool:
            loan = loans.filter(handed_over_at=lent_at, returned_at__isnull=True).first()
            if loan is None:
                return False
            return_equipment(
                ReturnEquipmentInput(
                    equipment_id=loan.equipment_id, condition="operational", room_id=self.room("store").pk
                ),
                actor=self.people["sam"],
            )
            return True

        events = [Event(lent_at, "loans", lend)]
        if "returned" in spec:
            events.append(Event(self.calendar.at(spec["returned"], 16), "loans", give_back))
        return events


def serial_number(unit: Unit) -> str:
    """A made-up serial number that is the same on every run."""
    from hashlib import sha256

    return f"{unit.sku[:3]}{sha256(unit.sku.encode()).hexdigest()[:8].upper()}"


def _disk(name: str, capacity_gb: int, percent: int) -> dict[str, Any]:
    used = round(capacity_gb * percent / 100)
    return {
        "name": name,
        "capacity_gb": capacity_gb,
        "used_gb": used,
        "free_gb": capacity_gb - used,
        "percent": percent,
    }


def _walls(width_mm: int, length_mm: int) -> dict[str, Any]:
    """Four walls with a door at the front and a window at the back."""
    corners = [[0, 0], [width_mm, 0], [width_mm, length_mm], [0, length_mm]]
    walls: list[dict[str, Any]] = [
        {"from": start, "to": end, "thickness_mm": 150, "openings": []}
        for start, end in zip(corners, corners[1:] + corners[:1], strict=True)
    ]
    walls[0]["openings"] = [{"kind": "window", "offset_mm": width_mm // 2 - 1200, "width_mm": 2400}]
    walls[2]["openings"] = [{"kind": "door", "offset_mm": 500, "width_mm": 1000}]
    return {"schema_version": 1, "walls": walls, "columns": []}
