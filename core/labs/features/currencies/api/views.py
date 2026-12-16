from drf_api_contracts import OperationContract, ResponseContract

from core.labs.features.base import FeatureAPIView
from core.labs.features.base.access import ORGANIZATION_ACCESS
from core.labs.features.currencies import public
from core.labs.features.currencies.api.serializers import CurrencyOptionSerializer, CurrencyOptionsQuerySerializer


class CurrencyOptionsAPIView(FeatureAPIView):
    """The currencies requisitions, expenses and finance reports may use, default first (admin-managed list)."""

    schema_tags = ("Currencies",)
    # A lookup every Labs role reads, like departments and groups: forms and reports need it.
    permission_classes = ORGANIZATION_ACCESS
    get_contract = OperationContract(
        query=CurrencyOptionsQuerySerializer,
        success=ResponseContract.success("CurrencyOptions", CurrencyOptionSerializer, many=True),
        bad_request=ResponseContract.bad_request(),
    )

    def handle_get(self, request, *args, **kwargs):
        query = CurrencyOptionsQuerySerializer(data=request.query_params, context={"request": request})
        if not query.is_valid():
            return self.respond_problem("bad_request", code="invalid_query", errors=query.errors)
        include_inactive = query.validated_data.get("include_inactive") == "true"
        # The success contract serializes the options with ``CurrencyOptionSerializer``.
        return self.respond(public.list_currencies(include_inactive=include_inactive), many=True)
