"""PostgreSQL constraint, model invariant, API contract, authorization, and query-budget tests for dcim_topology."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from core.labs.features.dcim_topology.public import compute_dew_point_c
from core.labs.models import (
    AshraeClass,
    CablePathway,
    ContainmentZoneType,
    DcimContainmentZone,
    DcimInfrastructureNode,
    DcimLinkType,
    DcimNodeKind,
    DcimTopologyLink,
    PowerFeedBus,
    Room,
    RoomSlot,
    Station,
)
from tests.factories import UserFactory, grant_labs_role

pytestmark = pytest.mark.django_db


def _client(role: str | None) -> APIClient:
    user: Any = UserFactory()
    if role:
        grant_labs_role(user, role)
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.fixture
def room_with_stations():
    room = Room.objects.create(
        sku="DCIM-R-1",
        name="AI Compute Hall 1",
        layout_rows=2,
        layout_columns=4,
        width_m=Decimal("12.000"),
        length_m=Decimal("10.000"),
        power_capacity_w=80000,
        cooling_capacity_w=70000,
    )
    stations = []
    for col in range(3):
        slot = RoomSlot.objects.create(
            room=room,
            row_index=0,
            col_index=col,
            slot_code=f"R0C{col}",
            x_mm=2500 + col * 2400,
            y_mm=4200,
            width_mm=1200,
            depth_mm=1200,
        )
        station = Station.objects.create(
            sku=f"DCIM-RACK-{col + 1}",
            name=f"Compute Rack {col + 1}",
            room=room,
            slot=slot,
            rack_units=42,
            power_capacity_w=12000,
            power_reserved_w=4500,
        )
        stations.append(station)
    return room, stations


def test_postgres_constraints_enforce_unique_codes_and_link_invariants(room_with_stations):
    room, stations = room_with_stations
    node = DcimInfrastructureNode.objects.create(
        room=room,
        code="PDU-A1",
        name="Floor PDU A1",
        kind=DcimNodeKind.PDU,
        power_feed=PowerFeedBus.FEED_A,
        position_x_mm=800,
        position_y_mm=3000,
    )
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            DcimInfrastructureNode.objects.create(
                room=room,
                code="PDU-A1",
                name="Duplicate PDU",
                kind=DcimNodeKind.PDU,
                power_feed=PowerFeedBus.FEED_A,
                position_x_mm=900,
                position_y_mm=3000,
            )

    # Self-loop link blocked by PostgreSQL CheckConstraint.
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            DcimTopologyLink.objects.create(
                room=room,
                link_type=DcimLinkType.POWER,
                source_node=node,
                target_node=node,
            )

    # Both source_node and source_station set blocked by PostgreSQL CheckConstraint.
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            DcimTopologyLink.objects.create(
                room=room,
                link_type=DcimLinkType.POWER,
                source_node=node,
                source_station=stations[0],
                target_station=stations[1],
            )

    # Containment zone temp max <= min blocked by PostgreSQL CheckConstraint.
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            DcimContainmentZone.objects.create(
                room=room,
                code="BAD-Z",
                name="Invalid Temp Range",
                zone_type=ContainmentZoneType.COLD_AISLE,
                ashrae_class=AshraeClass.RECOMMENDED,
                x_mm=4000,
                y_mm=4000,
                width_mm=3000,
                depth_mm=1200,
                target_temp_min_c=Decimal("28.00"),
                target_temp_max_c=Decimal("24.00"),
            )


def test_bootstrap_idempotency_and_power_thermal_summaries(room_with_stations):
    room, stations = room_with_stations
    coord = _client("coord")
    member = _client("member")
    no_role = _client(None)

    # Member can read empty topology; cannot edit or bootstrap.
    assert no_role.get(f"/api/labs/rooms/{room.pk}/dcim-topology").status_code == 403
    empty = member.get(f"/api/labs/rooms/{room.pk}/dcim-topology")
    assert empty.status_code == 200
    assert empty.json()["data"]["can_edit"] is False
    assert empty.json()["data"]["nodes"] == []
    assert (
        member.post(
            f"/api/labs/rooms/{room.pk}/dcim-topology/actions/bootstrap",
            {"is_replace": False},
            format="json",
        ).status_code
        == 403
    )

    # Coordinator bootstraps 2N topology.
    first = coord.post(
        f"/api/labs/rooms/{room.pk}/dcim-topology/actions/bootstrap",
        {"is_replace": False},
        format="json",
    )
    assert first.status_code == 200, first.json()
    payload = first.json()["data"]
    assert payload["can_edit"] is True
    assert len(payload["nodes"]) == 10
    assert len(payload["containment_zones"]) == 2
    assert len(payload["links"]) >= 6 + len(stations) * 3
    assert payload["power_summary"]["it_load_w"] == pytest.approx(13500.0)
    assert payload["power_summary"]["redundant_station_count"] == 3
    assert payload["power_summary"]["estimated_pue"] is not None
    assert payload["thermal_summary"]["cooling_capacity_w"] > 0

    # Running bootstrap again with is_replace=False is idempotent (preserves existing IDs).
    first_node_ids = [n["id"] for n in payload["nodes"]]
    second = coord.post(
        f"/api/labs/rooms/{room.pk}/dcim-topology/actions/bootstrap",
        {"is_replace": False},
        format="json",
    )
    assert second.status_code == 200
    assert [n["id"] for n in second.json()["data"]["nodes"]] == first_node_ids

    # ETag conditional GET returns 304.
    read = coord.get(f"/api/labs/rooms/{room.pk}/dcim-topology")
    assert read.status_code == 200
    etag = read["ETag"]
    cached = coord.get(f"/api/labs/rooms/{room.pk}/dcim-topology", HTTP_IF_NONE_MATCH=etag)
    assert cached.status_code == 304


def test_crud_nodes_links_zones_and_cross_room_validation(room_with_stations):
    room, stations = room_with_stations
    other_room = Room.objects.create(sku="DCIM-R-2", name="Other Room")
    other_station = Station.objects.create(sku="DCIM-OTHER-S", name="Other Station", room=other_room)
    coord = _client("coord")

    # Create node.
    node_resp = coord.post(
        f"/api/labs/rooms/{room.pk}/dcim-nodes",
        {
            "code": "pdu-custom",
            "name": "Custom PDU",
            "kind": DcimNodeKind.PDU,
            "power_feed": PowerFeedBus.FEED_A,
            "position_x_mm": 1200,
            "position_y_mm": 1800,
            "rated_power_w": 30000,
            "is_redundant": True,
        },
        format="json",
    )
    assert node_resp.status_code == 201, node_resp.json()
    node = node_resp.json()["data"]
    assert node["code"] == "PDU-CUSTOM"
    assert node["kind"] == {"value": "pdu", "label": "Floor PDU"}
    assert node["power_feed"] == {"value": "feed_a", "label": "Feed A"}

    # Duplicate code returns 409 conflict.
    dup = coord.post(
        f"/api/labs/rooms/{room.pk}/dcim-nodes",
        {"code": "PDU-CUSTOM", "name": "Dup", "kind": DcimNodeKind.PDU},
        format="json",
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "duplicate_node_code"

    # Update node.
    patched = coord.patch(
        f"/api/labs/dcim-nodes/{node['id']}",
        {"rated_power_w": 45000, "position_x_mm": 1500},
        format="json",
    )
    assert patched.status_code == 200
    assert patched.json()["data"]["rated_power_w"] == 45000

    # Cross-room target rejected with 422.
    bad_link = coord.post(
        f"/api/labs/rooms/{room.pk}/dcim-links",
        {
            "link_type": DcimLinkType.POWER,
            "power_feed": PowerFeedBus.FEED_A,
            "source_node_id": node["id"],
            "target_station_id": other_station.pk,
        },
        format="json",
    )
    assert bad_link.status_code == 422

    # Valid link to station in same room creates SPOF summary entry.
    link_resp = coord.post(
        f"/api/labs/rooms/{room.pk}/dcim-links",
        {
            "label": "CKT-A1",
            "link_type": DcimLinkType.POWER,
            "power_feed": PowerFeedBus.FEED_A,
            "pathway": CablePathway.OVERHEAD,
            "source_node_id": node["id"],
            "target_station_id": stations[0].pk,
            "rated_capacity_w": 12000,
            "waypoints_mm": [[1500, 1800, 2600], [2500, 4200, 2600]],
        },
        format="json",
    )
    assert link_resp.status_code == 201, link_resp.json()
    link = link_resp.json()["data"]
    assert link["waypoints_mm"] == [[1500, 1800, 2600], [2500, 4200, 2600]]

    topo = coord.get(f"/api/labs/rooms/{room.pk}/dcim-topology").json()["data"]
    assert topo["power_summary"]["spof_station_ids"] == [stations[0].pk]
    assert topo["power_summary"]["unfed_station_count"] == 2

    # Containment zone create, patch, delete.
    zone_resp = coord.post(
        f"/api/labs/rooms/{room.pk}/dcim-containment-zones",
        {
            "code": "cac-west",
            "name": "West Cold Aisle",
            "zone_type": ContainmentZoneType.COLD_AISLE,
            "ashrae_class": AshraeClass.H1,
            "x_mm": 4000,
            "y_mm": 4200,
            "width_mm": 5000,
            "depth_mm": 1400,
            "target_temp_min_c": "18.00",
            "target_temp_max_c": "22.00",
            "is_enclosed": True,
        },
        format="json",
    )
    assert zone_resp.status_code == 201, zone_resp.json()
    zone_id = zone_resp.json()["data"]["id"]
    assert (
        coord.patch(
            f"/api/labs/dcim-containment-zones/{zone_id}",
            {"is_enclosed": False},
            format="json",
        ).status_code
        == 200
    )
    assert coord.delete(f"/api/labs/dcim-containment-zones/{zone_id}").status_code == 204
    assert coord.delete(f"/api/labs/dcim-links/{link['id']}").status_code == 204
    assert coord.delete(f"/api/labs/dcim-nodes/{node['id']}").status_code == 204
    # Repeating DELETE returns 404 (HTTP-5).
    assert coord.delete(f"/api/labs/dcim-nodes/{node['id']}").status_code == 404


def test_topology_read_query_budget_is_bounded(room_with_stations, django_assert_max_num_queries):
    room, _ = room_with_stations
    coord = _client("coord")
    assert (
        coord.post(
            f"/api/labs/rooms/{room.pk}/dcim-topology/actions/bootstrap",
            {"is_replace": False},
            format="json",
        ).status_code
        == 200
    )
    with django_assert_max_num_queries(14):
        response = coord.get(f"/api/labs/rooms/{room.pk}/dcim-topology")
    assert response.status_code == 200


def test_dew_point_approximation_matches_ashrae_reference():
    # At 25 °C and 50% RH, dew point is ~13.86 °C (within ASHRAE recommended -9..15 °C).
    dp = compute_dew_point_c(25.0, 50.0)
    assert 13.5 <= dp <= 14.2
    # At 25 °C and 20% RH, dew point is ~0.5 °C.
    assert -1.0 <= compute_dew_point_c(25.0, 20.0) <= 1.5
    # Soft-deleted room hidden as 404.
    room = Room.objects.create(sku="DCIM-DEL", name="Deleted Room", deleted_at=timezone.now())
    assert _client("coord").get(f"/api/labs/rooms/{room.pk}/dcim-topology").status_code == 404


def _summaries(room_with_stations, *, live_w, facility_power_w):
    from types import SimpleNamespace

    from core.labs.features.dcim_topology.queries import _compute_summaries

    room, stations = room_with_stations
    rows = [{"id": station.pk, "slot_id": station.slot_id, "power_reserved_w": 4500} for station in stations]
    conditions = {
        station.pk: SimpleNamespace(power_w=watts, temperature_c=None, humidity_percent=None)
        for station, watts in zip(stations, live_w)
        if watts is not None
    }
    power, _thermal = _compute_summaries(
        room=room,
        nodes=[],
        links=[],
        stations=rows,
        installed_totals={},
        station_conditions=conditions,
        facility_power_w=facility_power_w,
    )
    return power


def test_pue_is_measured_only_when_the_feed_and_every_station_are_metered(room_with_stations):
    measured = _summaries(room_with_stations, live_w=[3000, 3000, 4000], facility_power_w=14000.0)
    assert (measured["pue_basis"], measured["measured_pue"], measured["metered_station_count"]) == ("measured", 1.4, 3)
    assert measured["estimated_pue"] is not None

    # One station without a reading: its load is an allocation, so the ratio would be a guess.
    partial = _summaries(room_with_stations, live_w=[3000, 3000, None], facility_power_w=14000.0)
    assert (partial["pue_basis"], partial["measured_pue"], partial["metered_station_count"]) == ("estimated", None, 2)

    # No feed meter, or a feed reading below the IT load (meters on different circuits): estimated.
    no_feed = _summaries(room_with_stations, live_w=[3000, 3000, 4000], facility_power_w=None)
    assert (no_feed["pue_basis"], no_feed["facility_power_w"]) == ("estimated", None)
    inconsistent = _summaries(room_with_stations, live_w=[3000, 3000, 4000], facility_power_w=9000.0)
    assert inconsistent["measured_pue"] is None


def test_close_coupled_coolers_count_toward_room_cooling(room_with_stations):
    room, _ = room_with_stations
    for code, kind, cooling_w in (
        ("CRAH-01", DcimNodeKind.CRAH, 40000),
        ("IRC-01", DcimNodeKind.IN_ROW_COOLER, 25000),
        ("RDHX-01", DcimNodeKind.REAR_DOOR_HEAT_EXCHANGER, 20000),
        ("FIRE-01", DcimNodeKind.FIRE_PANEL, None),
    ):
        DcimInfrastructureNode.objects.create(
            room=room, code=code, name=code, kind=kind, rated_cooling_w=cooling_w, position_x_mm=600, position_y_mm=600
        )
    payload = _client("member").get(f"/api/labs/rooms/{room.pk}/dcim-topology").json()["data"]
    assert payload["thermal_summary"]["cooling_capacity_w"] == 85000
