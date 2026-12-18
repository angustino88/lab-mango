"""Validation, GLB extraction, and schematic fallbacks for interactive 3D storage specs.

A ``storage_spec`` describes the compartments (drawers, shelves, lockers, trays) and moving parts
(slide drawers, hinged doors) of a 3D storage asset in the asset's own local metre coordinates.

Version 2 adds, and version 1 refuses:
- ``detach`` actuators: a part that lifts away along an axis (a rack side panel), with ``travel_m``;
- ``snap_deg`` on hinges: angles the part may rest at besides closed and ``open_angle_deg``;
- ``requires`` on any actuator: actuators that must be open first (a KVM screen needs its drawer out);
- ``linked`` on an actuator with ``requires``: it also opens as soon as they are all open (a monitor that stands
  up as its carriage slides out, and folds flat when it slides back in);
- ``group`` on an actuator: actuators with the same group open and close together (both monitor carriages);
- ``exclusive: false`` on a slide: it may stay out while other drawers open, and opening it closes none (a
  keyboard tray or monitor carriage; by default one drawer is out at a time, as a tip-over interlock);
- models with moving parts and no compartments (a laptop lid), and hinges that cover no compartment.
Any version may give a compartment ``holds``: the one equipment category it carries (a monitor carriage holds
"Display"). Such a compartment is listed only once a device of that category is there, and takes nothing else.
Any version may also give a compartment ``mount_model``: the built-in model key a device there is drawn as (a
monitor on a carriage hangs with no stand, drawn as "vesa-monitor").
Kept free of Django/DRF imports so models, visual_models, and equipment geometry share one source.
"""

from __future__ import annotations

import json
import math
import re
import struct
from collections.abc import Mapping
from typing import Any, TypeGuard

STORAGE_SPEC_SCHEMA_VERSION = 1
STORAGE_SPEC_SCHEMA_VERSIONS = frozenset({1, 2})
COMPARTMENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
REFERENCE_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
COMPARTMENT_KINDS = frozenset({"drawer", "shelf", "locker", "tray"})
ACTUATOR_KINDS = frozenset({"slide", "hinge"})
ACTUATOR_KINDS_V2 = ACTUATOR_KINDS | {"detach"}
MAX_SNAP_ANGLES = 4
AXES = frozenset({"x", "y", "z"})
MAX_COMPARTMENTS = 32
MAX_ACTUATORS = 32

DEFAULT_CABINET_SIZE_MM = (1000, 1800, 500)
DEFAULT_SHELF_SIZE_MM = (1200, 1800, 500)


class InvalidStorageSpec(ValueError):
    """Raised when a visual model's storage_spec payload violates the v1 schema."""


