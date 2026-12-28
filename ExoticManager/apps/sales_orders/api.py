from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers

from apps.common.document_api import (
    IDEMPOTENCY,
    LIST_PARAMETERS,
    QUOTE_PARAMETER,
    WORKFLOW_PARAMETER,
    CommercialInput,
    OrderOutput,
    OrderViewSet,
    related,
)
from apps.common.document_services import SALES_ORDER
from apps.customers.models import Customer
from apps.ledger.api import VERSION
from apps.sales_orders.models import SalesOrder
from apps.sales_quotes.models import SalesQuote


class SalesOrderInput(CommercialInput):
    party_id = related(Customer, "party", required=True)
    quote_id = related(SalesQuote, "quote")
    expected_date = serializers.DateField(required=False, allow_null=True)


class SalesOrderSerializer(OrderOutput):
    pass


@extend_schema_view(
    list=extend_schema(parameters=[*LIST_PARAMETERS, QUOTE_PARAMETER, WORKFLOW_PARAMETER]),
    create=extend_schema(
        request=SalesOrderInput, responses={201: SalesOrderSerializer}, parameters=[IDEMPOTENCY]
    ),
    update=extend_schema(request=SalesOrderInput, parameters=[VERSION]),
    partial_update=extend_schema(request=SalesOrderInput, parameters=[VERSION]),
    destroy=extend_schema(parameters=[VERSION]),
)
class SalesOrderViewSet(OrderViewSet):
    queryset = SalesOrder.objects.select_related("currency", "party").prefetch_related("lines")
    serializer_class = SalesOrderSerializer
    input_class = SalesOrderInput
    resource = "sales_orders"
    spec = SALES_ORDER
