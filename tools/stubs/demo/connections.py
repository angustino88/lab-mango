"""What is connected to what on the demo benches, and the setup templates that say what each kind of bench needs."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from tools.stubs.demo.inventory import Inventory, Unit
from tools.stubs.demo.people import People
from tools.stubs.demo.timeline import Calendar, Event, load

ECU_MODELS = ("radar_ecu", "power_ecu", "body_ecu")  # "ecu" in the story: the sample under test on that bench


class Connections:
    def __init__(self, calendar: Calendar, people: People, inventory: Inventory) -> None:
        self.calendar = calendar
        self.people = people
        self.inventory = inventory
        self.spec = load("connections")

    def events(self) -> list[Event]:
        # In the afternoon, after the last delivery of the fit-out is registered.
        first = self.spec["connected_days"]
        events = [
            Event(self.calendar.at(first, 15), "setup templates", self._template(spec))
            for spec in self.spec["templates"]
        ]
        for spec in self.spec["connections"]:
            for bench in spec["benches"]:
                events += self._connection(spec, self._unit(bench, spec, "from"), self._unit(bench, spec, "to"), first)
        return events

    def _unit(self, bench: str, spec: dict[str, Any], end: str) -> Unit:
        bench = spec.get(f"{end}_bench", bench)
        models = ECU_MODELS if spec[end] == "ecu" else (spec[end],)
        units = [unit for unit in self.inventory.units if unit.bench == bench and unit.model in models]
        return units[spec.get(f"{end}_unit", 1) - 1]

    def _template(self, spec: dict[str, Any]) -> Callable[[], bool]:
        def run() -> bool:
            from core.labs.features.benches.application.setup_templates import create_setup_template
            from core.labs.features.benches.public import update_bench
            from core.labs.models import BenchSetupTemplate, BenchType, EquipmentKind

            if BenchSetupTemplate.objects.filter(name=spec["name"]).exists():
                return False
            actor = self.people["adam"]
            positions = {line["model"]: index for index, line in enumerate(spec["lines"])}
            models = self.inventory.spec["models"]
            template = create_setup_template(
                actor=actor,
                name=spec["name"],
                description=spec["description"],
                bench_type_id=BenchType.objects.get(name=spec["bench_type"]).pk,
                items=[
                    {
                        "kind_id": EquipmentKind.objects.get(
                            category__key=models[line["model"]]["category"], name=models[line["model"]]["kind"]
                        ).pk,
                        "label": line["label"],
                        "quantity": line.get("quantity", 1),
                        "is_optional": line.get("optional", False),
                    }
                    for line in spec["lines"]
                ],
                connections=[
                    {
                        "source_position": positions[line["from"]],
                        "target_position": positions[line["to"]],
                        "connection_type": line["type"],
                        "is_optional": line.get("optional", False),
                    }
                    for line in spec["connections"]
                ],
            )
            for bench in spec["benches"]:
                update_bench(bench_id=self.inventory.benches[bench].pk, actor=actor, setup_template_id=template.pk)
            return True

        return run

    def _connection(self, spec: dict[str, Any], source: Unit, target: Unit, first_day: int) -> list[Event]:
        from core.labs.features.equipment.application.connections import (
            ConnectEquipmentInput,
            connect_equipment,
            disconnect_equipment,
        )
        from core.labs.models import EquipmentConnection

        connected_at = self.calendar.at(spec.get("days", first_day), 15.5)
        # Found by its start, so a connection that somebody ended or relabelled since is not made again.
        made = EquipmentConnection.objects.filter(
            source__sku=source.sku,
            target__sku=target.sku,
            connection_type=spec["type"],
            connected_at=connected_at,
        )

        def connect() -> bool:
            ends = self.inventory.equipment(source.sku), self.inventory.equipment(target.sku)
            if None in ends or made.exists():
                return False
            connect_equipment(
                ConnectEquipmentInput(
                    source_id=ends[0].pk,
                    target_id=ends[1].pk,
                    connection_type=spec["type"],
                    source_port=spec.get("from_port", ""),
                    target_port=spec.get("to_port", ""),
                    cable_label=f"{spec['label']}-{source.sku}" if "label" in spec else "",
                    note=spec.get("note", ""),
                ),
                actor=self.people["adam"],
            )
            return True

        def disconnect() -> bool:
            connection = made.filter(disconnected_at__isnull=True).first()
            if connection is None:
                return False
            disconnect_equipment(connection.pk, actor=self.people["carol"])
            return True

        events = [Event(connected_at, "connections", connect)]
        if "until_days" in spec:
            events.append(Event(self.calendar.at(spec["until_days"], 8), "connections", disconnect))
        return events
