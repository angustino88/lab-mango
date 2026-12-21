"""Static tests for procurement feature layer boundaries and exports."""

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
    return {
        node.module
        for node in ast.walk(_module(path))
        if isinstance(node, ast.ImportFrom) and node.module is not None and node.level == 0
    }


# Goods receipt, evidence documents, lifecycle and audit surface (receiving workflow).
RECEIVING_COMMANDS = {
    "POLICIES",
    "ChannelPolicy",
    "allowed_transitions",
    "channel_policy",
    "LinePriceInput",
    "ReceiptLineInput",
    "RecordGoodsReceiptInput",
    "ReviseRequisitionPricingInput",
    "TransitionRequisitionStatusInput",
    "UploadRequisitionDocumentInput",
    "VoidGoodsReceiptInput",
    "VoidRequisitionDocumentInput",
    "record_goods_receipt",
    "revise_requisition_pricing",
    "transition_requisition_status",
    "update_requisition_references",
    "UpdateRequisitionReferencesInput",
    "upload_requisition_document",
    "void_goods_receipt",
    "void_requisition_document",
}
RECEIVING_QUERIES = {
    "AuditChainVerification",
    "RECEIPT_STATES",
    "list_all_goods_receipts",
    "ReceivingSummary",
    "get_goods_receipt",
    "get_receiving_summary",
    "list_requisition_audit_events",
    "list_requisition_documents",
    "list_goods_receipts",
    "open_verified_requisition_document",
    "receipt_fingerprint",
    "list_requisition_lines",
    "requisition_fingerprint",
    "receipt_record_payload",
    "signed_record_count",
    "verify_requisition_audit_chain",
}


COLLABORATION = {
    "MAX_LINE_CHANGES",
    "ApplyDraftLineChangesInput",
    "ConflictReason",
    "DraftLineChange",
    "DraftLineChangesResult",
    "DraftLineConflict",
    "DraftLineRemoval",
    "apply_draft_line_changes",
    "AccessRole",
    "Capability",
    "PresenceInput",
    "SHEET_FIELDS",
    "RemoveCollaboratorInput",
    "RequisitionAccess",
    "SetCollaboratorInput",
    "draft_owner",
    # Manager-only candidate search; the unguarded selector stays in queries.
    "list_collaborator_candidates",
    "remove_requisition_collaborator",
    "requisition_access",
    "require_requisition_capability",
    "set_requisition_collaborator",
    "touch_requisition_presence",
}
COLLABORATION_QUERIES = {"list_collaborator_candidates", "list_requisition_collaborators"}
# Who last changed each sheet cell, read from the audit trail.
CELL_HISTORY_QUERIES = {"list_line_cell_changes"}
# Finishing orders (close remaining, release, multi-requisition delivery, loan return, amendment) and approval.
FULFILMENT = {
    "AMENDABLE_STATUSES",
    "MAX_DELIVERY_PARTS",
    "AmendLineInput",
    "AmendOrderInput",
    "CloseRemainingInput",
    "DeliveryPartInput",
    "DeliveryProofInput",
    "RecordDeliveryInput",
    "RecordLoanReturnInput",
    "ReleaseAllocationInput",
    "REPLACE_REASONS",
    "ReplaceLineInput",
    "amend_requisition_order",
    "close_remaining_quantity",
    "record_delivery",
    "record_loan_return",
    "release_requisition_allocation",
    "replace_requisition_line",
}
APPROVAL = {
    "ApprovalState",
    "ApprovalStatus",
    "DecideApprovalInput",
    "RequestApprovalInput",
    "approval_required",
    "approval_state",
    "MAX_APPROVERS",
    "can_decide_approval",
    "decide_requisition_approval",
    "eligible_approvers",
    "list_approver_candidates",
    "request_requisition_approval",
}
# Server-side register filters, its summary and the awaiting-delivery lines.
REGISTER_SELECTORS = {
    "AWAITING_STATUSES",
    "REQUISITION_ORDERINGS",
    "RequisitionRegisterSummary",
    "is_requisition_overdue",
    "overdue_q",
    "summarize_requisitions",
    "SourceUnit",
    "list_source_people",
    "list_source_units",
}
REGISTER_QUERIES = REGISTER_SELECTORS | {"list_outstanding_lines"}
# Private requisitions: who may see which requisition (queries/visibility.py).
VISIBILITY_QUERIES = {"requisition_for_access", "visible_requisitions"}


