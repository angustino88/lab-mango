"""Public boundary tests for the dcim_topology feature."""

import ast
from pathlib import Path

from core.labs.features.dcim_topology import public

FEATURE_ROOT = Path(__file__).resolve().parents[1]


def test_public_exports_are_explicit_and_importable():
    assert set(public.__all__) >= {
        "BootstrapRoomTopologyInput",
        "CreateDcimContainmentZoneInput",
        "CreateDcimLinkInput",
        "CreateDcimNodeInput",
        "DcimTopologyConflict",
        "DcimTopologyNotFound",
        "DcimTopologyValidationError",
        "DeleteDcimContainmentZoneInput",
        "DeleteDcimLinkInput",
        "DeleteDcimNodeInput",
        "UpdateDcimContainmentZoneInput",
        "UpdateDcimLinkInput",
        "UpdateDcimNodeInput",
        "bootstrap_room_topology",
        "compute_dew_point_c",
        "create_dcim_containment_zone",
        "create_dcim_link",
        "create_dcim_node",
        "delete_dcim_containment_zone",
        "delete_dcim_link",
        "delete_dcim_node",
        "get_dcim_containment_zone",
        "get_dcim_link",
        "get_dcim_node",
        "get_room_dcim_topology",
        "update_dcim_containment_zone",
        "update_dcim_link",
        "update_dcim_node",
    }
    for name in public.__all__:
        assert hasattr(public, name)


def test_public_does_not_import_api_or_urls():
    source = (FEATURE_ROOT / "public.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            assert "api" not in node.module.split(".")
            assert "urls" not in node.module.split(".")


def test_contracts_stay_neutral():
    source = (FEATURE_ROOT / "contracts.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            assert not node.module.startswith(("django", "rest_framework", "core.labs.models"))
