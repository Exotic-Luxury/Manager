from typing import Any

from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.common.catalog_api import CatalogViewSet, TenantRelatedField
from apps.common.filters import validate_query
from apps.common.json_contract import StrictModelSerializer, StrictSerializer
from apps.common.money import ExactDecimalField
from apps.divisions.models import Division
from apps.ledger.models import Account
from apps.specialized.api import DocumentFields, DocumentOutput, SpecializedViewSet
from apps.specialized.asset_models import AssetCatalog
from apps.specialized.asset_services import (
    acquire,
    balances,
    depreciation_suggestion,
    dispose,
    periodic_expense,
    reverse_asset_document,
)
from apps.specialized.selectors import dimension_amount


class AssetSerializer(StrictModelSerializer):
    item_code = serializers.CharField(max_length=64, trim_whitespace=False, allow_blank=True, required=False)
    cost_account_id = TenantRelatedField(source="cost_account", queryset=Account.objects.all())
    accumulated_account_id = TenantRelatedField(source="accumulated_account", queryset=Account.objects.all())
    expense_account_id = TenantRelatedField(source="expense_account", queryset=Account.objects.all())
    disposal_account_id = TenantRelatedField(source="disposal_account", queryset=Account.objects.all())
    division_id = TenantRelatedField(
        source="division", queryset=Division.objects.all(), allow_null=True, required=False
    )
    annual_rate = ExactDecimalField(
        max_digits=12, decimal_places=6, min_value=0, max_value=100, required=False
    )
    residual_base = ExactDecimalField(max_digits=24, decimal_places=8, min_value=0, required=False)
    cost_base = serializers.SerializerMethodField()
    accumulated_base = serializers.SerializerMethodField()
    carrying_base = serializers.SerializerMethodField()

    def _balance(self, obj: AssetCatalog) -> dict[str, Any]:
        if hasattr(obj, "_cost_base"):
            cost = obj._cost_base
            accumulated = -getattr(obj, "_accumulated_net")
            return {"cost_base": cost, "accumulated_base": accumulated, "carrying_base": cost - accumulated}
        if not hasattr(obj, "_calculated_balance"):
            obj._calculated_balance = balances(obj)  # type: ignore[attr-defined]
        return obj._calculated_balance  # type: ignore[attr-defined]

    def get_cost_base(self, obj: AssetCatalog) -> str:
        return str(self._balance(obj)["cost_base"])

    def get_accumulated_base(self, obj: AssetCatalog) -> str:
        return str(self._balance(obj)["accumulated_base"])

    def get_carrying_base(self, obj: AssetCatalog) -> str:
        return str(self._balance(obj)["carrying_base"])

    class Meta:
        fields = [
            "id",
            "item_code",
            "name",
            "description",
            "cost_account_id",
            "accumulated_account_id",
            "expense_account_id",
            "disposal_account_id",
            "division_id",
            "method",
            "annual_rate",
            "residual_base",
            "is_active",
            "cost_base",
            "accumulated_base",
            "carrying_base",
            "version",
        ]
        read_only_fields = ["id", "version", "cost_base", "accumulated_base", "carrying_base"]


class AssetBalanceOutput(serializers.Serializer):
    cost_base = serializers.DecimalField(max_digits=None, decimal_places=8)
    accumulated_base = serializers.DecimalField(max_digits=None, decimal_places=8)
    carrying_base = serializers.DecimalField(max_digits=None, decimal_places=8)


class SuggestionOutput(serializers.Serializer):
    amount_base = serializers.DecimalField(max_digits=None, decimal_places=8)


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("item_code", str)]))
class AssetViewSet(CatalogViewSet):
    exact_fields = ("item_code",)

    def get_queryset(self):
        queryset = super().get_queryset()
        if getattr(self, "action", None) in ("list", "retrieve"):
            kind = "fixed_asset" if self.resource == "fixed_assets" else "intangible_asset"
            queryset = queryset.annotate(
                _cost_base=dimension_amount(kind, "cost_account_id"),
                _accumulated_net=dimension_amount(kind, "accumulated_account_id"),
            )
        return queryset

    @extend_schema(responses=AssetBalanceOutput, parameters=[OpenApiParameter("as_of", str)])
    @action(detail=True, methods=["get"])
    def balance(self, request, **kwargs):
        validate_query(request, {"as_of"})
        as_of = (
            serializers.DateField().run_validation(request.query_params["as_of"])
            if "as_of" in request.query_params
            else timezone.localdate()
        )
        return Response(AssetBalanceOutput(balances(self.get_object(), as_of)).data)

    @extend_schema(
        responses=SuggestionOutput,
        parameters=[OpenApiParameter("date_from", str), OpenApiParameter("date_to", str)],
    )
    @action(detail=True, methods=["get"])
    def suggestion(self, request, **kwargs):
        validate_query(request, {"date_from", "date_to"})
        start = serializers.DateField().run_validation(request.query_params.get("date_from"))
        end = serializers.DateField().run_validation(request.query_params.get("date_to"))
        return Response(
            SuggestionOutput({"amount_base": depreciation_suggestion(self.get_object(), start, end)}).data
        )


class AcquisitionFields(DocumentFields):
    offset_account_id = TenantRelatedField(source="offset_account", queryset=Account.objects.all())
    amount_base = ExactDecimalField(max_digits=24, decimal_places=8, min_value=0)


class DisposalFields(DocumentFields):
    proceeds_account_id = TenantRelatedField(
        source="proceeds_account", queryset=Account.objects.all(), allow_null=True, required=False
    )
    proceeds_base = ExactDecimalField(max_digits=24, decimal_places=8, min_value=0)


class AssetTransactionOutput(DocumentOutput):
    asset_id = serializers.UUIDField()
    asset_name = serializers.CharField(source="asset.name")

    class Meta:
        fields = [
            "id",
            "reference",
            "document_date",
            "description",
            "status",
            "asset_id",
            "asset_name",
            "total_base",
            "version",
            "posting_id",
            "reversal_id",
        ]
        read_only_fields = fields


class AcquisitionViewSet(SpecializedViewSet):
    post_handler = staticmethod(acquire)
    reverse_handler = staticmethod(reverse_asset_document)
    exact_fields = ("reference", "asset_id")


class DisposalViewSet(SpecializedViewSet):
    post_handler = staticmethod(dispose)
    reverse_handler = staticmethod(reverse_asset_document)
    exact_fields = ("reference", "asset_id")


class AssetPeriodicLineInput(StrictSerializer):
    line_id = serializers.UUIDField(required=False, allow_null=True)
    amount_base = ExactDecimalField(max_digits=24, decimal_places=8, min_value=0)
    division_id = TenantRelatedField(
        source="division", queryset=Division.objects.all(), allow_null=True, required=False
    )


class AssetPeriodicLineOutput(serializers.ModelSerializer):
    asset_id = serializers.UUIDField()
    asset_name = serializers.CharField(source="asset.name")
    division_id = serializers.UUIDField(allow_null=True)

    class Meta:
        fields = ["id", "asset_id", "asset_name", "division_id", "amount_base"]
        read_only_fields = fields


class AssetPeriodicOutput(DocumentOutput):
    class Meta:
        fields = [
            "id",
            "reference",
            "document_date",
            "description",
            "status",
            "total_base",
            "version",
            "posting_id",
            "reversal_id",
            "lines",
        ]
        read_only_fields = fields


class AssetPeriodicViewSet(SpecializedViewSet):
    post_handler = staticmethod(periodic_expense)
    reverse_handler = staticmethod(reverse_asset_document)
