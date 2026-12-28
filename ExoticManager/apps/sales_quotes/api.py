from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers

from apps.common.document_api import (
    IDEMPOTENCY,
    LIST_PARAMETERS,
    WORKFLOW_PARAMETER,
    CommercialInput,
    OrderViewSet,
    QuoteOutput,
    related,
)
from apps.common.document_services import SALES_QUOTE
from apps.customers.models import Customer
from apps.ledger.api import VERSION
from apps.sales_quotes.models import SalesQuote


class SalesQuoteInput(CommercialInput):
    party_id = related(Customer, "party", required=True)
    expected_date = serializers.DateField(required=False, allow_null=True)


class SalesQuoteSerializer(QuoteOutput):
    pass


@extend_schema_view(
    list=extend_schema(parameters=[*LIST_PARAMETERS, WORKFLOW_PARAMETER]),
    create=extend_schema(
        request=SalesQuoteInput, responses={201: SalesQuoteSerializer}, parameters=[IDEMPOTENCY]
    ),
    update=extend_schema(request=SalesQuoteInput, parameters=[VERSION]),
    partial_update=extend_schema(request=SalesQuoteInput, parameters=[VERSION]),
    destroy=extend_schema(parameters=[VERSION]),
)
class SalesQuoteViewSet(OrderViewSet):
    queryset = SalesQuote.objects.select_related("currency", "party").prefetch_related("lines")
    serializer_class = SalesQuoteSerializer
    input_class = SalesQuoteInput
    resource = "sales_quotes"
    spec = SALES_QUOTE
