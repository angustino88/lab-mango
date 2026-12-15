"""Static boundary tests for the resource audit feature layers."""

import ast
from pathlib import Path

FEATURE_ROOT = Path(__file__).resolve().parents[1]


def _module(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))


def _exports(path: Path) -> set[str]:
    for node in _module(path).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "__all__" for target in node.targets
        ):
            return set(ast.literal_eval(node.value))
    raise AssertionError(f"{path} must declare __all__")


def _imports(path: Path) -> set[str]:
    """Absolute modules imported, counting ``from pkg import module`` as ``pkg.module``."""
    modules: set[str] = set()
    for node in ast.walk(_module(path)):
        if isinstance(node, ast.ImportFrom) and node.module is not None and node.level == 0:
            modules.add(node.module)
            modules.update(f"{node.module}.{alias.name}" for alias in node.names)
    return modules


def test_public_surface_exports_commands_queries_and_exceptions():
    assert _exports(FEATURE_ROOT / "public.py") == {
        "CATALOG_PAGE_SIZE_DEFAULT",
        "CATALOG_PAGE_SIZE_MAX",
        "CATALOG_RESOURCE_TYPES",
        "MAX_AUDIT_SESSION_ITEMS",
        "MAX_CUSTOM_RESOURCE_UIDS",
        "AuditCatalogPage",
        "AuditPermissionDeniedError",
        "AuditScopePreview",
        "AuditScopeSpec",
        "AuditScopeTooLargeError",
        "AuditSessionClosedError",
        "AuditSessionNotFoundError",
        "CancelAuditSessionInput",
        "CompleteAuditSessionInput",
        "CreateAuditSessionInput",
        "CreatedAuditSession",
        "ExpandedScopeItem",
        "IdempotencyKeyReuseError",
        "InvalidAuditResultError",
        "InvalidAuditScopeError",
        "InvalidAuditSessionTransitionError",
        "InvalidCatalogCursorError",
        "InvalidIdempotencyKeyError",
        "RecordAuditByUidInput",
        "RecordSessionScanInput",
        "RecordedAudit",
        "RecordedSessionScan",
        "ResourceAuditError",
        "ResourceAuditNotFoundError",
        "ResourceNotFoundError",
        "UpdateAuditSessionInput",
        "UpdateResourceAuditInput",
        "cancel_audit_session",
        "complete_audit_session",
        "create_audit_session",
        "delete_resource_audit",
        "get_audit_result_options",
        "get_audit_session",
        "get_latest_audit_by_uid",
        "get_resource_audit",
        "get_session_summary",
        "list_all_resource_audits",
        "list_audit_catalog",
        "list_audit_session_items",
        "list_audit_sessions",
        "list_audits_by_uid",
        "preview_audit_scope",
        "record_audit_by_uid",
        "record_audit_by_uid_once",
        "record_session_scan",
        "resolve_resource_by_uid",
        "update_audit_session",
        "update_resource_audit",
    }


def test_api_adapters_use_public_and_have_no_direct_model_workflows():
    views = FEATURE_ROOT / "api" / "views.py"
    imports = _imports(views)
    source = views.read_text(encoding="utf-8-sig")
    assert "core.labs.features.resource_audit.public" in imports
    assert "core.labs.models" not in imports
    assert "transaction.atomic" not in source
    assert "public." in source


def test_exception_contract_is_stable_and_implementation_free():
    exceptions = FEATURE_ROOT / "exceptions.py"
    assert _exports(exceptions) == {
        "AuditPermissionDeniedError",
        "AuditScopeTooLargeError",
        "AuditSessionClosedError",
        "AuditSessionNotFoundError",
        "IdempotencyKeyReuseError",
        "InvalidAuditResultError",
        "InvalidAuditScopeError",
        "InvalidAuditSessionTransitionError",
        "InvalidCatalogCursorError",
        "InvalidIdempotencyKeyError",
        "ResourceAuditError",
        "ResourceAuditNotFoundError",
        "ResourceNotFoundError",
    }
    assert not any(".application" in module or ".queries" in module for module in _imports(exceptions))


def test_commands_have_frozen_inputs_and_keyword_only_actor():
    for module_name, expected_cmds in (
        (
            "commands.py",
            {
                "record_audit_by_uid",
                "record_audit_by_uid_once",
                "update_resource_audit",
                "delete_resource_audit",
            },
        ),
        (
            "sessions.py",
            {
                "create_audit_session",
                "update_audit_session",
                "record_session_scan",
                "complete_audit_session",
                "cancel_audit_session",
            },
        ),
    ):
        mod = _module(FEATURE_ROOT / "application" / module_name)
        for cls in (node for node in mod.body if isinstance(node, ast.ClassDef)):
            assert any(
                isinstance(dec, ast.Call)
                and isinstance(dec.func, ast.Name)
                and dec.func.id == "dataclass"
                and any(
                    kw.arg == "frozen" and isinstance(kw.value, ast.Constant) and kw.value.value for kw in dec.keywords
                )
                for dec in cls.decorator_list
            )
        functions = {node.name: node for node in mod.body if isinstance(node, ast.FunctionDef)}
        assert expected_cmds <= set(functions)
        for cmd_name in expected_cmds:
            assert "actor" in [arg.arg for arg in functions[cmd_name].args.kwonlyargs]