def test_public_surface_exports_application_queries_and_exception():
    # Surface approved by the owner, including the requisition-draft workflow.
    assert (
        _exports(FEATURE_ROOT / "public.py")
        == {
            "ProcurementCashFlowAggregate",
            "aggregate_procurement_cash_flow",
            "CreateDraftLineInput",
            "CreateRequisitionInput",
            "CreateRequisitionItemInput",
            "CreateRequisitionItemResourceInput",
            "CreateRequisitionTransactionInput",
            "DeleteDraftLineInput",
            "DraftLineInput",
            "RequisitionLineInput",
            "UpdateDraftLineInput",
            "UpdateRequisitionDraftInput",
            "create_draft_line",
            "create_requisition",
            "create_requisition_item",
            "create_requisition_item_resource",
            "create_requisition_transaction",
            "delete_draft_line",
            "MAX_REQUISITION_LINES",
            "DuplicateRequisitionInput",
            "duplicate_requisition",
            "DuplicateRequisitionInput",
            "duplicate_requisition",
            "MAX_REQUISITION_LINES",
            "DuplicateRequisitionInput",
            "duplicate_requisition",
            "DuplicateRequisitionInput",
            "duplicate_requisition",
            "item_etag",
            "requisition_etag",
            "update_draft_line",
            "update_requisition_draft",
            "get_requisition",
            "get_requisition_item",
            "list_requisition_item_resources",
            "list_requisition_items",
            "list_requisition_priorities",
            "list_requisition_transactions",
            "list_requisitions",
        }
        | RECEIVING_COMMANDS
        | RECEIVING_QUERIES
        | COLLABORATION
        | COLLABORATION_QUERIES
        | CELL_HISTORY_QUERIES
        | FULFILMENT
        | APPROVAL
        | REGISTER_QUERIES
        | {"requisition_for_access"}
    )


def test_api_adapters_use_public_and_have_no_direct_model_workflows():
    views = FEATURE_ROOT / "api" / "views.py"
    imports = _imports(views)
    source = views.read_text(encoding="utf-8-sig")
    assert "core.labs.features.procurement" in imports
    assert "core.labs.features.procurement.public" in imports
    # feature-template.md: any layer may import the feature's business exceptions.
    assert "core.labs.models" not in imports
    assert "public." in source
    assert "transaction.atomic" not in source
    assert "class RequisitionItemResourceListCreateAPIView" in source
    assert "class RequisitionTransactionListCreateAPIView" in source
    assert not source.startswith(
        "from rest_framework.request import Request\nfrom rest_framework.response import Response\nfrom"
    )


def test_layer_packages_have_explicit_exports():
    application = {
        "CreateDraftLineInput",
        "CreateRequisitionInput",
        "CreateRequisitionItemInput",
        "CreateRequisitionItemResourceInput",
        "CreateRequisitionTransactionInput",
        "DeleteDraftLineInput",
        "DraftLineInput",
        "RequisitionLineInput",
        "UpdateDraftLineInput",
        "UpdateRequisitionDraftInput",
        "create_draft_line",
        "create_requisition",
        "create_requisition_item",
        "create_requisition_item_resource",
        "create_requisition_transaction",
        "delete_draft_line",
        "MAX_REQUISITION_LINES",
        "DuplicateRequisitionInput",
        "duplicate_requisition",
        "item_etag",
        "requisition_etag",
        "update_draft_line",
        "update_requisition_draft",
    }
    assert (
        _exports(FEATURE_ROOT / "application" / "__init__.py")
        == application | RECEIVING_COMMANDS | COLLABORATION | FULFILMENT | APPROVAL
    )
    # The facade may only re-export what commands.py declares.
    assert set(_exports(FEATURE_ROOT / "application" / "commands.py")) == application
    selectors = (
        {
            "get_requisition",
            "get_requisition_item",
            "list_requisition_item_resources",
            "list_requisition_items",
            "list_requisition_priorities",
            "list_requisition_transactions",
            "list_requisitions",
        }
        | COLLABORATION_QUERIES
        | REGISTER_SELECTORS
    )
    assert set(_exports(FEATURE_ROOT / "queries" / "selectors.py")) == selectors
    assert _exports(
        FEATURE_ROOT / "queries" / "__init__.py"
    ) == selectors | RECEIVING_QUERIES | CELL_HISTORY_QUERIES | {"list_outstanding_lines"} | VISIBILITY_QUERIES | {
        "LineCellChange",
        "ProcurementCashFlowAggregate",
        "aggregate_procurement_cash_flow",
    }


