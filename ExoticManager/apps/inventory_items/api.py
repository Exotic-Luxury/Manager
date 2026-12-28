from typing import cast

from django.db.models import Prefetch
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.businesses.access import module_access
from apps.common.catalog_api import CatalogViewSet, TenantRelatedField
from apps.common.filters import exact_value, validate_query
from apps.common.json_contract import StrictModelSerializer
from apps.common.money import ExactDecimalField
from apps.common.pagination import IndexedCatalogPagination
from apps.inventory_items.manual_api import (
    InventoryAdjustmentInput,
    InventoryAdjustmentOutput,
    InventoryAdjustmentReverseInput,
    UnitCostInput,
    UnitCostOutput,
)
from apps.inventory_items.manual_services import adjust_inventory_value, create_unit_cost, reverse_adjustment
from apps.inventory_items.models import InventoryItem, StockCostAllocation, StockCostLayer
from apps.inventory_items.valuation_api import InventoryValuationOutput, StockCostLayerOutput, valued_items
from apps.ledger.models import Account, AccountKind, AccountRole
from apps.taxes.models import TaxCode
from apps.users.models import User


class InventoryItemSerializer(StrictModelSerializer):
    item_code = serializers.CharField(max_length=255, trim_whitespace=False, allow_blank=True, required=False)
    sales_price = ExactDecimalField(max_digits=24, decimal_places=10, required=False)
    purchase_price = ExactDecimalField(max_digits=24, decimal_places=10, required=False)
    sales_account_id = TenantRelatedField(
        source="sales_account",
        queryset=Account.objects.filter(group__kind=AccountKind.INCOME),
        allow_null=True,
        required=False,
    )
    inventory_account_id = TenantRelatedField(
        source="inventory_account",
        queryset=Account.objects.filter(role=AccountRole.INVENTORY),
        allow_null=True,
        required=False,
    )
    cost_account_id = TenantRelatedField(
        source="cost_account", queryset=Account.objects.filter(group__kind=AccountKind.EXPENSE, role=AccountRole.GENERAL),
        allow_null=True, required=False,
    )
    tax_code_id = TenantRelatedField(
        source="tax_code", queryset=TaxCode.objects.all(), allow_null=True, required=False
    )

    class Meta:
        model = InventoryItem
        fields = [
            "id",
            "item_code",
            "name",
            "unit_name",
            "valuation_method",
            "sales_price",
            "purchase_price",
            "sales_account_id",
            "inventory_account_id",
            "cost_account_id",
            "tax_code_id",
            "is_active",
            "version",
        ]
        read_only_fields = ["id", "version"]


@extend_schema_view(
    list=extend_schema(parameters=[OpenApiParameter("item_code", str, description="Coincidencia exacta.")])
)
class InventoryItemViewSet(CatalogViewSet):
    pagination_class = IndexedCatalogPagination
    queryset = InventoryItem.objects.all()
    serializer_class = InventoryItemSerializer
    resource = "inventory_items"
    exact_fields = ("item_code",)


    @extend_schema(responses=InventoryValuationOutput(many=True), parameters=[
        OpenApiParameter("item_code", str), OpenApiParameter("as_of", str),
    ])
    @action(detail=False, methods=["get"])
    def valuation(self, request, **kwargs):
        validate_query(request, {"page", "page_size", "item_code", "as_of"})
        day = serializers.DateField().run_validation(request.query_params["as_of"]) if "as_of" in request.query_params else timezone.localdate()
        rows = self.get_queryset()
        if "item_code" in request.query_params:
            rows = rows.filter(item_code__exact=exact_value(request, "item_code"))
        page = self.paginate_queryset(valued_items(rows, day))
        return self.get_paginated_response(InventoryValuationOutput(page, many=True).data)

    @extend_schema(responses=StockCostLayerOutput(many=True))
    @action(detail=True, methods=["get"])
    def cost_movements(self, request, **kwargs):
        item = self.get_object()
        validate_query(request, {"page", "page_size"})
        allocations = StockCostAllocation.objects.select_related("lot_layer__purchase_line__document", "lot_layer__credit_note_line__document", "lot_layer__production_line__document", "lot_layer__opening_item__opening_balance").order_by("lot_layer__ordinal")
        rows = StockCostLayer.objects.filter(business=item.business, inventory_item=item).select_related(
            "purchase_line__document", "sales_line__document", "write_off_line__document", "credit_note_line__document", "debit_note_line__document", "production_line__document", "opening_item__opening_balance", "manual_unit_cost", "adjustment", "return_of").prefetch_related(
                Prefetch("fifo_allocations", queryset=allocations)).order_by("-ordinal")
        page = self.paginate_queryset(rows)
        allowed = {grant.code for grant in module_access(request.user, item.business)}
        return self.get_paginated_response(StockCostLayerOutput(page, many=True, context={"allowed": allowed}).data)

    @extend_schema(responses=UnitCostOutput(many=True))
    @action(detail=True, methods=["get"])
    def unit_costs(self, request, **kwargs):
        item = self.get_object()
        validate_query(request, {"page", "page_size"})
        page = self.paginate_queryset(item.unit_costs.filter(legacy_reference_only=False))
        return self.get_paginated_response(UnitCostOutput(page, many=True).data)

    @extend_schema(request=UnitCostInput, responses={201: UnitCostOutput})
    @unit_costs.mapping.post
    def create_unit_cost(self, request, **kwargs):
        item = self.get_object()
        serializer = UnitCostInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        record = create_unit_cost(actor=request.user, business=item.business, item_id=item.pk, **serializer.validated_data)
        return Response(UnitCostOutput(record).data, status=201)

    def adjustment_context(self, item):
        return {"allowed": {grant.code for grant in module_access(cast(User, self.request.user), item.business)}}

    @extend_schema(responses=InventoryAdjustmentOutput(many=True))
    @action(detail=True, methods=["get"])
    def adjustments(self, request, **kwargs):
        item = self.get_object()
        validate_query(request, {"page", "page_size"})
        records = item.value_adjustments.prefetch_related("stockcostlayer_set").order_by("-effective_date", "-created_at", "id")
        page = self.paginate_queryset(records)
        return self.get_paginated_response(InventoryAdjustmentOutput(page, many=True, context=self.adjustment_context(item)).data)

    @extend_schema(request=InventoryAdjustmentInput, responses={201: InventoryAdjustmentOutput})
    @adjustments.mapping.post
    def create_adjustment(self, request, **kwargs):
        item = self.get_object()
        serializer = InventoryAdjustmentInput(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        record = adjust_inventory_value(actor=request.user, business=item.business, item_id=item.pk, **serializer.validated_data)
        return Response(InventoryAdjustmentOutput(record, context=self.adjustment_context(item)).data, status=201)

    @extend_schema(request=InventoryAdjustmentReverseInput, responses=InventoryAdjustmentOutput)
    @action(detail=True, methods=["post"], url_path="adjustments/<uuid:adjustment_id>/reverse")
    def reverse_adjustment(self, request, adjustment_id, **kwargs):
        item = self.get_object()
        serializer = InventoryAdjustmentReverseInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        record = reverse_adjustment(actor=request.user, business=item.business, item_id=item.pk, adjustment_id=adjustment_id, **serializer.validated_data)
        return Response(InventoryAdjustmentOutput(record, context=self.adjustment_context(item)).data)
