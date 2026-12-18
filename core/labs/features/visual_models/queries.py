from dataclasses import replace
from typing import Any, cast

from django.db.models import Count, IntegerField, Model, OuterRef, Subquery, Value
from django.db.models.functions import Coalesce

from core.infrastructure.storage.urls import get_media_url
from core.labs.models.resource.location.station import Station, StationKind, StationType
from core.labs.models.visual_models import VisualModelAsset

from .contracts import ModelSelection, VisualRenderAsset
from .rack_models import rack_model_warning
from .targets import TARGETS


def _usage():
    """Resources referencing the asset, as one correlated count per referencing table (no join fan-out)."""
    total: Any = Value(0)
    for relation in VisualModelAsset._meta.related_objects:
        field = relation.field.name
        related = cast("type[Model]", relation.related_model)
        counts = (
            related._base_manager.filter(**{field: OuterRef("pk")})
            .order_by()
            .values(field)
            .annotate(total=Count("pk"))
            .values("total")
        )
        total = total + Coalesce(Subquery(counts, output_field=IntegerField()), 0)
    return total


def list_assets():
    return VisualModelAsset.objects.annotate(usage_count=_usage())


def get_asset(asset_id: int):
    return list_assets().filter(pk=asset_id).first()


def asset_usage(asset_id: int) -> int:
    row = list_assets().filter(pk=asset_id).values("usage_count").first()
    return row["usage_count"] if row else 0


def _selection_rows(segment: str):
    target = TARGETS[segment]
    source_lookups = [(name, lookup) for name, lookup in target.inherits]
    return (
        target.queryset()
        .annotate(selection_name=target.name(), effective_visual_model_id=target.effective())
        .values(
            "id",
            "selection_name",
            "visual_model_id",
            "effective_visual_model_id",
            *(lookup for _, lookup in source_lookups),
        )
        .order_by("selection_name", "id")
    )


def _shape(segment: str, row) -> ModelSelection:
    origin: str | None = None
    if row["visual_model_id"] is not None:
        origin = "own"
    else:
        origin = next((name for name, lookup in TARGETS[segment].inherits if row[lookup] is not None), None)
    return ModelSelection(
        id=row["id"],
        name=row["selection_name"] or "",
        visual_model_id=row["visual_model_id"],
        effective_visual_model_id=row["effective_visual_model_id"],
        origin=origin,
    )


class SelectionList:
    """Lazy, sliceable list of selections so the shared paginator can count and slice it in SQL."""

    def __init__(self, segment: str):
        self.segment = segment
        self.rows = _selection_rows(segment)

    def count(self) -> int:
        return self.rows.count()

    def __len__(self) -> int:
        return self.count()

    def __getitem__(self, index):
        if isinstance(index, slice):
            return [_shape(self.segment, row) for row in self.rows[index]]
        return _shape(self.segment, self.rows[index])


def list_selections(segment: str) -> SelectionList:
    return SelectionList(segment)


def _is_rack_resource(segment: str, pk: int) -> bool:
    if segment == "station-types":
        return StationType.objects.filter(pk=pk, kind=StationKind.RACK).exists()
    if segment == "stations":
        return Station.objects.filter(pk=pk, type__kind=StationKind.RACK).exists()
    return False


def rack_warnings(segment: str, pk: int, asset_id: int | None) -> tuple[str, ...]:
    """Warn when a rack station or rack type shows a built-in model that is not a rack (two small queries)."""
    if asset_id is None or segment not in ("station-types", "stations") or not _is_rack_resource(segment, pk):
        return ()
    asset = VisualModelAsset.objects.filter(pk=asset_id).values("name", "reference_key").first()
    warning = rack_model_warning(asset["name"], asset["reference_key"]) if asset else None
    return (warning,) if warning else ()


def station_rack_model_warnings(station_ids) -> dict[int, str]:
    """For rack-kind stations among ``station_ids``: a warning when the shown model is a built-in non-rack model.

    Two queries, whatever the number of stations.
    """
    if not station_ids:
        return {}
    shown = {
        station_id: asset_id
        for station_id, asset_id in TARGETS["stations"]
        .queryset()
        .filter(pk__in=station_ids, type__kind=StationKind.RACK)
        .annotate(effective=TARGETS["stations"].effective())
        .values_list("id", "effective")
        if asset_id is not None
    }
    assets = {
        row["id"]: row
        for row in VisualModelAsset.objects.filter(pk__in=set(shown.values())).values("id", "name", "reference_key")
    }
    warnings = {}
    for station_id, asset_id in shown.items():
        asset = assets.get(asset_id)
        warning = rack_model_warning(asset["name"], asset["reference_key"]) if asset else None
        if warning:
            warnings[station_id] = warning
    return warnings


def get_selection(segment: str, pk: int) -> ModelSelection | None:
    row = _selection_rows(segment).filter(pk=pk).first()
    if not row:
        return None
    selection = _shape(segment, row)
    warnings = rack_warnings(segment, pk, selection.effective_visual_model_id)
    return replace(selection, warnings=warnings) if warnings else selection


def effective_visual_models(segment: str, ids) -> dict[int, int | None]:
    """The model each resource shows after inheriting catalog defaults, for the room mapping."""
    if not ids:
        return {}
    target = TARGETS[segment]
    rows = target.queryset().filter(pk__in=ids).annotate(effective=target.effective()).values_list("id", "effective")
    return dict(rows)


def visual_render_assets(ids: set[int]) -> list[VisualRenderAsset]:
    """Look up the models referenced by an already authorized resource projection."""
    if not ids:
        return []
    assets = (
        VisualModelAsset.objects.filter(pk__in=ids)
        .only("file", "detail_file", "sha256", "rotation", "surface", "storage_spec")
        .order_by("pk")
    )
    # A model whose carriages name the model a device there is drawn as (a monitor hung with no stand) sends it too.
    mount_keys = {
        compartment["mount_model"]
        for asset in assets
        for compartment in (asset.storage_spec or {}).get("compartments", [])
        if isinstance(compartment, dict) and compartment.get("mount_model")
    }
    if mount_keys:
        extra = set(VisualModelAsset.objects.filter(reference_key__in=mount_keys).values_list("pk", flat=True)) - ids
        if extra:
            assets = VisualModelAsset.objects.filter(pk__in=ids | extra).only(
                "file", "detail_file", "sha256", "rotation", "surface", "storage_spec"
            ).order_by("pk")
    result: list[VisualRenderAsset] = []
    for asset in assets:
        url = get_media_url(asset.file)
        if url:
            result.append(
                {
                    "id": asset.pk,
                    "url": url,
                    "detail_url": (get_media_url(asset.detail_file) or "") if asset.detail_file else "",
                    "sha256": asset.sha256,
                    "rotation": asset.rotation,
                    "surface": asset.surface,
                    "storage_spec": asset.storage_spec or {},
                }
            )
    return result
