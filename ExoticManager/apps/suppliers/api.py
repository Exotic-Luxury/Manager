from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers

from apps.common.catalog_api import CatalogViewSet, TenantRelatedField
from apps.common.json_contract import StrictModelSerializer
from apps.common.pagination import IndexedCatalogPagination
from apps.currencies.models import BusinessCurrency
from apps.divisions.models import Division
from apps.ledger.models import Account, AccountRole
from apps.suppliers.models import Supplier


class SupplierSerializer(StrictModelSerializer):
    code = serializers.CharField(max_length=255, trim_whitespace=False, allow_blank=True, required=False)
    currency_id = TenantRelatedField(
        source="currency", queryset=BusinessCurrency.objects.all(), allow_null=True, required=False
    )
    control_account_id = TenantRelatedField(
        source="control_account",
        queryset=Account.objects.filter(role=AccountRole.PAYABLE),
        allow_null=True,
        required=False,
    )
    division_id = TenantRelatedField(
        source="division", queryset=Division.objects.all(), allow_null=True, required=False
    )

    class Meta:
        model = Supplier
        fields = [
            "id",
            "code",
            "name",
            "email",
            "phone",
            "billing_address",
            "tax_identifier",
            "payment_terms_days",
            "currency_id",
            "control_account_id",
            "division_id",
            "is_active",
            "version",
        ]
        read_only_fields = ["id", "version"]


@extend_schema_view(
    list=extend_schema(parameters=[OpenApiParameter("code", str, description="Coincidencia exacta.")])
)
class SupplierViewSet(CatalogViewSet):
    pagination_class = IndexedCatalogPagination
    queryset = Supplier.objects.all()
    serializer_class = SupplierSerializer
    resource = "suppliers"
    exact_fields = ("code",)
