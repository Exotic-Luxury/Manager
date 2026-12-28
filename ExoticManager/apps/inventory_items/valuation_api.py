from datetime import date
from decimal import Decimal, localcontext
from typing import Any

from django.db.models import DecimalField, Exists, F, OuterRef, QuerySet, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.inventory_items.models import StockCostAllocation, StockCostLayer, StockMovement, ValuationMethod
from apps.ledger.models import PostingLine
from apps.purchase_invoices.models import PurchaseInvoiceLine
from apps.sales_invoices.models import SalesInvoiceLine

ZERO = Decimal(0)


def valued_items(queryset: QuerySet, day: date) -> QuerySet:
    layers = StockCostLayer.objects.filter(inventory_item_id=OuterRef("pk"), effective_date__lte=day).order_by("-ordinal")
    physical = StockMovement.objects.filter(inventory_item_id=OuterRef("pk"), effective_date__lte=day).order_by().values(
        "inventory_item_id").annotate(total=Sum("quantity")).values("total")
    account_layers = StockCostLayer.objects.filter(
        business_id=OuterRef("business_id"), inventory_account_id=OuterRef("inventory_account_id"),
        effective_date__lte=day).order_by().values("inventory_account_id").annotate(total=Sum("value_base")).values("total")
    ledger = PostingLine.objects.filter(
        business_id=OuterRef("business_id"), account_id=OuterRef("inventory_account_id"),
        posting__is_finalized=True, posting__effective_date__lte=day).order_by().values("account_id").annotate(
            total=Sum(F("debit_base") - F("credit_base"))).values("total")

    def amount(query: QuerySet) -> Coalesce:
        return Coalesce(Subquery(query[:1]), Value(ZERO), output_field=DecimalField(max_digits=34, decimal_places=10))

    return queryset.select_related("business").annotate(
        physical_quantity=amount(physical),
        owned_quantity=amount(layers.values("balance_quantity")),
        value_base=amount(layers.values("balance_value_base")),
        _account_value=amount(account_layers),
        _ledger_value=amount(ledger),
        _legacy_purchase=Exists(PurchaseInvoiceLine.objects.filter(
            inventory_item_id=OuterRef("pk"), document__source__unvalued_inventory__isnull=False,
            document__document_date__lte=day)),
        _legacy_sale=Exists(SalesInvoiceLine.objects.filter(
            inventory_item_id=OuterRef("pk"), document__source__unvalued_inventory__isnull=False,
            document__document_date__lte=day)),
    ).order_by("item_code", "id")


class InventoryValuationOutput(serializers.Serializer):
    id = serializers.UUIDField()
    item_code = serializers.CharField()
    name = serializers.CharField()
    unit_name = serializers.CharField()
    valuation_method = serializers.ChoiceField(choices=ValuationMethod.choices)
    physical_quantity = serializers.DecimalField(max_digits=None, decimal_places=10)
    owned_quantity = serializers.SerializerMethodField()
    value_base = serializers.SerializerMethodField()
    average_cost_base = serializers.SerializerMethodField()
    currency_code = serializers.CharField(source="business.currency_code")
    reconciliation_required = serializers.SerializerMethodField()

    @extend_schema_field(serializers.BooleanField())
    def get_reconciliation_required(self, obj: Any) -> bool:
        return obj._legacy_purchase or obj._legacy_sale or obj._account_value != obj._ledger_value

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_owned_quantity(self, obj: Any) -> str | None:
        return None if self.get_reconciliation_required(obj) else format(obj.owned_quantity, "f")

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_value_base(self, obj: Any) -> str | None:
        return None if self.get_reconciliation_required(obj) else format(obj.value_base, "f")

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_average_cost_base(self, obj: Any) -> str | None:
        if self.get_reconciliation_required(obj) or not obj.owned_quantity:
            return None
        with localcontext() as context:
            context.prec = 64
            return format((obj.value_base / obj.owned_quantity).quantize(Decimal("0.0000000001")), "f")


