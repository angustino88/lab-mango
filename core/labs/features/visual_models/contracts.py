from dataclasses import dataclass
from typing import Any, Protocol, TypedDict


class ModelStorage(Protocol):
    def save(self, content: bytes) -> str: ...
    def delete(self, name: str) -> None: ...


@dataclass(frozen=True)
class AssetDetails:
    """Editable library metadata and the model's placement."""

    name: str
    source_url: str = ""
    license: str = ""
    rotation: float = 0
    surface: float = 1


@dataclass(frozen=True)
class ModelSelection:
    """The model a resource stores and the one it shows after inheriting catalog defaults."""

    id: int
    name: str
    visual_model_id: int | None
    effective_visual_model_id: int | None
    origin: str | None  # "own", the catalog it is inherited from (e.g. "station_type"), or None when none applies
    warnings: tuple[str, ...] = ()  # e.g. a storage cabinet model shown on a rack station


class VisualRenderAsset(TypedDict):
    """File and placement metadata needed to render a model on the floor plan."""

    id: int
    url: str
    # Close-up file with smoother curves, or "" when the main file is the only one.
    detail_url: str
    sha256: str
    rotation: float
    surface: float
    storage_spec: dict[str, Any]
