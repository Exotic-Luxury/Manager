from decimal import Decimal
from typing import Any

from django.db.models import OuterRef, Prefetch, Subquery
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers

from apps.common.catalog_api import TenantRelatedField
from apps.common.json_contract import StrictSerializer
from apps.common.money import ExactDecimalField
from apps.divisions.models import Division
from apps.inventory_items.models import InventoryItem, StockCostLayer
from apps.inventory_locations.models import InventoryLocation
from apps.ledger.api import VERSION
from apps.ledger.models import Account, AccountRole
from apps.production_orders.models import LineKind, ProductionOrder, ProductionOrderLine
from apps.production_orders.services import post, reverse
from apps.specialized.api import DocumentFields, DocumentOutput, SpecializedViewSet


class ProductionLineInput(StrictSerializer):
    kind = serializers.ChoiceField(choices=LineKind.choices)
    inventory_item_id = TenantRelatedField(source="inventory_item", queryset=InventoryItem.objects.filter(is_active=True), required=False, allow_null=True)
    quantity = ExactDecimalField(max_digits=24, decimal_places=10, default=Decimal(0))
    account_id = TenantRelatedField(source="account", queryset=Account.objects.filter(is_active=True, role=AccountRole.GENERAL), required=False, allow_null=True)
    amount_base = ExactDecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    division_id = TenantRelatedField(source="division", queryset=Division.objects.all(), required=False, allow_null=True)


class ProductionInput(DocumentFields):
    location_id = TenantRelatedField(source="location", queryset=InventoryLocation.objects.filter(is_active=True))
    lines: serializers.ListSerializer[Any] = serializers.ListSerializer(child=ProductionLineInput(), min_length=1, max_length=200)


class ProductionLineOutput(serializers.ModelSerializer):
    inventory_item_id = serializers.UUIDField(allow_null=True)
    inventory_item_name = serializers.CharField(source="inventory_item.name", allow_null=True)
    account_id = serializers.UUIDField(allow_null=True)
    division_id = serializers.UUIDField(allow_null=True)
    cost_base = serializers.SerializerMethodField()

    def get_cost_base(self, line: ProductionOrderLine) -> str:
        if line.kind == LineKind.OVERHEAD:
            return str(line.amount_base)
        if hasattr(line, "_cost_base"):
            return str(abs(line._cost_base) if line._cost_base is not None else Decimal(0))
        layer = StockCostLayer.objects.filter(production_line=line, reversal_of__isnull=True).first()
        return str(abs(layer.value_base) if layer else Decimal(0))

    class Meta:
        model = ProductionOrderLine
        fields = ["id", "position", "kind", "inventory_item_id", "inventory_item_name", "quantity", "account_id", "amount_base", "division_id", "cost_base"]
        read_only_fields = fields


class ProductionOutput(DocumentOutput):
    location_id = serializers.UUIDField()
    location_name = serializers.CharField(source="location.name")
    lines = ProductionLineOutput(many=True)

    class Meta:
        model = ProductionOrder
        fields = ["id", "reference", "document_date", "description", "status", "location_id", "location_name", "total_base", "posting_id", "reversal_id", "lines", "version"]
        read_only_fields = fields


@extend_schema_view(
    create=extend_schema(request=ProductionInput, responses={201: ProductionOutput}),
    update=extend_schema(request=ProductionInput, responses=ProductionOutput, parameters=[VERSION]),
    partial_update=extend_schema(request=ProductionInput, responses=ProductionOutput, parameters=[VERSION]),
    destroy=extend_schema(parameters=[VERSION]),
    list=extend_schema(parameters=[OpenApiParameter("reference", str, description="Coincidencia exacta.")]),
)
class ProductionViewSet(SpecializedViewSet):
    queryset = ProductionOrder.objects.select_related("location", "source").prefetch_related(
        Prefetch(
            "lines",
            queryset=ProductionOrderLine.objects.select_related("inventory_item").annotate(
                _cost_base=Subquery(
                    StockCostLayer.objects.filter(
                        production_line_id=OuterRef("pk"), reversal_of__isnull=True,
                    ).values("value_base")[:1]
                ),
            ),
        ),
    )
    serializer_class = ProductionOutput
    input_class = ProductionInput
    line_model = ProductionOrderLine
    kind = "production_order"
    resource = "production_orders"
    post_handler = staticmethod(post)
    reverse_handler = staticmethod(reverse)
