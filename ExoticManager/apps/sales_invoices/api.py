from typing import Any

from django.db.models import OuterRef, QuerySet, Subquery, Sum
from drf_spectacular.utils import extend_schema, extend_schema_field, extend_schema_view
from rest_framework import serializers

from apps.common.document_api import (
    IDEMPOTENCY,
    LIST_PARAMETERS,
    QUOTE_PARAMETER,
    SALES_ORDER_PARAMETER,
    AccountingViewSet,
    CommercialLineInput,
    CommercialLineOutput,
    InvoiceInput,
    InvoiceOutput,
    related,
)
from apps.common.document_services import SALES_INVOICE
from apps.customers.models import Customer
from apps.inventory_items.models import StockCostLayer
from apps.ledger.api import VERSION
from apps.sales_invoices.models import SalesInvoice
from apps.sales_orders.models import SalesOrder, SalesOrderLine
from apps.sales_quotes.models import SalesQuote


class SalesInvoiceLineInput(CommercialLineInput):
    sales_order_line_id = related(SalesOrderLine, "sales_order_line")


class SalesInvoiceInput(InvoiceInput):
    party_id = related(Customer, "party", required=True)
    quote_id = related(SalesQuote, "quote")
    sales_order_id = related(SalesOrder, "sales_order")
    lines: serializers.ListSerializer[Any] = serializers.ListSerializer(
        child=SalesInvoiceLineInput(), max_length=200
    )


class SalesInvoiceLineOutput(CommercialLineOutput):
    sales_order_line_id = serializers.UUIDField(allow_null=True)


class SalesInvoiceSerializer(InvoiceOutput):
    quote_id = serializers.UUIDField(allow_null=True)
    sales_order_id = serializers.UUIDField(allow_null=True)
    lines = SalesInvoiceLineOutput(many=True)
    inventory_cost_base = serializers.SerializerMethodField()
    inventory_cost_posting_id = serializers.SerializerMethodField()

    def valuation(self, obj):
        if hasattr(obj, "_inventory_cost_base"):
            return obj._inventory_cost_base, obj._inventory_cost_posting_id
        layers = StockCostLayer.objects.filter(sales_line__document=obj, reversal_of__isnull=True)
        value = layers.aggregate(value=Sum("value_base"))["value"]
        posting = layers.filter(posting__isnull=False).values_list("posting_id", flat=True).first()
        obj._inventory_cost_base = value
        obj._inventory_cost_posting_id = posting
        return value, posting

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_inventory_cost_base(self, obj) -> str | None:
        value, _ = self.valuation(obj)
        return format(-value, "f") if value is not None else None

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_inventory_cost_posting_id(self, obj) -> str | None:
        _, posting = self.valuation(obj)
        return str(posting) if posting else None


@extend_schema_view(
    list=extend_schema(parameters=[*LIST_PARAMETERS, QUOTE_PARAMETER, SALES_ORDER_PARAMETER]),
    create=extend_schema(
        request=SalesInvoiceInput, responses={201: SalesInvoiceSerializer}, parameters=[IDEMPOTENCY]
    ),
    update=extend_schema(request=SalesInvoiceInput, parameters=[VERSION]),
    partial_update=extend_schema(request=SalesInvoiceInput, parameters=[VERSION]),
    destroy=extend_schema(parameters=[VERSION]),
)
class SalesInvoiceViewSet(AccountingViewSet):
    queryset = SalesInvoice.objects.select_related("currency", "party", "physical_document").prefetch_related("lines")
    serializer_class = SalesInvoiceSerializer
    input_class = SalesInvoiceInput
    resource = "sales_invoices"
    spec = SALES_INVOICE


    def get_queryset(self) -> QuerySet:
        query = super().get_queryset()
        if getattr(self, "swagger_fake_view", False) or self.action not in ("list", "retrieve"):
            return query
        costs = StockCostLayer.objects.filter(sales_line__document_id=OuterRef("pk"),
            reversal_of__isnull=True).order_by().values("sales_line__document_id").annotate(value=Sum("value_base"))
        return query.annotate(
            _inventory_cost_base=Subquery(costs.values("value")[:1]),
            _inventory_cost_posting_id=Subquery(StockCostLayer.objects.filter(
                sales_line__document_id=OuterRef("pk"), reversal_of__isnull=True, posting__isnull=False
            ).order_by("ordinal").values("posting_id")[:1]),
        )
