from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers

from apps.common.catalog_api import CatalogViewSet, TenantRelatedField
from apps.common.json_contract import StrictModelSerializer
from apps.common.money import ExactDecimalField
from apps.currencies.models import BusinessCurrency
from apps.divisions.models import Division
from apps.ledger.models import Account
from apps.projects.models import Project
from apps.specialized.api import DocumentFields, DocumentOutput, SpecializedViewSet
from apps.specialized.selectors import dimension_amount
from apps.specialized.services import reverse_specialized
from apps.specialized.subledger_models import Side, SubledgerAccount
from apps.specialized.subledger_services import balance, post_subledger


class SubledgerSerializer(StrictModelSerializer):
    code = serializers.CharField(max_length=64, trim_whitespace=False, allow_blank=True, required=False)
    control_account_id = TenantRelatedField(source="control_account", queryset=Account.objects.all())
    currency_id = TenantRelatedField(source="currency", queryset=BusinessCurrency.objects.all())
    division_id = TenantRelatedField(
        source="division", queryset=Division.objects.all(), allow_null=True, required=False
    )
    balance = serializers.SerializerMethodField()
    balance_base = serializers.SerializerMethodField()

    def _balance(self, obj: SubledgerAccount):
        if hasattr(obj, "_native_net"):
            return {"balance": obj._native_net, "balance_base": getattr(obj, "_base_net")}
        if not hasattr(obj, "_calculated_balance"):
            setattr(obj, "_calculated_balance", balance(obj))
        return getattr(obj, "_calculated_balance")

    def get_balance(self, obj: SubledgerAccount) -> str:
        return str(self._balance(obj)["balance"])

    def get_balance_base(self, obj: SubledgerAccount) -> str:
        return str(self._balance(obj)["balance_base"])

    class Meta:
        fields = [
            "id",
            "code",
            "name",
            "control_account_id",
            "currency_id",
            "division_id",
            "is_active",
            "balance",
            "balance_base",
            "version",
        ]
        read_only_fields = ["id", "balance", "balance_base", "version"]


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("code", str)]))
class SubledgerViewSet(CatalogViewSet):
    exact_fields = ("code",)

    def get_queryset(self):
        queryset = super().get_queryset()
        if getattr(self, "action", None) in ("list", "retrieve"):
            kind = "capital_account" if self.resource == "capital_accounts" else "special_account"
            queryset = queryset.annotate(
                _native_net=dimension_amount(kind, "control_account_id", native=True),
                _base_net=dimension_amount(kind, "control_account_id"),
            )
        return queryset


class SubledgerInput(DocumentFields):
    offset_account_id = TenantRelatedField(source="offset_account", queryset=Account.objects.all())
    side = serializers.ChoiceField(choices=Side.choices)
    amount = ExactDecimalField(max_digits=24, decimal_places=8, min_value=0)
    division_id = TenantRelatedField(
        source="division", queryset=Division.objects.all(), allow_null=True, required=False
    )
    project_id = TenantRelatedField(
        source="project", queryset=Project.objects.all(), allow_null=True, required=False
    )


class SubledgerOutput(DocumentOutput):
    account_id = serializers.UUIDField()
    account_name = serializers.CharField(source="account.name")
    offset_account_id = serializers.UUIDField()
    division_id = serializers.UUIDField(allow_null=True)
    project_id = serializers.UUIDField(allow_null=True)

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
            "account_id",
            "account_name",
            "offset_account_id",
            "side",
            "amount",
            "division_id",
            "project_id",
        ]
        read_only_fields = fields


class SubledgerTransactionViewSet(SpecializedViewSet):
    post_handler = staticmethod(post_subledger)
    reverse_handler = staticmethod(reverse_specialized)
    exact_fields = ("reference", "account_id")
