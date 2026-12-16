"""Library and selection writes. The unique sha256, row locks and version checks guard concurrent editors."""

import hashlib
import math
from functools import partial
from typing import Any

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction

from core.common.models.user_stamped import UserStampedModel
from core.labs.models.visual_models import VisualModelAsset
from core.users.public import LabsPermission, has_permission

from ..contracts import AssetDetails, ModelSelection, ModelStorage
from ..exceptions import AssetInUse, InvalidModel, ModelConflict, ModelNotFound
from ..queries import asset_usage, get_selection
from ..storage_spec import InvalidStorageSpec, extract_storage_spec_from_glb, validate_storage_spec
from ..targets import TARGETS
from ..validation import validate_glb


def ensure_editor(actor):
    if not has_permission(actor, LabsPermission.LAB_OPERATIONS_MANAGE):
        raise PermissionDenied


def _check_finite(*values: float) -> None:
    if not all(math.isfinite(value) for value in values):
        raise InvalidModel("Placement values must be finite numbers.")


def _check_details(details: AssetDetails) -> None:
    _check_finite(details.rotation, details.surface)
    if not -360 <= details.rotation <= 360 or not 0 <= details.surface <= 1:
        raise InvalidModel("The model placement defaults are out of range.")


def _apply_details(asset: VisualModelAsset, details: AssetDetails) -> bool:
    changed = False
    for field in ("name", "source_url", "license", "rotation", "surface"):
        value = getattr(details, field)
        if getattr(asset, field) != value:
            setattr(asset, field, value)
            changed = True
    return changed


def _resolve_storage_spec(content: bytes, explicit_spec: dict[str, Any] | None) -> dict[str, Any]:
    try:
        if explicit_spec is not None:
            return validate_storage_spec(explicit_spec)
        return extract_storage_spec_from_glb(content)
    except InvalidStorageSpec as exc:
        raise InvalidModel(str(exc)) from exc


def upload_asset(
    content: bytes, details: AssetDetails, *, actor, storage: ModelStorage
) -> tuple[VisualModelAsset, bool]:
    """Add a GLB to the library. Returns ``(asset, created)``; identical bytes reuse the existing asset."""
    ensure_editor(actor)
    return store_asset(content, details, storage=storage)


def store_asset(
    content: bytes,
    details: AssetDetails,
    *,
    storage: ModelStorage,
    reference_key: str = "",
    storage_spec: dict[str, Any] | None = None,
) -> tuple[VisualModelAsset, bool]:
    """``upload_asset`` without the permission check, for trusted callers such as management commands."""
    _check_details(details)
    validate_glb(content)
    normalized_spec = _resolve_storage_spec(content, storage_spec)
    digest = hashlib.sha256(content).hexdigest()
    existing = VisualModelAsset.objects.filter(sha256=digest).first()
    if existing is not None:
        return existing, False
    stored = storage.save(content)
    try:
        with transaction.atomic():
            asset = VisualModelAsset(
                file=stored,
                sha256=digest,
                reference_key=reference_key,
                size=len(content),
                storage_spec=normalized_spec,
            )
            _apply_details(asset, details)
            asset.save()
    except IntegrityError:
        # A concurrent upload of the same bytes won the unique sha256 constraint.
        storage.delete(stored)
        existing = VisualModelAsset.objects.filter(sha256=digest).first()
        if existing is None:
            raise
        return existing, False
    except BaseException:
        storage.delete(stored)
        raise
    return asset, True


def upsert_reference_asset(
    reference_key: str,
    content: bytes,
    details: AssetDetails,
    *,
    storage: ModelStorage,
    storage_spec: dict[str, Any] | None = None,
) -> tuple[VisualModelAsset, str]:
    """Insert or upgrade a built-in reference asset in place without breaking resource FKs.

    Returns ``(asset, status)`` where ``status`` is ``"created"``, ``"updated"``, or ``"existing"``.
    Race guard: storage I/O stays outside locks; ``select_for_update`` on the asset row + unique
    ``reference_key`` and ``sha256`` constraints guard concurrent seeders.
    """
    _check_details(details)
    validate_glb(content)
    normalized_spec = _resolve_storage_spec(content, storage_spec)
    digest = hashlib.sha256(content).hexdigest()

    existing = (
        VisualModelAsset.objects.filter(reference_key=reference_key).first()
        or VisualModelAsset.objects.filter(sha256=digest).first()
        or VisualModelAsset.objects.filter(reference_key="", name=details.name, license=details.license).first()
    )
    if existing is None:
        asset, created = store_asset(
            content, details, storage=storage, reference_key=reference_key, storage_spec=normalized_spec
        )
        return asset, ("created" if created else "existing")

    file_changed = existing.sha256 != digest
    meta_changed = (
        (existing.storage_spec or {}) != normalized_spec
        or existing.reference_key != reference_key
        or existing.surface != details.surface
    )
    if not file_changed and not meta_changed:
        return existing, "existing"

    new_stored: str | None = storage.save(content) if file_changed else None
    try:
        with transaction.atomic():
            locked = VisualModelAsset.objects.select_for_update().filter(pk=existing.pk).first()
            if locked is None:
                if new_stored is not None:
                    storage.delete(new_stored)
                asset, created = store_asset(
                    content, details, storage=storage, reference_key=reference_key, storage_spec=normalized_spec
                )
                return asset, ("created" if created else "existing")

            changed_content = False
            old_file: str | None = None
            if locked.sha256 != digest:
                assert new_stored is not None
                old_file = locked.file.name
                locked.file = new_stored
                locked.sha256 = digest
                locked.size = len(content)
                changed_content = True
            elif new_stored is not None:
                storage.delete(new_stored)
                new_stored = None

            if (locked.storage_spec or {}) != normalized_spec:
                locked.storage_spec = normalized_spec
                changed_content = True
            if locked.surface != details.surface:
                locked.surface = details.surface
                changed_content = True
            key_changed = locked.reference_key != reference_key
            if key_changed:
                locked.reference_key = reference_key

            if changed_content or key_changed:
                if changed_content:
                    locked.version += 1
                locked.save()
                if old_file:
                    transaction.on_commit(partial(storage.delete, old_file))
                return locked, ("updated" if changed_content else "existing")
            return locked, "existing"
    except BaseException:
        if new_stored is not None:
            storage.delete(new_stored)
        raise


