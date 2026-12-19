from drf_api_contracts import OperationContract, ResponseContract
from rest_framework.request import Request
from rest_framework.response import Response

from core.common.api.api_views import AppListAPIView
from core.common.api.pagination import PageNumberQuerySerializer
from core.common.api.strict_json import StrictObjectJSONParser
from core.labs.features.base import CommandAPIView
from core.labs.features.base.access import FINANCE_ACCESS
from core.labs.features.base.contract_docs import DocumentedProblemsMixin
from core.labs.features.base.declared_query import DeclaredQueryMixin
from core.labs.features.base.idempotency import OPTIONAL_IDEMPOTENCY_KEY, IdempotentCreateMixin
from core.labs.features.expense import public
from core.labs.features.expense.api.serializers import (
    ExpenseCreateSerializer,
    ExpenseListQuerySerializer,
    ExpensePaymentSerializer,
    ExpensePaymentWriteSerializer,
    ExpenseSerializer,
    ExpenseWriteSerializer,
    FinancialReportItemSerializer,
    FinancialReportItemsQuerySerializer,
    FinancialReportQuerySerializer,
    FinancialReportResponseSerializer,
    RoomExpenseListQuerySerializer,
)
from core.labs.features.expense.public import (
    CreateExpenseInput,
    CreateExpensePaymentInput,
)
from core.labs.models.finance import PaymentTransactionType


class ExpenseAPIView(DeclaredQueryMixin, DocumentedProblemsMixin, AppListAPIView, CommandAPIView):
    # Reads and writes: lab coordinators and admins (owner decision 2026-11-11), and API keys.
    permission_classes = FINANCE_ACCESS
    # Writes take one strict JSON object (audit E-02): form and multipart bodies are 415.
    parser_classes = [StrictObjectJSONParser]


