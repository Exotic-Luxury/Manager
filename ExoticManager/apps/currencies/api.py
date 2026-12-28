from typing import cast
from uuid import UUID

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.businesses.access import request_business, require_module
from apps.common.catalog_api import CatalogViewSet, TenantRelatedField
from apps.common.json_contract import StrictModelSerializer
from apps.common.money import ExactDecimalField
from apps.currencies.models import BusinessCurrency, Currency, ExchangeRate
from apps.users.models import User


class CurrencySerializer(serializers.ModelSerializer):
    class Meta:
        model = Currency
        fields = ["code", "name", "decimal_places"]


class CurrencyCatalogView(APIView):
    access_module = "currencies"
    @extend_schema(responses=CurrencySerializer(many=True))
    def get(self, request: Request, business_id: UUID) -> Response:
        user = cast(User, request.user)
        require_module(user, request_business(request, business_id), "currencies")
        return Response(CurrencySerializer(Currency.objects.all(), many=True).data)


class BusinessCurrencySerializer(StrictModelSerializer):
    currency_code = serializers.PrimaryKeyRelatedField(source="currency", queryset=Currency.objects.all())
    name = serializers.CharField(source="currency.name", read_only=True)
    decimal_places = serializers.IntegerField(source="currency.decimal_places", read_only=True)
    is_base = serializers.BooleanField(read_only=True)

    class Meta:
        model = BusinessCurrency
        fields = ["id", "currency_code", "name", "decimal_places", "is_active", "is_base", "version"]
        read_only_fields = ["id", "version"]


class BusinessCurrencyViewSet(CatalogViewSet):
    queryset = BusinessCurrency.objects.select_related("currency", "business")
    serializer_class = BusinessCurrencySerializer
    resource = "currencies"


class ExchangeRateSerializer(StrictModelSerializer):
    currency_id = TenantRelatedField(source="currency", queryset=BusinessCurrency.objects.all())
    currency_code = serializers.CharField(source="currency.currency_id", read_only=True)
    rate_to_base = ExactDecimalField(max_digits=24, decimal_places=12)

    class Meta:
        model = ExchangeRate
        fields = ["id", "currency_id", "currency_code", "effective_date", "rate_to_base", "version"]
        read_only_fields = ["id", "version"]


class ExchangeRateViewSet(CatalogViewSet):
    queryset = ExchangeRate.objects.select_related("currency")
    serializer_class = ExchangeRateSerializer
    resource = "currencies"
