from typing import cast

from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.businesses.access import require_module
from apps.common.catalog_api import CatalogViewSet, TenantRelatedField
from apps.common.json_contract import StrictModelSerializer, StrictSerializer
from apps.common.money import ExactDecimalField
from apps.inventory_items.models import InventoryItem
from apps.inventory_kits.models import InventoryKit, InventoryKitComponent
from apps.inventory_kits.services import expand_kit
from apps.ledger.models import Account, AccountKind, AccountRole
from apps.taxes.models import TaxCode
from apps.users.models import User


class KitSerializer(StrictModelSerializer):
    item_code = serializers.CharField(max_length=255, trim_whitespace=False, allow_blank=True, required=False)
    sales_price = ExactDecimalField(max_digits=24, decimal_places=10, required=False)
    sales_account_id = TenantRelatedField(source="sales_account", queryset=Account.objects.filter(group__kind=AccountKind.INCOME, role=AccountRole.GENERAL, is_active=True))
    tax_code_id = TenantRelatedField(source="tax_code", queryset=TaxCode.objects.all(), required=False, allow_null=True)

    class Meta:
        model = InventoryKit
        fields = ["id", "name", "item_code", "unit_name", "description", "sales_price", "sales_account_id", "tax_code_id", "is_active", "version"]
        read_only_fields = ["id", "version"]


class ComponentSerializer(StrictModelSerializer):
    kit_id = TenantRelatedField(source="kit", queryset=InventoryKit.objects.all())
    inventory_item_id = TenantRelatedField(source="inventory_item", queryset=InventoryItem.objects.filter(is_active=True))
    inventory_item_name = serializers.CharField(source="inventory_item.name", read_only=True)
    kit_name = serializers.CharField(source="kit.name", read_only=True)
    quantity = ExactDecimalField(max_digits=24, decimal_places=10)

    class Meta:
        model = InventoryKitComponent
        fields = ["id", "kit_id", "kit_name", "inventory_item_id", "inventory_item_name", "quantity", "version"]
        read_only_fields = ["id", "kit_name", "inventory_item_name", "version"]


class ExpandInput(StrictSerializer):
    quantity = ExactDecimalField(max_digits=24, decimal_places=10)
    unit_price = ExactDecimalField(max_digits=24, decimal_places=10, required=False)


class ExpandedLine(serializers.Serializer):
    inventory_item_id = serializers.UUIDField(source="inventory_item.pk", allow_null=True, default=None)
    account_id = serializers.UUIDField(source="account.pk")
    tax_code_id = serializers.UUIDField(source="tax_code.pk", allow_null=True, default=None)
    description = serializers.CharField()
    quantity = serializers.DecimalField(max_digits=24, decimal_places=10)
    unit_price = serializers.DecimalField(max_digits=24, decimal_places=10)


class ExpandOutput(serializers.Serializer):
    lines = ExpandedLine(many=True)


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("item_code", str, description="Coincidencia exacta.")]))
class KitViewSet(CatalogViewSet):
    read_actions = ("expand",)
    queryset = InventoryKit.objects.select_related("sales_account", "tax_code")
    serializer_class = KitSerializer
    resource = "inventory_kits"
    exact_fields = ("item_code",)

    @extend_schema(request=ExpandInput, responses=ExpandOutput)
    @action(detail=True, methods=["post"])
    def expand(self, request, **kwargs):
        kit = self.get_object()
        require_module(cast(User, request.user), kit.business, "inventory_items")
        serializer = ExpandInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(ExpandOutput({"lines": expand_kit(kit, **serializer.validated_data)}).data)


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("kit_id", str)]))
class KitComponentViewSet(CatalogViewSet):
    queryset = InventoryKitComponent.objects.select_related("kit", "inventory_item")
    serializer_class = ComponentSerializer
    resource = "inventory_kits"
    exact_fields = ("kit_id",)