class ExpenseListCreateAPIView(IdempotentCreateMixin, ExpenseAPIView):
    """List and create expense obligations for any supported lab resource (room, station, bench, equipment, license)."""

    schema_tags = ("Expenses",)
    get_contract = OperationContract(
        query=ExpenseListQuerySerializer,
        success=ResponseContract.paginated("ExpenseList", ExpenseSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )
    post_contract = OperationContract(
        request=ExpenseCreateSerializer,
        success=ResponseContract.created("Expense", ExpenseSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
        parameters=[OPTIONAL_IDEMPOTENCY_KEY],
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        query_data, error = self.validate_query()
        if error is not None:
            return error
        params = dict(query_data or {})
        return self._execute(
            lambda: public.list_expenses(
                resource_kind=params.get("resource_kind"),
                resource_id=params.get("resource_id"),
                expense_type=params.get("expense_type"),
                billing_period=params.get("billing_period"),
            )
        )

    def handle_post(self, request: Request, *args, **kwargs) -> Response:
        serializer, error = self.validate_request(serializer_class=ExpenseCreateSerializer)
        if error is not None:
            return error
        command = CreateExpenseInput(**serializer.validated_data)
        return self._execute(lambda: public.create_expense(command, actor=self.acting_user))


class RoomExpenseListCreateAPIView(IdempotentCreateMixin, ExpenseAPIView):
    """List and create expense obligations for a room."""

    schema_tags = ("Expenses",)
    get_contract = OperationContract(
        query=RoomExpenseListQuerySerializer,
        success=ResponseContract.paginated("RoomExpenseList", ExpenseSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )
    post_contract = OperationContract(
        request=ExpenseWriteSerializer,
        success=ResponseContract.created("RoomExpense", ExpenseSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
        parameters=[OPTIONAL_IDEMPOTENCY_KEY],
    )

    def handle_get(self, request: Request, room_id: int, *args, **kwargs) -> Response:
        query_data, error = self.validate_query()
        if error is not None:
            return error
        params = dict(query_data or {})
        return self._execute(
            lambda: public.list_room_expenses(
                room_id=room_id,
                expense_type=params.get("expense_type"),
                billing_period=params.get("billing_period"),
            )
        )

    def handle_post(self, request: Request, room_id: int, *args, **kwargs) -> Response:
        serializer, error = self.validate_request(serializer_class=ExpenseWriteSerializer)
        if error is not None:
            return error
        command = CreateExpenseInput(room_id=room_id, **serializer.validated_data)
        return self._execute(lambda: public.create_expense(command, actor=self.acting_user))


class ExpensePaymentListCreateAPIView(IdempotentCreateMixin, ExpenseAPIView):
    """List and record payments or refunds against an expense."""

    schema_tags = ("Expenses",)
    get_contract = OperationContract(
        query=PageNumberQuerySerializer,
        success=ResponseContract.paginated("ExpensePaymentList", ExpensePaymentSerializer),
        not_found=ResponseContract.not_found(),
    )
    post_contract = OperationContract(
        request=ExpensePaymentWriteSerializer,
        success=ResponseContract.created("ExpensePayment", ExpensePaymentSerializer),
        bad_request=ResponseContract.bad_request(),
        validation_error=ResponseContract.problem(422),
        not_found=ResponseContract.not_found(),
        conflict=ResponseContract.conflict(),
        parameters=[OPTIONAL_IDEMPOTENCY_KEY],
    )

    def handle_get(self, request: Request, expense_id: int, *args, **kwargs) -> Response:
        _, error = self.validate_query()
        if error is not None:
            return error
        return self._execute(lambda: public.list_expense_payments(expense_id=expense_id))

    def handle_post(self, request: Request, expense_id: int, *args, **kwargs) -> Response:
        serializer, error = self.validate_request(serializer_class=ExpensePaymentWriteSerializer)
        if error is not None:
            return error
        # ``transaction_type`` is optional on the wire and defaults to a payment, as the schema says.
        values = {"transaction_type": PaymentTransactionType.PAYMENT, **serializer.validated_data}
        command = CreateExpensePaymentInput(expense_id=expense_id, **values)
        return self._execute(lambda: public.create_expense_payment(command, actor=self.acting_user))


class FinancialReportAPIView(ExpenseAPIView):
    """Aggregate financial report and expenditure metrics across lab facilities."""

    schema_tags = ("Expenses",)
    get_contract = OperationContract(
        query=FinancialReportQuerySerializer,
        success=ResponseContract.success("FinancialReport", FinancialReportResponseSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        query_data, error = self.validate_query()
        if error is not None:
            return error
        params = dict(query_data or {})
        return self._execute(lambda: public.get_financial_report(**params))


class RoomFinancialReportAPIView(ExpenseAPIView):
    """Aggregate financial report for a specific laboratory room."""

    schema_tags = ("Expenses",)
    get_contract = OperationContract(
        query=FinancialReportQuerySerializer,
        success=ResponseContract.success("RoomFinancialReport", FinancialReportResponseSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request: Request, room_id: int, *args, **kwargs) -> Response:
        query_data, error = self.validate_query()
        if error is not None:
            return error
        params = dict(query_data or {})
        params["room_id"] = room_id
        return self._execute(lambda: public.get_financial_report(**params))


class FinancialReportItemsAPIView(ExpenseAPIView):
    """The expense rows of the financial report, a page at a time, newest start date first (audit E-08)."""

    schema_tags = ("Expenses",)
    get_contract = OperationContract(
        query=FinancialReportItemsQuerySerializer,
        success=ResponseContract.paginated("FinancialReportItemList", FinancialReportItemSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request: Request, *args, **kwargs) -> Response:
        query_data, error = self.validate_query()
        if error is not None:
            return error
        params = _report_filters(query_data)
        return self._execute(lambda: public.list_financial_report_items(**params))


class RoomFinancialReportItemsAPIView(ExpenseAPIView):
    """The expense rows of a room's financial report, a page at a time (audit E-08)."""

    schema_tags = ("Expenses",)
    get_contract = OperationContract(
        query=FinancialReportItemsQuerySerializer,
        success=ResponseContract.paginated("RoomFinancialReportItemList", FinancialReportItemSerializer),
        bad_request=ResponseContract.bad_request(),
        not_found=ResponseContract.not_found(),
    )

    def handle_get(self, request: Request, room_id: int, *args, **kwargs) -> Response:
        query_data, error = self.validate_query()
        if error is not None:
            return error
        params = _report_filters(query_data)
        params["room_id"] = room_id
        return self._execute(lambda: public.list_financial_report_items(**params))


def _report_filters(query_data) -> dict:
    params = dict(query_data or {})
    params.pop("page", None)
    params.pop("page_size", None)
    return params


__all__ = [
    "ExpenseListCreateAPIView",
    "ExpensePaymentListCreateAPIView",
    "FinancialReportAPIView",
    "FinancialReportItemsAPIView",
    "RoomExpenseListCreateAPIView",
    "RoomFinancialReportAPIView",
    "RoomFinancialReportItemsAPIView",
]
