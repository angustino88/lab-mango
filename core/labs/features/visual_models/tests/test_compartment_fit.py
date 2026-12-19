"""A compartment must physically hold what a user places in it: nothing of the model is drawn inside it."""

import json
import struct

import pytest

from core.labs.features.visual_models.reference_models import REFERENCE_MODELS, build_reference_asset

MODELS = {model.key: model for model in REFERENCE_MODELS}
# Geometry touching a compartment's walls, floor or ceiling is allowed: mats, rails, the shelf itself.
SIDE_MARGIN_M, FLOOR_MARGIN_M, TOP_MARGIN_M = 0.006, 0.004, 0.004
FLOAT, UINT16, UINT32 = 5126, 5123, 5125


def _rotate(q, v):
    x, y, z, w = q
    tx, ty, tz = 2 * (y * v[2] - z * v[1]), 2 * (z * v[0] - x * v[2]), 2 * (x * v[1] - y * v[0])
    return (
        v[0] + w * tx + y * tz - z * ty,
        v[1] + w * ty + z * tx - x * tz,
        v[2] + w * tz + x * ty - y * tx,
    )


def _world_vertices_and_nodes(content: bytes):
    """Every vertex in model space (closed state), and each node's (rotation, translation) to model space."""
    length = struct.unpack_from("<I", content, 12)[0]
    gltf = json.loads(content[20 : 20 + length])
    blob = content[20 + length + 8 :]
    vertices, nodes = [], {}

    def positions(index):
        accessor = gltf["accessors"][index]
        assert accessor["componentType"] == FLOAT
        view = gltf["bufferViews"][accessor["bufferView"]]
        start = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
        return struct.iter_unpack("<3f", blob[start : start + 12 * accessor["count"]])

    def walk(index, parent_q, parent_t):
        node = gltf["nodes"][index]
        q = node.get("rotation", [0.0, 0.0, 0.0, 1.0])
        # Compose parent * local: rotation then translation.
        px, py, pz, pw = parent_q
        lx, ly, lz, lw = q
        world_q = (
            pw * lx + px * lw + py * lz - pz * ly,
            pw * ly - px * lz + py * lw + pz * lx,
            pw * lz + px * ly - py * lx + pz * lw,
            pw * lw - px * lx - py * ly - pz * lz,
        )
        offset = _rotate(parent_q, node.get("translation", [0.0, 0.0, 0.0]))
        world_t = tuple(parent_t[k] + offset[k] for k in range(3))
        nodes[node.get("name", str(index))] = (world_q, world_t)
        if "mesh" in node:
            for primitive in gltf["meshes"][node["mesh"]]["primitives"]:
                for p in positions(primitive["attributes"]["POSITION"]):
                    r = _rotate(world_q, p)
                    vertices.append(tuple(r[k] + world_t[k] for k in range(3)))
        for child in node.get("children", []):
            walk(child, world_q, world_t)

    for root in gltf["scenes"][gltf.get("scene", 0)]["nodes"]:
        walk(root, (0.0, 0.0, 0.0, 1.0), (0.0, 0.0, 0.0))
    return vertices, nodes


def _interior(compartment, nodes):
    """The compartment's inside, less the margins, as a model-space box (its node is unrotated at rest)."""
    ox, oy, oz = compartment["surface_origin_m"]
    if compartment["attach_to_node"]:
        _, (tx, ty, tz) = nodes[compartment["attach_to_node"]]
        ox, oy, oz = ox + tx, oy + ty, oz + tz
    half_w, half_d = compartment["width_mm"] / 2000, compartment["depth_mm"] / 2000
    low = (ox - half_w + SIDE_MARGIN_M, oy + FLOOR_MARGIN_M, oz - half_d + SIDE_MARGIN_M)
    high = (
        ox + half_w - SIDE_MARGIN_M,
        oy + compartment["height_mm"] / 1000 - TOP_MARGIN_M,
        oz + half_d - SIDE_MARGIN_M,
    )
    return low, high


@pytest.mark.parametrize(
    "key",
    [
        "battery-test-cabinet",
        "electronics-dry-cabinet",
        "hil-test-rack",
        "lithium-battery-safe-cabinet",
        "smd-reel-tower",
        "wall-mount-rack-9u",
        "lab-workbench",
        "device-charging-locker",
        "esd-stackable-tote",
        "thermal-chamber",
        "fume-hood",
    ],
)
def test_no_model_geometry_inside_a_compartment(key):
    content, spec = build_reference_asset(MODELS[key])
    vertices, nodes = _world_vertices_and_nodes(content)
    for compartment in spec["compartments"]:
        low, high = _interior(compartment, nodes)
        inside = [v for v in vertices if all(low[k] < v[k] < high[k] for k in range(3))]
        assert inside == [], f"{key}:{compartment['id']} has {len(inside)} model vertices inside it"


def test_embedded_test_rack_bottom_bay_stops_under_the_closed_lower_tray():
    content, spec = build_reference_asset(MODELS["embedded-test-rack"])
    _, nodes = _world_vertices_and_nodes(content)
    bay = next(item for item in spec["compartments"] if item["id"] == "bay_base")
    _, (_, tray_y, _) = nodes["tray_lower"]
    assert bay["surface_origin_m"][1] + bay["height_mm"] / 1000 <= tray_y


def test_hil_rack_cabling_space_is_no_compartment_but_its_door_still_opens():
    _, spec = build_reference_asset(MODELS["hil-test-rack"])
    assert [item["id"] for item in spec["compartments"]] == ["tray_dut"]
    door = next(item for item in spec["actuators"] if item["node"] == "door_rear")
    assert door["kind"] == "hinge" and door["covers_compartments"] == []


def test_wall_mount_rack_bay_is_the_opening_between_its_rails():
    content, spec = build_reference_asset(MODELS["wall-mount-rack-9u"])
    (bay,) = spec["compartments"]
    length = struct.unpack_from("<I", content, 12)[0]
    gltf, blob = json.loads(content[20 : 20 + length]), content[20 + length + 8 :]
    rail = next(index for index, material in enumerate(gltf["materials"]) if material["name"] == "rail")
    primitive = next(p for p in gltf["meshes"][0]["primitives"] if p["material"] == rail)
    accessor = gltf["accessors"][primitive["attributes"]["POSITION"]]
    start = gltf["bufferViews"][accessor["bufferView"]].get("byteOffset", 0) + accessor.get("byteOffset", 0)
    xs = [x for x, _, _ in struct.iter_unpack("<3f", blob[start : start + 12 * accessor["count"]])]
    inner_face = min(abs(x) for x in xs)
    assert inner_face > 0.2  # the rails stand at the sides, not across the middle
    assert bay["width_mm"] / 2000 <= inner_face
