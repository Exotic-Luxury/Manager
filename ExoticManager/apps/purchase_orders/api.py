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
from apps.common.document_services import PURCHASE_ORDER
from apps.ledger.api import VERSION
from apps.purchase_orders.models import PurchaseOrder
from apps.purchase_quotes.models import PurchaseQuote
from apps.suppliers.models import Supplier


class PurchaseOrderInput(CommercialInput):
    party_id = related(Supplier, "party", required=True)
    quote_id = related(PurchaseQuote, "quote")
    expected_date = serializers.DateField(required=False, allow_null=True)


class PurchaseOrderSerializer(OrderOutput):
    pass


@extend_schema_view(
    list=extend_schema(parameters=[*LIST_PARAMETERS, QUOTE_PARAMETER, WORKFLOW_PARAMETER]),
    create=extend_schema(
        request=PurchaseOrderInput, responses={201: PurchaseOrderSerializer}, parameters=[IDEMPOTENCY]
    ),
    update=extend_schema(request=PurchaseOrderInput, parameters=[VERSION]),
    partial_update=extend_schema(request=PurchaseOrderInput, parameters=[VERSION]),
    destroy=extend_schema(parameters=[VERSION]),
)
class PurchaseOrderViewSet(OrderViewSet):
    queryset = PurchaseOrder.objects.select_related("currency", "party").prefetch_related("lines")
    serializer_class = PurchaseOrderSerializer
    input_class = PurchaseOrderInput
    resource = "purchase_orders"
    spec = PURCHASE_ORDER