def _is_finite_number(value: Any) -> TypeGuard[int | float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_int(value: Any) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_storage_spec(spec: Any, *, known_nodes: set[str] | None = None) -> dict[str, Any]:
    """Validate and return a normalized ``storage_spec`` dict (empty ``{}`` means non-storage)."""
    if spec is None or spec == {}:
        return {}
    if not isinstance(spec, Mapping):
        raise InvalidStorageSpec("storage_spec must be an object.")
    version = spec.get("schema_version")
    if version not in STORAGE_SPEC_SCHEMA_VERSIONS or isinstance(version, bool):
        raise InvalidStorageSpec("storage_spec.schema_version must be 1 or 2.")
    v2 = version == 2

    raw_compartments = spec.get("compartments", [] if v2 else None)
    raw_actuators = spec.get("actuators", [])
    if not isinstance(raw_compartments, list) or (not raw_compartments and not v2):
        raise InvalidStorageSpec("storage_spec.compartments must be a non-empty list.")
    if v2 and not raw_compartments and not raw_actuators:
        raise InvalidStorageSpec("storage_spec needs compartments or actuators.")
    if len(raw_compartments) > MAX_COMPARTMENTS:
        raise InvalidStorageSpec(f"storage_spec supports at most {MAX_COMPARTMENTS} compartments.")
    if not isinstance(raw_actuators, list) or len(raw_actuators) > MAX_ACTUATORS:
        raise InvalidStorageSpec(f"storage_spec.actuators must be a list of at most {MAX_ACTUATORS} entries.")

    compartments: list[dict[str, Any]] = []
    compartment_ids: set[str] = set()
    for index, raw in enumerate(raw_compartments):
        if not isinstance(raw, Mapping):
            raise InvalidStorageSpec(f"compartments[{index}] must be an object.")
        cid = raw.get("id")
        if not isinstance(cid, str) or not COMPARTMENT_ID_RE.match(cid):
            raise InvalidStorageSpec(f"compartments[{index}].id must match {COMPARTMENT_ID_RE.pattern}.")
        if cid in compartment_ids:
            raise InvalidStorageSpec(f"Duplicate compartment id '{cid}'.")
        compartment_ids.add(cid)

        label = raw.get("label")
        if not isinstance(label, str) or not label.strip() or len(label.strip()) > 80:
            raise InvalidStorageSpec(f"compartments[{index}].label must be 1..80 characters.")
        kind = raw.get("kind")
        if kind not in COMPARTMENT_KINDS:
            raise InvalidStorageSpec(f"compartments[{index}].kind must be one of {sorted(COMPARTMENT_KINDS)}.")

        width_mm = raw.get("width_mm")
        depth_mm = raw.get("depth_mm")
        height_mm = raw.get("height_mm")
        if not (_is_int(width_mm) and 50 <= width_mm <= 10000):
            raise InvalidStorageSpec(f"compartments[{index}].width_mm must be 50..10000.")
        if not (_is_int(depth_mm) and 50 <= depth_mm <= 10000):
            raise InvalidStorageSpec(f"compartments[{index}].depth_mm must be 50..10000.")
        if not (_is_int(height_mm) and 20 <= height_mm <= 10000):
            raise InvalidStorageSpec(f"compartments[{index}].height_mm must be 20..10000.")

        attach_to_node = raw.get("attach_to_node")
        if attach_to_node is not None:
            if not isinstance(attach_to_node, str) or not attach_to_node.strip():
                raise InvalidStorageSpec(f"compartments[{index}].attach_to_node must be a non-empty string or null.")
            if known_nodes is not None and attach_to_node not in known_nodes:
                raise InvalidStorageSpec(f"compartments[{index}].attach_to_node '{attach_to_node}' not in GLB nodes.")

        origin = raw.get("surface_origin_m")
        if not (isinstance(origin, (list, tuple)) and len(origin) == 3 and all(_is_finite_number(v) for v in origin)):
            raise InvalidStorageSpec(f"compartments[{index}].surface_origin_m must be 3 finite numbers.")

        holds = raw.get("holds")
        if holds is not None and not (isinstance(holds, str) and holds.strip() and len(holds.strip()) <= 80):
            raise InvalidStorageSpec(f"compartments[{index}].holds must be a category name of 1..80 characters.")
        mount_model = raw.get("mount_model")
        if mount_model is not None and not (isinstance(mount_model, str) and REFERENCE_KEY_RE.match(mount_model)):
            raise InvalidStorageSpec(f"compartments[{index}].mount_model must be a built-in model key.")

        raw_doors = raw.get("door_nodes", [])
        if not isinstance(raw_doors, list) or not all(isinstance(n, str) and n.strip() for n in raw_doors):
            raise InvalidStorageSpec(f"compartments[{index}].door_nodes must be a list of node names.")

        compartments.append(
            {
                "id": cid,
                "label": label.strip(),
                "kind": kind,
                "width_mm": width_mm,
                "depth_mm": depth_mm,
                "height_mm": height_mm,
                "attach_to_node": attach_to_node,
                "surface_origin_m": [round(float(v), 6) for v in origin],
                "door_nodes": list(raw_doors),
                **({"holds": holds.strip()} if holds is not None else {}),
                **({"mount_model": mount_model} if mount_model is not None else {}),
            }
        )

    actuators: list[dict[str, Any]] = []
    actuator_nodes: dict[str, str] = {}
    for index, raw in enumerate(raw_actuators):
        if not isinstance(raw, Mapping):
            raise InvalidStorageSpec(f"actuators[{index}] must be an object.")
        node = raw.get("node")
        if not isinstance(node, str) or not node.strip():
            raise InvalidStorageSpec(f"actuators[{index}].node must be a non-empty string.")
        if node in actuator_nodes:
            raise InvalidStorageSpec(f"Duplicate actuator node '{node}'.")
        if known_nodes is not None and node not in known_nodes:
            raise InvalidStorageSpec(f"actuators[{index}].node '{node}' not in GLB nodes.")

        kind = raw.get("kind")
        kinds = ACTUATOR_KINDS_V2 if v2 else ACTUATOR_KINDS
        if kind not in kinds:
            raise InvalidStorageSpec(f"actuators[{index}].kind must be one of {sorted(kinds)}.")
        axis = raw.get("axis")
        if axis not in AXES:
            raise InvalidStorageSpec(f"actuators[{index}].axis must be x, y, or z.")
        extra: dict[str, Any] = {}
        if v2:
            requires = raw.get("requires", [])
            if not isinstance(requires, list) or not all(isinstance(n, str) and n.strip() for n in requires):
                raise InvalidStorageSpec(f"actuators[{index}].requires must be a list of actuator nodes.")
            if node in requires:
                raise InvalidStorageSpec(f"actuators[{index}] cannot require itself.")
            extra["requires"] = list(requires)
            if "linked" in raw:
                if not isinstance(raw["linked"], bool) or (raw["linked"] and not requires):
                    raise InvalidStorageSpec(f"actuators[{index}].linked must be a boolean, true only with requires.")
                if raw["linked"]:
                    extra["linked"] = True
            if "group" in raw:
                group = raw["group"]
                if not isinstance(group, str) or not COMPARTMENT_ID_RE.match(group):
                    raise InvalidStorageSpec(f"actuators[{index}].group must be a short lowercase name.")
                extra["group"] = group
            if "exclusive" in raw:
                if not isinstance(raw["exclusive"], bool) or kind != "slide":
                    raise InvalidStorageSpec(f"actuators[{index}].exclusive must be a boolean, on a slide.")
                if not raw["exclusive"]:
                    extra["exclusive"] = False
        elif any(key in raw for key in ("requires", "snap_deg", "linked", "group", "exclusive")):
            raise InvalidStorageSpec(
                f"actuators[{index}]: requires, linked, group, exclusive and snap_deg need schema_version 2."
            )

        actuator_nodes[node] = kind
        if kind == "detach":
            travel_m = raw.get("travel_m")
            if not _is_finite_number(travel_m) or travel_m == 0 or abs(float(travel_m)) > 2.0:
                raise InvalidStorageSpec(f"actuators[{index}].travel_m must be non-zero within [-2, 2].")
            actuators.append(
                {"node": node, "kind": "detach", "axis": axis, "travel_m": round(float(travel_m), 6), **extra}
            )
        elif kind == "slide":
            travel_m = raw.get("travel_m")
            if not _is_finite_number(travel_m) or travel_m == 0 or abs(float(travel_m)) > 2.0:
                raise InvalidStorageSpec(f"actuators[{index}].travel_m must be non-zero within [-2, 2].")
            comp_id = raw.get("compartment_id")
            if comp_id is not None and comp_id not in compartment_ids:
                raise InvalidStorageSpec(f"actuators[{index}].compartment_id '{comp_id}' is unknown.")
            actuators.append(
                {
                    "node": node,
                    "kind": "slide",
                    "axis": axis,
                    "travel_m": round(float(travel_m), 6),
                    "compartment_id": comp_id,
                    **extra,
                }
            )
        else:
            open_angle_deg = raw.get("open_angle_deg")
            if not _is_finite_number(open_angle_deg) or open_angle_deg == 0 or abs(float(open_angle_deg)) > 180.0:
                raise InvalidStorageSpec(f"actuators[{index}].open_angle_deg must be non-zero within [-180, 180].")
            covers = raw.get("covers_compartments", [])
            if not isinstance(covers, list) or not all(isinstance(c, str) and c in compartment_ids for c in covers):
                raise InvalidStorageSpec(
                    f"actuators[{index}].covers_compartments must reference known compartment IDs."
                )
            if v2 and "snap_deg" in raw:
                snaps = raw["snap_deg"]
                if (
                    not isinstance(snaps, list)
                    or not 1 <= len(snaps) <= MAX_SNAP_ANGLES
                    or not all(_is_finite_number(a) and a != 0 and abs(float(a)) <= 180.0 for a in snaps)
                ):
                    raise InvalidStorageSpec(
                        f"actuators[{index}].snap_deg must be 1..{MAX_SNAP_ANGLES} non-zero angles within [-180, 180]."
                    )
                if any((float(a) > 0) != (float(open_angle_deg) > 0) for a in snaps):
                    raise InvalidStorageSpec(f"actuators[{index}].snap_deg must turn the same way as open_angle_deg.")
                extra["snap_deg"] = sorted({round(float(a), 4) for a in snaps}, key=abs)
            actuators.append(
                {
                    "node": node,
                    "kind": "hinge",
                    "axis": axis,
                    "open_angle_deg": round(float(open_angle_deg), 4),
                    "covers_compartments": list(covers),
                    **extra,
                }
            )

    for actuator in actuators:
        for needed in actuator.get("requires", []):
            if needed not in actuator_nodes:
                raise InvalidStorageSpec(f"Actuator '{actuator['node']}' requires unknown actuator '{needed}'.")

    for comp in compartments:
        for door_node in comp["door_nodes"]:
            if actuator_nodes.get(door_node) != "hinge":
                raise InvalidStorageSpec(f"Compartment '{comp['id']}' references non-hinge door_node '{door_node}'.")
        if comp["attach_to_node"] is not None and comp["attach_to_node"] not in actuator_nodes:
            if known_nodes is None or comp["attach_to_node"] not in known_nodes:
                raise InvalidStorageSpec(
                    f"Compartment '{comp['id']}' attach_to_node '{comp['attach_to_node']}' is not a known actuator."
                )

    return {
        "schema_version": version,
        "compartments": compartments,
        "actuators": actuators,
    }


def extract_storage_spec_from_glb(content: bytes) -> dict[str, Any]:
    """Read and validate ``asset.extras.labmango_storage`` from a GLB v2 payload, or return ``{}``."""
    if len(content) < 20:
        return {}
    magic, version, length = struct.unpack_from("<4sII", content)
    if magic != b"glTF" or version != 2 or length != len(content):
        return {}
    chunk_length, chunk_type = struct.unpack_from("<II", content, 12)
    if chunk_type != 0x4E4F534A or chunk_length % 4 or 20 + chunk_length > length:
        return {}
    data = json.loads(content[20 : 20 + chunk_length])
    extras = data.get("asset", {}).get("extras")
    if not isinstance(extras, Mapping):
        return {}
    raw_spec = extras.get("labmango_storage")
    if not raw_spec:
        return {}
    node_names = {
        node["name"]
        for node in data.get("nodes", [])
        if isinstance(node, Mapping) and isinstance(node.get("name"), str)
    }
    return validate_storage_spec(raw_spec, known_nodes=node_names)


def fallback_storage_spec(
    *,
    width_mm: int | None,
    depth_mm: int | None,
    height_mm: int | None,
    shelf_levels: int = 4,
) -> dict[str, Any]:
    """Schematic 4-shelf fallback when a storage station has no visual model with a ``storage_spec``."""
    w = width_mm if width_mm and 100 <= width_mm <= 10000 else DEFAULT_SHELF_SIZE_MM[0]
    h = height_mm if height_mm and 200 <= height_mm <= 10000 else DEFAULT_SHELF_SIZE_MM[1]
    d = depth_mm if depth_mm and 100 <= depth_mm <= 10000 else DEFAULT_SHELF_SIZE_MM[2]
    usable_w = max(100, w - 80)
    usable_d = max(100, d - 60)
    levels = max(1, min(shelf_levels, 8))
    step_mm = max(120, (h - 140) // levels)
    compartments = []
    for idx in range(levels):
        surface_y_m = round((90 + idx * step_mm) / 1000.0, 4)
        compartments.append(
            {
                "id": f"shelf_{idx + 1}",
                "label": f"Shelf {idx + 1}",
                "kind": "shelf",
                "width_mm": usable_w,
                "depth_mm": usable_d,
                "height_mm": max(100, step_mm - 25),
                "attach_to_node": None,
                "surface_origin_m": [0.0, surface_y_m, 0.0],
                "door_nodes": [],
            }
        )
    return {
        "schema_version": STORAGE_SPEC_SCHEMA_VERSION,
        "compartments": compartments,
        "actuators": [],
    }
