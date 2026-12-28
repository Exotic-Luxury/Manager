from django.db.models import OuterRef
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.common.catalog_api import CatalogViewSet, TenantRelatedField
from apps.common.document_selectors import aggregate_subquery
from apps.common.filters import validate_query
from apps.common.json_contract import StrictModelSerializer
from apps.common.money import ExactDecimalField
from apps.divisions.models import Division
from apps.investments.models import (
    Investment,
    InvestmentMovement,
    InvestmentOperation,
    InvestmentTransaction,
    InvestmentValuation,
)
from apps.investments.services import investment_balance, post_investment, post_valuation, reverse_investment
from apps.ledger.models import Account
from apps.specialized.api import DocumentFields, DocumentOutput, SpecializedViewSet
from apps.specialized.party_api import document_schema
from apps.specialized.selectors import dimension_amount


class InvestmentSerializer(StrictModelSerializer):
    code = serializers.CharField(max_length=64, trim_whitespace=False, allow_blank=True, required=False)
    cost_account_id = TenantRelatedField(source="cost_account", queryset=Account.objects.all())
    valuation_account_id = TenantRelatedField(source="valuation_account", queryset=Account.objects.all())
    realized_account_id = TenantRelatedField(source="realized_account", queryset=Account.objects.all())
    unrealized_account_id = TenantRelatedField(source="unrealized_account", queryset=Account.objects.all())
    division_id = TenantRelatedField(
        source="division", queryset=Division.objects.all(), allow_null=True, required=False
    )
    quantity = serializers.SerializerMethodField()
    cost_base = serializers.SerializerMethodField()
    valuation_base = serializers.SerializerMethodField()
    carrying_base = serializers.SerializerMethodField()

    def _balance(self, obj: Investment):
        if hasattr(obj, "_quantity"):
            return {
                "quantity": obj._quantity,
                "cost_base": getattr(obj, "_cost_base"),
                "valuation_base": getattr(obj, "_valuation_base"),
                "carrying_base": getattr(obj, "_cost_base") + getattr(obj, "_valuation_base"),
            }
        if not hasattr(obj, "_calculated_balance"):
            setattr(obj, "_calculated_balance", investment_balance(obj))
        return getattr(obj, "_calculated_balance")

    def get_quantity(self, obj: Investment) -> str:
        return str(self._balance(obj)["quantity"])

    def get_cost_base(self, obj: Investment) -> str:
        return str(self._balance(obj)["cost_base"])

    def get_valuation_base(self, obj: Investment) -> str:
        return str(self._balance(obj)["valuation_base"])

    def get_carrying_base(self, obj: Investment) -> str:
        return str(self._balance(obj)["carrying_base"])

    class Meta:
        model = Investment
        fields = [
            "id",
            "code",
            "name",
            "description",
            "cost_account_id",
            "valuation_account_id",
            "realized_account_id",
            "unrealized_account_id",
            "division_id",
            "is_active",
            "quantity",
            "cost_base",
            "valuation_base",
            "carrying_base",
            "version",
        ]
        read_only_fields = ["id", "quantity", "cost_base", "valuation_base", "carrying_base", "version"]


class InvestmentBalance(serializers.Serializer):
    quantity = serializers.DecimalField(max_digits=None, decimal_places=8)
    cost_base = serializers.DecimalField(max_digits=None, decimal_places=8)
    valuation_base = serializers.DecimalField(max_digits=None, decimal_places=8)
    carrying_base = serializers.DecimalField(max_digits=None, decimal_places=8)


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("code", str)]))
class InvestmentViewSet(CatalogViewSet):
    queryset = Investment.objects.all()
    serializer_class = InvestmentSerializer
    resource = "investments"
    exact_fields = ("code",)

    def get_queryset(self):
        queryset = super().get_queryset()
        if getattr(self, "action", None) in ("list", "retrieve"):
            movements = InvestmentMovement.objects.filter(
                business_id=OuterRef("business_id"), investment_id=OuterRef("pk"),
                posting_line__posting__is_finalized=True,
            )
            queryset = queryset.annotate(
                _quantity=aggregate_subquery(movements, "investment_id", "quantity"),
                _cost_base=dimension_amount("investment", "cost_account_id"),
                _valuation_base=dimension_amount("investment", "valuation_account_id"),
            )
        return queryset

    @extend_schema(responses=InvestmentBalance, parameters=[OpenApiParameter("as_of", str)])
    @action(detail=True, methods=["get"])
    def balance(self, request, **kwargs):
        validate_query(request, {"as_of"})
        cutoff = (
            serializers.DateField().run_validation(request.query_params["as_of"])
            if "as_of" in request.query_params
            else None
        )
        return Response(InvestmentBalance(investment_balance(self.get_object(), cutoff)).data)


class InvestmentInput(DocumentFields):
    investment_id = TenantRelatedField(source="investment", queryset=Investment.objects.all())
    operation = serializers.ChoiceField(choices=InvestmentOperation.choices)
    quantity = ExactDecimalField(max_digits=24, decimal_places=8, min_value=0)
    amount_base = ExactDecimalField(max_digits=24, decimal_places=8, min_value=0)
    offset_account_id = TenantRelatedField(source="offset_account", queryset=Account.objects.all())


class InvestmentOutput(DocumentOutput):
    investment_id = serializers.UUIDField()
    investment_name = serializers.CharField(source="investment.name")
    offset_account_id = serializers.UUIDField()

    class Meta:
        model = InvestmentTransaction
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
            "investment_id",
            "investment_name",
            "offset_account_id",
            "operation",
            "quantity",
            "amount_base",
            "historical_cost_base",
            "released_valuation_base",
        ]
        read_only_fields = fields


@document_schema(InvestmentInput, InvestmentOutput, ("reference", "investment_id"))
class InvestmentTransactionViewSet(SpecializedViewSet):
    queryset = InvestmentTransaction.objects.select_related("investment", "source")
    serializer_class = InvestmentOutput
    input_class = InvestmentInput
    resource = "investments"
    kind = "investment_transaction"
    post_handler = staticmethod(post_investment)
    reverse_handler = staticmethod(reverse_investment)
    exact_fields = ("reference", "investment_id")


class ValuationInput(DocumentFields):
    investment_id = TenantRelatedField(source="investment", queryset=Investment.objects.all())
    market_price_base = ExactDecimalField(max_digits=24, decimal_places=8, min_value=0)


class ValuationOutput(DocumentOutput):
    investment_id = serializers.UUIDField()
    investment_name = serializers.CharField(source="investment.name")

    class Meta:
        model = InvestmentValuation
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
            "investment_id",
            "investment_name",
            "market_price_base",
            "market_value_base",
            "variation_base",
        ]
        read_only_fields = fields


@document_schema(ValuationInput, ValuationOutput, ("reference", "investment_id"))
class InvestmentValuationViewSet(SpecializedViewSet):
    queryset = InvestmentValuation.objects.select_related("investment", "source")
    serializer_class = ValuationOutput
    input_class = ValuationInput
    resource = "investments"
    kind = "investment_valuation"
    post_handler = staticmethod(post_valuation)
    reverse_handler = staticmethod(reverse_investment)
    exact_fields = ("reference", "investment_id")