def store_detail_file(
    asset_id: int, content: bytes | None, *, storage: ModelStorage, bump_version: bool = True
) -> bool:
    """Attach, replace or clear the close-up GLB of a library asset. Returns True when it changed.

    ``None``, or a file equal to the main file, clears it: clients then use the main file for close-ups.
    ``bump_version=False`` when the caller already counted this change, e.g. a seed that also replaced the file.
    Race guard: storage I/O stays outside the row lock, as in ``upsert_reference_asset``; idempotent.
    """
    digest = hashlib.sha256(content).hexdigest() if content is not None else ""
    if content is not None:
        validate_glb(content)
    current = VisualModelAsset.objects.filter(pk=asset_id).values("sha256", "detail_sha256").first()
    if current is None:
        raise ModelNotFound
    if digest == current["sha256"]:
        digest = ""
    if digest == current["detail_sha256"]:
        return False
    new_stored = storage.save(content) if digest and content is not None else None
    try:
        with transaction.atomic():
            locked = VisualModelAsset.objects.select_for_update().filter(pk=asset_id).first()
            if locked is None:
                raise ModelNotFound
            if locked.detail_sha256 == digest:
                if new_stored is not None:
                    storage.delete(new_stored)
                return False
            old_file = locked.detail_file.name
            locked.detail_file = new_stored or ""
            locked.detail_sha256 = digest
            locked.detail_size = len(content) if new_stored is not None and content is not None else 0
            if bump_version:
                locked.version += 1
            locked.save(update_fields=["detail_file", "detail_sha256", "detail_size", "version", "updated_at"])
            if old_file:
                transaction.on_commit(partial(storage.delete, old_file))
            return True
    except BaseException:
        if new_stored is not None:
            storage.delete(new_stored)
        raise


def update_asset(asset_id: int, details: AssetDetails, *, expected_version: int, actor) -> VisualModelAsset:
    ensure_editor(actor)
    _check_details(details)
    with transaction.atomic():
        asset = VisualModelAsset.objects.select_for_update().filter(pk=asset_id).first()
        if asset is None:
            raise ModelNotFound
        if asset.version != expected_version:
            raise ModelConflict
        if _apply_details(asset, details):
            asset.version += 1
            asset.save()
    return asset


def delete_asset(asset_id: int, *, expected_version: int, actor, storage: ModelStorage) -> None:
    ensure_editor(actor)
    with transaction.atomic():
        asset = VisualModelAsset.objects.select_for_update().filter(pk=asset_id).first()
        if asset is None:
            raise ModelNotFound
        if asset.version != expected_version:
            raise ModelConflict
        # Resources reference the asset with PROTECT; this check gives a clear error before the database does.
        usage = asset_usage(asset.pk)
        if usage:
            raise AssetInUse(usage)
        names = [name for name in (asset.file.name, asset.detail_file.name) if name]
        asset.delete()
        for name in names:
            transaction.on_commit(partial(storage.delete, name))


def select_reference_model(segment: str, pk: int, reference_key: str) -> bool:
    """Maintenance commands only (no user): show the built-in model ``reference_key`` on one resource.

    Returns False when the library has no such model (run ``seed_reference_models`` first). Race guard: the row
    lock, as in ``select_visual_model``; idempotent.
    """
    target = TARGETS.get(segment)
    if target is None:
        raise ModelNotFound
    with transaction.atomic():
        asset_id = (
            VisualModelAsset.objects.select_for_update()
            .filter(reference_key=reference_key)
            .values_list("pk", flat=True)
            .first()
        )
        if asset_id is None:
            return False
        row = target.queryset().select_for_update(of=("self",)).filter(pk=pk).first()
        if row is None:
            raise ModelNotFound
        if row.visual_model_id != asset_id:
            row.visual_model_id = asset_id
            row.save(update_fields=["visual_model"])
    return True


def select_visual_model(segment: str, pk: int, asset_id: int | None, *, actor) -> ModelSelection:
    """Store ``asset_id`` (or clear it with None) on one resource. Last write wins; the row lock serializes writers."""
    ensure_editor(actor)
    target = TARGETS.get(segment)
    if target is None:
        raise ModelNotFound
    with transaction.atomic():
        row = target.queryset().select_for_update(of=("self",)).filter(pk=pk).first()
        if row is None:
            raise ModelNotFound
        # Lock the asset so it cannot be deleted while it is being assigned.
        if asset_id is not None and not VisualModelAsset.objects.select_for_update().filter(pk=asset_id).exists():
            raise InvalidModel("Select a model from the library.")
        if row.visual_model_id != asset_id:
            row.visual_model_id = asset_id
            fields = ["visual_model"] + [name for name in ("updated_at",) if hasattr(row, name)]
            if isinstance(row, UserStampedModel):
                row.save(update_fields=fields, actor=actor)
            else:
                row.save(update_fields=fields)
    selection = get_selection(segment, pk)  # carries a warning when a rack shows a non-rack model
    assert selection is not None
    return selection