def test_exception_contract_is_stable_and_implementation_free():
    exceptions = FEATURE_ROOT / "exceptions.py"
    assert _exports(exceptions) == {
        "RequisitionAllocationConflict",
        "RequisitionChannelForbidden",
        "RequisitionCollaboratorRejected",
        "RequisitionDraftAccessDenied",
        "RequisitionDraftConflict",
        "RequisitionDraftValidationFailed",
        "RequisitionETagRequired",
        "RequisitionMachineWriteForbidden",
        "RequisitionNotFound",
        "RequisitionPreconditionFailed",
        "RequisitionDocumentConflict",
        "RequisitionDocumentIntegrityFailed",
        "RequisitionDocumentRejected",
        "RequisitionEvidenceRequired",
        "RequisitionLocked",
        "GoodsReceiptConflict",
        "RequisitionTransitionNotAllowed",
        "RequisitionApprovalConflict",
        "RequisitionApprovalDenied",
        "RequisitionApproverRejected",
    }
    assert not any(".application" in module or ".queries" in module for module in _imports(exceptions))


def test_commands_have_frozen_inputs_and_keyword_only_actor():
    commands = _module(FEATURE_ROOT / "application" / "commands.py")
    classes = [node for node in commands.body if isinstance(node, ast.ClassDef)]
    assert {node.name for node in classes} == {
        "CreateDraftLineInput",
        "CreateRequisitionInput",
        "CreateRequisitionItemInput",
        "CreateRequisitionItemResourceInput",
        "CreateRequisitionTransactionInput",
        "DeleteDraftLineInput",
        "DraftLineInput",
        "DuplicateRequisitionInput",
        "RequisitionLineInput",
        "TransferSource",
        "UpdateDraftLineInput",
        "UpdateRequisitionDraftInput",
    }
    for cls in classes:
        assert any(
            isinstance(decorator, ast.Call)
            and isinstance(decorator.func, ast.Name)
            and decorator.func.id == "dataclass"
            and any(
                keyword.arg == "frozen" and isinstance(keyword.value, ast.Constant) and keyword.value.value
                for keyword in decorator.keywords
            )
            for decorator in cls.decorator_list
        )

    functions = [node for node in commands.body if isinstance(node, ast.FunctionDef)]
    assert {node.name for node in functions} >= {
        "create_requisition",
        "create_requisition_item",
        "create_requisition_item_resource",
        "create_requisition_transaction",
    }
    for function in functions:
        if function.name.startswith(("create_", "update_", "delete_")):
            assert "actor" in [argument.arg for argument in function.args.kwonlyargs]


def test_receiving_commands_have_frozen_inputs_and_keyword_only_actor():
    module = _module(FEATURE_ROOT / "application" / "receiving.py")
    for cls in (node for node in module.body if isinstance(node, ast.ClassDef)):
        assert any(
            isinstance(decorator, ast.Call)
            and any(
                keyword.arg == "frozen" and getattr(keyword.value, "value", False) for keyword in decorator.keywords
            )
            for decorator in cls.decorator_list
        ), cls.name
    commands = {
        "record_goods_receipt",
        "revise_requisition_pricing",
        "transition_requisition_status",
        "update_requisition_references",
        "upload_requisition_document",
        "void_goods_receipt",
        "void_requisition_document",
    }
    functions = {node.name: node for node in module.body if isinstance(node, ast.FunctionDef)}
    for name in commands:
        assert "actor" in [argument.arg for argument in functions[name].args.kwonlyargs], name


def test_fulfilment_and_approval_commands_have_frozen_inputs_and_keyword_only_actor():
    for name, commands in (
        ("fulfilment.py", {f for f in FULFILMENT if f[0].islower()}),
        ("approval.py", {"decide_requisition_approval", "request_requisition_approval"}),
    ):
        module = _module(FEATURE_ROOT / "application" / name)
        for cls in (node for node in module.body if isinstance(node, ast.ClassDef) and node.name.endswith("Input")):
            assert any(
                isinstance(decorator, ast.Call)
                and any(
                    keyword.arg == "frozen" and getattr(keyword.value, "value", False)
                    for keyword in decorator.keywords
                )
                for decorator in cls.decorator_list
            ), cls.name
        functions = {node.name: node for node in module.body if isinstance(node, ast.FunctionDef)}
        for command in commands:
            assert "actor" in [argument.arg for argument in functions[command].args.kwonlyargs], command