class FifoAllocationOutput(serializers.Serializer):
    lot_layer_id = serializers.UUIDField()
    effective_date = serializers.DateField(source="lot_layer.effective_date")
    quantity = serializers.DecimalField(max_digits=24,decimal_places=10)
    value_base = serializers.DecimalField(max_digits=24,decimal_places=8)
    purchase_document_id = serializers.SerializerMethodField()
    purchase_reference = serializers.SerializerMethodField()
    credit_note_document_id = serializers.SerializerMethodField()
    credit_note_reference = serializers.SerializerMethodField()
    production_document_id = serializers.SerializerMethodField()
    production_reference = serializers.SerializerMethodField()
    opening_document_id = serializers.SerializerMethodField()
    opening_reference = serializers.SerializerMethodField()

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_purchase_document_id(self,obj: StockCostAllocation) -> str | None:
        line = obj.lot_layer.purchase_line
        return str(line.document_id) if line and "purchase_invoices" in self.context["allowed"] else None

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_purchase_reference(self,obj: StockCostAllocation) -> str | None:
        line = obj.lot_layer.purchase_line
        return line.document.reference if line and "purchase_invoices" in self.context["allowed"] else None


    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_credit_note_document_id(self,obj: StockCostAllocation) -> str | None:
        line = obj.lot_layer.credit_note_line
        return str(line.document_id) if line and "credit_notes" in self.context["allowed"] else None

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_credit_note_reference(self,obj: StockCostAllocation) -> str | None:
        line = obj.lot_layer.credit_note_line
        return line.document.reference if line and "credit_notes" in self.context["allowed"] else None


    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_production_document_id(self, obj: StockCostAllocation) -> str | None:
        line = obj.lot_layer.production_line
        return str(line.document_id) if line and "production_orders" in self.context["allowed"] else None

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_production_reference(self, obj: StockCostAllocation) -> str | None:
        line = obj.lot_layer.production_line
        return line.document.reference if line and "production_orders" in self.context["allowed"] else None


    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_opening_document_id(self, obj: StockCostAllocation) -> str | None:
        item = obj.lot_layer.opening_item
        return str(item.opening_balance_id) if item and "opening_balances" in self.context["allowed"] else None

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_opening_reference(self, obj: StockCostAllocation) -> str | None:
        item = obj.lot_layer.opening_item
        return item.opening_balance.reference if item and "opening_balances" in self.context["allowed"] else None


class StockCostLayerOutput(serializers.Serializer):
    id = serializers.UUIDField()
    ordinal = serializers.IntegerField()
    effective_date = serializers.DateField()
    quantity = serializers.DecimalField(max_digits=24, decimal_places=10)
    value_base = serializers.DecimalField(max_digits=24, decimal_places=8)
    balance_quantity = serializers.DecimalField(max_digits=34, decimal_places=10)
    balance_value_base = serializers.DecimalField(max_digits=34, decimal_places=8)
    is_reversal = serializers.SerializerMethodField()
    resource = serializers.SerializerMethodField()
    document_id = serializers.SerializerMethodField()
    reference = serializers.SerializerMethodField()
    posting_id = serializers.SerializerMethodField()
    fifo_allocations = FifoAllocationOutput(many=True, read_only=True)
    manual_unit_cost_base = serializers.DecimalField(source="manual_unit_cost.unit_cost_base", max_digits=24, decimal_places=10, allow_null=True, default=None)
    adjustment_id = serializers.UUIDField(allow_null=True)
    return_of_id = serializers.UUIDField(allow_null=True)

    def source_document(self, obj: StockCostLayer) -> tuple[str, Any]:
        if obj.credit_note_line is not None:
            return "credit_notes", obj.credit_note_line.document
        if obj.debit_note_line is not None:
            return "debit_notes", obj.debit_note_line.document
        if obj.opening_item is not None:
            return "opening_balances", obj.opening_item.opening_balance
        if obj.production_line is not None:
            return "production_orders", obj.production_line.document
        if obj.adjustment is not None:
            return "inventory_items", obj.inventory_item
        if obj.purchase_line is not None:
            return "purchase_invoices", obj.purchase_line.document
        if obj.sales_line is not None:
            return "sales_invoices", obj.sales_line.document
        assert obj.write_off_line is not None
        return "inventory_write_offs", obj.write_off_line.document

    @extend_schema_field(serializers.BooleanField())
    def get_is_reversal(self, obj: StockCostLayer) -> bool:
        return obj.reversal_of_id is not None

    @extend_schema_field(serializers.CharField())
    def get_resource(self, obj: StockCostLayer) -> str:
        return self.source_document(obj)[0]

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_document_id(self, obj: StockCostLayer) -> str | None:
        resource, doc = self.source_document(obj)
        return str(doc.pk) if resource in self.context["allowed"] else None

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_reference(self, obj: StockCostLayer) -> str | None:
        resource, doc = self.source_document(obj)
        if obj.adjustment is not None:
            return obj.adjustment.reason
        return doc.reference if resource in self.context["allowed"] else None

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_posting_id(self, obj: StockCostLayer) -> str | None:
        return str(obj.posting_id) if obj.posting_id and "ledger" in self.context["allowed"] else None
