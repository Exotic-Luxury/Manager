from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers

from apps.common.catalog_api import CatalogViewSet, TenantRelatedField
from apps.common.json_contract import StrictModelSerializer
from apps.common.money import ExactDecimalField
from apps.common.pagination import IndexedCatalogPagination
from apps.ledger.models import Account, AccountKind
from apps.non_inventory_items.models import NonInventoryItem
from apps.taxes.models import TaxCode


class NonInventoryItemSerializer(StrictModelSerializer):
    code = serializers.CharField(max_length=255, trim_whitespace=False, allow_blank=True, required=False)
    sales_price = ExactDecimalField(max_digits=24, decimal_places=10, required=False)
    purchase_price = ExactDecimalField(max_digits=24, decimal_places=10, required=False)
    sales_account_id = TenantRelatedField(
        source="sales_account",
        queryset=Account.objects.filter(group__kind=AccountKind.INCOME),
        allow_null=True,
        required=False,
    )
    purchase_account_id = TenantRelatedField(
        source="purchase_account",
        queryset=Account.objects.filter(group__kind__in=[AccountKind.ASSET, AccountKind.EXPENSE]),
        allow_null=True,
        required=False,
    )
    tax_code_id = TenantRelatedField(
        source="tax_code", queryset=TaxCode.objects.all(), allow_null=True, required=False
    )

    class Meta:
        model = NonInventoryItem
        fields = [
            "id",
            "code",
            "name",
            "unit_name",
            "sales_price",
            "purchase_price",
            "sales_account_id",
            "purchase_account_id",
            "tax_code_id",
            "is_active",
            "version",
        ]
        read_only_fields = ["id", "version"]


@extend_schema_view(
    list=extend_schema(parameters=[OpenApiParameter("code", str, description="Coincidencia exacta.")])
)
class NonInventoryItemViewSet(CatalogViewSet):
    pagination_class = IndexedCatalogPagination
    queryset = NonInventoryItem.objects.all()
    serializer_class = NonInventoryItemSerializer
    resource = "non_inventory_items"
    exact_fields = ("code",)
