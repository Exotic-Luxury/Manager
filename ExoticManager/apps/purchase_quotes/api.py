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
from apps.common.document_services import PURCHASE_QUOTE
from apps.ledger.api import VERSION
from apps.purchase_quotes.models import PurchaseQuote
from apps.suppliers.models import Supplier


class PurchaseQuoteInput(CommercialInput):
    party_id = related(Supplier, "party", required=True)
    expected_date = serializers.DateField(required=False, allow_null=True)


class PurchaseQuoteSerializer(QuoteOutput):
    pass


@extend_schema_view(
    list=extend_schema(parameters=[*LIST_PARAMETERS, WORKFLOW_PARAMETER]),
    create=extend_schema(
        request=PurchaseQuoteInput, responses={201: PurchaseQuoteSerializer}, parameters=[IDEMPOTENCY]
    ),
    update=extend_schema(request=PurchaseQuoteInput, parameters=[VERSION]),
    partial_update=extend_schema(request=PurchaseQuoteInput, parameters=[VERSION]),
    destroy=extend_schema(parameters=[VERSION]),
)
class PurchaseQuoteViewSet(OrderViewSet):
    queryset = PurchaseQuote.objects.select_related("currency", "party").prefetch_related("lines")
    serializer_class = PurchaseQuoteSerializer
    input_class = PurchaseQuoteInput
    resource = "purchase_quotes"
    spec = PURCHASE_QUOTE
