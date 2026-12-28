from typing import Any

from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import serializers

from apps.common.document_api import (
    IDEMPOTENCY,
    LIST_PARAMETERS,
    PURCHASE_ORDER_PARAMETER,
    QUOTE_PARAMETER,
    AccountingViewSet,
    CommercialLineInput,
    CommercialLineOutput,
    InvoiceInput,
    InvoiceOutput,
    related,
)
from apps.common.document_services import PURCHASE_INVOICE
from apps.common.json_contract import StrictSerializer
from apps.common.money import ExactDecimalField
from apps.ledger.api import VERSION
from apps.purchase_invoices.models import PurchaseInvoice, PurchaseLandedCost
from apps.purchase_orders.models import PurchaseOrder, PurchaseOrderLine
from apps.purchase_quotes.models import PurchaseQuote
from apps.suppliers.models import Supplier
from apps.taxes.models import TaxCode


class PurchaseInvoiceLineInput(CommercialLineInput):
    purchase_order_line_id = related(PurchaseOrderLine, "purchase_order_line")


class LandedCostInput(StrictSerializer):
    amount = ExactDecimalField(max_digits=24, decimal_places=8)
    description = serializers.CharField(max_length=255, allow_blank=True, default="")
    tax_code_id = related(TaxCode, "tax_code")


class PurchaseInvoiceInput(InvoiceInput):
    party_id = related(Supplier, "party", required=True)
    quote_id = related(PurchaseQuote, "quote")
    purchase_order_id = related(PurchaseOrder, "purchase_order")
    landed_costs: serializers.ListSerializer[Any] = serializers.ListSerializer(child=LandedCostInput(), max_length=30, required=False)
    lines: serializers.ListSerializer[Any] = serializers.ListSerializer(
        child=PurchaseInvoiceLineInput(), max_length=200
    )


class PurchaseInvoiceLineOutput(CommercialLineOutput):
    purchase_order_line_id = serializers.UUIDField(allow_null=True)


class LandedCostOutput(serializers.ModelSerializer):
    tax_code_id = serializers.UUIDField(allow_null=True)

    class Meta:
        model = PurchaseLandedCost
        fields = ["id", "description", "amount", "tax_code_id"]
        read_only_fields = fields


class LandedCostAllocationOutput(PurchaseInvoiceLineOutput):
    landed_cost_id = serializers.UUIDField()
    landed_cost_for_id = serializers.UUIDField()
    inventory_item_name = serializers.CharField(source="landed_cost_for.inventory_item.name")


class PurchaseInvoiceSerializer(InvoiceOutput):
    quote_id = serializers.UUIDField(allow_null=True)
    purchase_order_id = serializers.UUIDField(allow_null=True)
    lines = PurchaseInvoiceLineOutput(source="regular_lines", many=True)
    landed_costs = LandedCostOutput(many=True)
    landed_cost_allocations = LandedCostAllocationOutput(source="allocated_landed_costs", many=True)


@extend_schema_view(
    list=extend_schema(parameters=[*LIST_PARAMETERS, QUOTE_PARAMETER, PURCHASE_ORDER_PARAMETER]),
    create=extend_schema(
        request=PurchaseInvoiceInput, responses={201: PurchaseInvoiceSerializer}, parameters=[IDEMPOTENCY]
    ),
    update=extend_schema(request=PurchaseInvoiceInput, parameters=[VERSION]),
    partial_update=extend_schema(request=PurchaseInvoiceInput, parameters=[VERSION]),
    destroy=extend_schema(parameters=[VERSION]),
)
class PurchaseInvoiceViewSet(AccountingViewSet):
    queryset = PurchaseInvoice.objects.select_related("currency", "party", "physical_document").prefetch_related("lines__landed_cost_for__inventory_item", "landed_costs")
    serializer_class = PurchaseInvoiceSerializer
    input_class = PurchaseInvoiceInput
    resource = "purchase_invoices"
    spec = PURCHASE_INVOICE
