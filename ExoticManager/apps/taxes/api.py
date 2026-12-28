from __future__ import annotations

from typing import Any, cast
from uuid import UUID

from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers, status, viewsets
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.businesses.access import get_business, require_module
from apps.common.catalog_api import CatalogViewSet, TenantRelatedField, TenantViewSet
from apps.common.json_contract import StrictModelSerializer, StrictSerializer
from apps.common.money import ExactDecimalField
from apps.currencies.models import BusinessCurrency
from apps.ledger.models import Account, AccountRole
from apps.taxes.models import TaxCode, TaxComponent, TaxMode, TaxRate
from apps.taxes.services import calculate_tax, publish_rate
from apps.users.models import User


class TaxCodeSerializer(StrictModelSerializer):
    class Meta:
        model = TaxCode
        fields = ["id", "code", "name", "is_active", "version"]
        read_only_fields = ["id", "version"]


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("code", str)]))
class TaxCodeViewSet(CatalogViewSet):
    queryset = TaxCode.objects.all()
    serializer_class = TaxCodeSerializer
    resource = "taxes"
    exact_fields = ("code",)


class TaxComponentInput(StrictSerializer):
    name = serializers.CharField(max_length=120)
    percentage = ExactDecimalField(max_digits=12, decimal_places=6)
    account_id = TenantRelatedField(
        source="account",
        queryset=Account.objects.filter(role=AccountRole.TAX),
        required=False,
        allow_null=True,
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if attrs["percentage"] != 0 and attrs.get("account") is None:
            raise serializers.ValidationError("Un componente distinto de cero requiere cuenta contable.")
        return attrs


class TaxRateInput(StrictSerializer):
    tax_code_id = TenantRelatedField(source="tax_code", queryset=TaxCode.objects.all())
    effective_date = serializers.DateField()
    mode = serializers.ChoiceField(choices=TaxMode.choices)
    reverse_charge = serializers.BooleanField(default=False)
    components: serializers.ListSerializer[Any] = serializers.ListSerializer(
        child=TaxComponentInput(), max_length=20
    )


class TaxComponentSerializer(serializers.ModelSerializer):
    account_id = serializers.UUIDField(allow_null=True)

    class Meta:
        model = TaxComponent
        fields = ["id", "name", "percentage", "account_id", "position"]
        read_only_fields = fields


class TaxRateSerializer(serializers.ModelSerializer):
    tax_code_id = serializers.UUIDField()
    tax_code_name = serializers.CharField(source="tax_code.name")
    components = TaxComponentSerializer(many=True)

    class Meta:
        model = TaxRate
        fields = [
            "id",
            "tax_code_id",
            "tax_code_name",
            "effective_date",
            "mode",
            "reverse_charge",
            "components",
            "version",
        ]
        read_only_fields = fields


@extend_schema_view(create=extend_schema(request=TaxRateInput, responses={201: TaxRateSerializer}))
class TaxRateViewSet(TenantViewSet, viewsets.ModelViewSet):
    queryset = (
        TaxRate.objects.filter(is_finalized=True).select_related("tax_code").prefetch_related("components")
    )
    serializer_class = TaxRateSerializer
    resource = "taxes"
    http_method_names = ["get", "post", "head", "options"]

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = TaxRateInput(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        rate = publish_rate(
            business=self.business(write=True), actor=cast(User, request.user), **serializer.validated_data
        )
        return Response(self.get_serializer(rate).data, status=status.HTTP_201_CREATED)


class TaxCalculationInput(StrictSerializer):
    tax_code_id = TenantRelatedField(source="tax_code", queryset=TaxCode.objects.all())
    currency_id = TenantRelatedField(source="currency", queryset=BusinessCurrency.objects.all())
    effective_date = serializers.DateField()
    amount = ExactDecimalField(max_digits=24, decimal_places=8)
    amount_includes_tax = serializers.BooleanField(default=False)


class TaxCalculationComponent(serializers.Serializer):
    name = serializers.CharField()
    percentage = serializers.CharField()
    amount = serializers.CharField()
    account_id = serializers.UUIDField(allow_null=True)


class TaxCalculationResult(serializers.Serializer):
    rate_id = serializers.UUIDField()
    base_amount = serializers.CharField()
    tax_amount = serializers.CharField()
    total_amount = serializers.CharField()
    reverse_charge = serializers.BooleanField()
    currency_code = serializers.CharField()
    components = TaxCalculationComponent(many=True)


class TaxCalculationView(APIView):
    access_module = "taxes"
    @extend_schema(request=TaxCalculationInput, responses=TaxCalculationResult)
    def post(self, request: Request, business_id: UUID) -> Response:
        user = cast(User, request.user)
        business = get_business(user, business_id)
        require_module(user, business, "taxes")
        serializer = TaxCalculationInput(data=request.data, context={"view": self})
        serializer.is_valid(raise_exception=True)
        return Response(calculate_tax(business=business, **serializer.validated_data))
