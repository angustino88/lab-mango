"""Authenticated collaboration without access to payments or asset allocations."""

from drf_api_contracts import OperationContract, ResponseContract
from rest_framework import serializers

from core.common.api.correlation import get_request_id
from core.common.api.permissions import PermissionClasses
from core.common.api.summary_serializers import embedded_resource
from core.labs.features.base import CommandAPIView
from core.labs.features.procurement import public
from core.users.public import LabsAccessPolicy, LabsPermission

from .serializers import (
    DraftLineInputSerializer,
    PurchaseDraftHeaderOutputSerializer,
    PurchaseItemDetailSerializer,
    PurchasePriorityOptionSerializer,
)

WORKSPACE_ACCESS: PermissionClasses = [
    LabsAccessPolicy.of(
        "PurchaseWorkspaceAccess", read=LabsPermission.DASHBOARD_READ, write=LabsPermission.DASHBOARD_READ
    )
]


class WorkspaceLineInputSerializer(DraftLineInputSerializer):
    # Check priority eligibility in the command after checking access to the order.
    def validate(self, attrs):
        return attrs


class PurchaseWorkspaceInput(serializers.Serializer):
    workspace_action = serializers.ChoiceField(
        source="action", choices=["sync", "share", "add", "edit", "delete", "export"]
    )
    username = serializers.CharField(max_length=150, required=False)
    role = serializers.ChoiceField(choices=["editor", "viewer", "remove"], required=False)
    version = serializers.IntegerField(min_value=1, required=False)
    item_id = serializers.IntegerField(min_value=1, required=False)
    line = WorkspaceLineInputSerializer(required=False)

    def validate(self, attrs):
        required = {
            "sync": (),
            "share": ("username", "role"),
            "add": ("version", "line"),
            "edit": ("item_id", "version", "line"),
            "delete": ("item_id", "version"),
            "export": ("version",),
        }
        missing = [field for field in required[attrs["action"]] if field not in attrs]
        if missing:
            raise serializers.ValidationError(dict.fromkeys(missing, "Required for this action."))
        return attrs


class PurchaseMemberSerializer(serializers.Serializer):
    username = serializers.CharField(source="user.username")
    role = serializers.CharField()


class PurchaseActivitySerializer(serializers.Serializer):
    actor = serializers.CharField()
    action = serializers.CharField()
    occurred_at = serializers.DateTimeField()
    item_id = serializers.IntegerField(allow_null=True)


@embedded_resource
class WorkspaceOrderSerializer(PurchaseDraftHeaderOutputSerializer):
    pass


@embedded_resource
class WorkspaceLineSerializer(PurchaseItemDetailSerializer):
    purpose = serializers.CharField(read_only=True, allow_null=True)
    unit = serializers.CharField(read_only=True, allow_null=True)


@embedded_resource
class WorkspacePrioritySerializer(PurchasePriorityOptionSerializer):
    pass


class PurchaseWorkspaceSerializer(serializers.Serializer):
    order = WorkspaceOrderSerializer()
    role = serializers.CharField()
    item_count = serializers.IntegerField()
    lines = WorkspaceLineSerializer(many=True, allow_null=True)
    members = PurchaseMemberSerializer(many=True)
    online = serializers.ListField(child=serializers.CharField())
    activity = PurchaseActivitySerializer(many=True)
    priorities = WorkspacePrioritySerializer(many=True)


class SharedOrderSerializer(serializers.Serializer):
    purchase = WorkspaceOrderSerializer()
    role = serializers.CharField()


class SharedOrdersSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    orders = SharedOrderSerializer(many=True)


class SharedPageSerializer(serializers.Serializer):
    page = serializers.IntegerField(min_value=1, max_value=1000000, default=1)


class SharedOrdersAPIView(CommandAPIView):
    schema_tags = ("Procurement",)
    permission_classes = WORKSPACE_ACCESS
    get_contract = OperationContract(
        query=SharedPageSerializer,
        success=ResponseContract.success("SharedOrders", SharedOrdersSerializer),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request, *args, **kwargs):
        query = SharedPageSerializer(data=request.query_params)
        if not query.is_valid():
            return self.respond_problem("bad_request", code="invalid_query", errors=query.errors)
        response = self.respond(public.shared_orders(actor=self.acting_user, **query.validated_data))
        response["Cache-Control"] = "private, no-store"
        return response


class PurchaseWorkspaceAPIView(CommandAPIView):
    schema_tags = ("Procurement",)
    permission_classes = WORKSPACE_ACCESS
    post_contract = OperationContract(
        request=PurchaseWorkspaceInput,
        success=ResponseContract.success("PurchaseWorkspace", PurchaseWorkspaceSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        conflict=ResponseContract.conflict(),
        not_found=ResponseContract.not_found(),
        precondition_failed=ResponseContract.problem(412),
    )

    def handle_post(self, request, purchase_id, *args, **kwargs):
        serializer, error = self.validate_request(serializer_class=PurchaseWorkspaceInput)
        if error is not None:
            return error
        assert serializer is not None
        response = self._execute(
            lambda: public.workspace(
                actor=self.acting_user,
                purchase_id=purchase_id,
                data=serializer.validated_data,
                request_id=get_request_id(request),
            )
        )
        response["Cache-Control"] = "private, no-store"
        return response
