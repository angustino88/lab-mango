"""Room geometry and raised-floor tiles for the 3D data hall: validation and normalization.

``Room.geometry``: walls with door and window openings, and columns, in millimetres on the room floor
(x along the width, y along the length, origin at the room's corner, the same frame as slot ``x_mm`` /
``y_mm``). ``Room.floor_tiles``: the kind of each raised-floor tile that is not a plain solid tile.

Both are optional: ``{}`` means not recorded. Kept free of Django so the API and tests share it.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

GEOMETRY_SCHEMA_VERSION = 1
FLOOR_TILES_SCHEMA_VERSION = 1
MAX_WALLS = 64
MAX_OPENINGS_PER_WALL = 16
MAX_COLUMNS = 128
MAX_TILES = 10_000
MAX_EXTENT_MM = 500_000
OPENING_KINDS = frozenset({"door", "double_door", "window"})
TILE_KINDS = frozenset({"solid", "perforated", "grate", "cutout"})
TILE_SIZES_MM = frozenset({500, 600, 610})


class InvalidRoomGeometry(ValueError):
    """Raised when a room geometry or floor tile payload is not valid."""


def _int(value: Any, path: str, low: int, high: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise InvalidRoomGeometry(f"{path} must be a whole number of millimetres from {low} to {high}.")
    return value


def _point(value: Any, path: str) -> list[int]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise InvalidRoomGeometry(f"{path} must be [x_mm, y_mm].")
    return [
        _int(value[0], f"{path}[0]", -MAX_EXTENT_MM, MAX_EXTENT_MM),
        _int(value[1], f"{path}[1]", -MAX_EXTENT_MM, MAX_EXTENT_MM),
    ]


def _version(value: Mapping[str, Any], expected: int, name: str) -> None:
    if value.get("schema_version") != expected:
        raise InvalidRoomGeometry(f"{name}.schema_version must be {expected}.")


def validate_room_geometry(value: Any) -> dict[str, Any]:
    """Return the normalized geometry, or ``{}`` when none is recorded."""
    if value is None or value == {}:
        return {}
    if not isinstance(value, Mapping):
        raise InvalidRoomGeometry("geometry must be an object.")
    _version(value, GEOMETRY_SCHEMA_VERSION, "geometry")
    raw_walls = value.get("walls", [])
    raw_columns = value.get("columns", [])
    if not isinstance(raw_walls, list) or len(raw_walls) > MAX_WALLS:
        raise InvalidRoomGeometry(f"geometry.walls must be a list of at most {MAX_WALLS} walls.")
    if not isinstance(raw_columns, list) or len(raw_columns) > MAX_COLUMNS:
        raise InvalidRoomGeometry(f"geometry.columns must be a list of at most {MAX_COLUMNS} columns.")

    walls = []
    for index, wall in enumerate(raw_walls):
        path = f"geometry.walls[{index}]"
        if not isinstance(wall, Mapping):
            raise InvalidRoomGeometry(f"{path} must be an object.")
        start, end = _point(wall.get("from"), f"{path}.from"), _point(wall.get("to"), f"{path}.to")
        length = math.dist(start, end)
        if length < 100:
            raise InvalidRoomGeometry(f"{path} must be at least 100 mm long.")
        thickness = _int(wall.get("thickness_mm", 200), f"{path}.thickness_mm", 50, 2000)
        raw_openings = wall.get("openings", [])
        if not isinstance(raw_openings, list) or len(raw_openings) > MAX_OPENINGS_PER_WALL:
            raise InvalidRoomGeometry(f"{path}.openings must be a list of at most {MAX_OPENINGS_PER_WALL}.")
        openings = []
        for o_index, opening in enumerate(raw_openings):
            o_path = f"{path}.openings[{o_index}]"
            if not isinstance(opening, Mapping):
                raise InvalidRoomGeometry(f"{o_path} must be an object.")
            kind = opening.get("kind")
            if kind not in OPENING_KINDS:
                raise InvalidRoomGeometry(f"{o_path}.kind must be one of {sorted(OPENING_KINDS)}.")
            offset = _int(opening.get("offset_mm"), f"{o_path}.offset_mm", 0, MAX_EXTENT_MM)
            width = _int(opening.get("width_mm"), f"{o_path}.width_mm", 300, 10_000)
            if offset + width > length + 0.5:
                raise InvalidRoomGeometry(f"{o_path} runs past the end of its wall.")
            sill = _int(opening.get("sill_mm", 900 if kind == "window" else 0), f"{o_path}.sill_mm", 0, 5000)
            height = _int(
                opening.get("height_mm", 1200 if kind == "window" else 2100), f"{o_path}.height_mm", 300, 6000
            )
            openings.append(
                {"kind": kind, "offset_mm": offset, "width_mm": width, "sill_mm": sill, "height_mm": height}
            )
        openings.sort(key=lambda item: item["offset_mm"])
        for before, after in zip(openings, openings[1:], strict=False):
            if before["offset_mm"] + before["width_mm"] > after["offset_mm"]:
                raise InvalidRoomGeometry(f"{path}.openings overlap.")
        walls.append({"from": start, "to": end, "thickness_mm": thickness, "openings": openings})

    columns = []
    for index, column in enumerate(raw_columns):
        path = f"geometry.columns[{index}]"
        if not isinstance(column, Mapping):
            raise InvalidRoomGeometry(f"{path} must be an object.")
        x_mm, y_mm = _point([column.get("x_mm"), column.get("y_mm")], path)
        columns.append(
            {
                "x_mm": x_mm,
                "y_mm": y_mm,
                "width_mm": _int(column.get("width_mm"), f"{path}.width_mm", 100, 5000),
                "depth_mm": _int(column.get("depth_mm"), f"{path}.depth_mm", 100, 5000),
            }
        )
    return {"schema_version": GEOMETRY_SCHEMA_VERSION, "walls": walls, "columns": columns}


def validate_floor_tiles(value: Any) -> dict[str, Any]:
    """Return the normalized tile map (non-solid tiles only, sorted), or ``{}`` when none is recorded."""
    if value is None or value == {}:
        return {}
    if not isinstance(value, Mapping):
        raise InvalidRoomGeometry("floor_tiles must be an object.")
    _version(value, FLOOR_TILES_SCHEMA_VERSION, "floor_tiles")
    size = value.get("tile_mm", 600)
    if size not in TILE_SIZES_MM:
        raise InvalidRoomGeometry(f"floor_tiles.tile_mm must be one of {sorted(TILE_SIZES_MM)}.")
    raw_tiles = value.get("tiles", [])
    if not isinstance(raw_tiles, list) or len(raw_tiles) > MAX_TILES:
        raise InvalidRoomGeometry(f"floor_tiles.tiles must be a list of at most {MAX_TILES} tiles.")
    tiles: dict[tuple[int, int], dict[str, Any]] = {}
    for index, tile in enumerate(raw_tiles):
        path = f"floor_tiles.tiles[{index}]"
        if not isinstance(tile, Mapping):
            raise InvalidRoomGeometry(f"{path} must be an object.")
        col = _int(tile.get("col"), f"{path}.col", 0, 999)
        row = _int(tile.get("row"), f"{path}.row", 0, 999)
        kind = tile.get("kind")
        if kind not in TILE_KINDS:
            raise InvalidRoomGeometry(f"{path}.kind must be one of {sorted(TILE_KINDS)}.")
        if (col, row) in tiles:
            raise InvalidRoomGeometry(f"{path} repeats tile ({col}, {row}).")
        entry: dict[str, Any] = {"col": col, "row": row, "kind": kind}
        if kind in {"perforated", "grate"}:
            open_percent = tile.get("open_percent", 25 if kind == "perforated" else 56)
            entry["open_percent"] = _int(open_percent, f"{path}.open_percent", 5, 90)
        elif "open_percent" in tile:
            raise InvalidRoomGeometry(f"{path}.open_percent only applies to perforated and grate tiles.")
        if kind != "solid":
            tiles[(col, row)] = entry
    return {
        "schema_version": FLOOR_TILES_SCHEMA_VERSION,
        "tile_mm": size,
        "tiles": [tiles[key] for key in sorted(tiles, key=lambda key: (key[1], key[0]))],
    }
