from django.db.models import Sum
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.capital_accounts.models import (
    CapitalAccount,
    CapitalAllocation,
    CapitalSubaccount,
    CapitalTransaction,
)
from apps.common.catalog_api import CatalogViewSet, TenantRelatedField
from apps.common.json_contract import StrictModelSerializer
from apps.specialized.party_api import document_schema
from apps.specialized.subledger_api import (
    SubledgerInput,
    SubledgerOutput,
    SubledgerSerializer,
    SubledgerTransactionViewSet,
    SubledgerViewSet,
)


class CapitalAccountSerializer(SubledgerSerializer):
    class Meta(SubledgerSerializer.Meta):
        model = CapitalAccount


class CapitalCategoryBalance(serializers.Serializer):
    subaccount_id = serializers.UUIDField()
    name = serializers.CharField()
    balance_base = serializers.DecimalField(max_digits=None, decimal_places=8)


class CapitalAccountViewSet(SubledgerViewSet):
    queryset = CapitalAccount.objects.select_related("control_account", "currency")
    serializer_class = CapitalAccountSerializer
    resource = "capital_accounts"

    @extend_schema(responses=CapitalCategoryBalance(many=True))
    @action(detail=True, methods=["get"])
    def breakdown(self, request, **kwargs):
        account = self.get_object()
        rows = (
            CapitalAllocation.objects.filter(
                business=account.business,
                posting_line__specialized_dimensions__kind="capital_account",
                posting_line__specialized_dimensions__object_id=account.pk,
                posting_line__posting__is_finalized=True,
            )
            .values("subaccount_id", "subaccount__name")
            .annotate(debit=Sum("posting_line__debit_base"), credit=Sum("posting_line__credit_base"))
        )
        return Response(
            CapitalCategoryBalance(
                [
                    {
                        "subaccount_id": r["subaccount_id"],
                        "name": r["subaccount__name"],
                        "balance_base": r["debit"] - r["credit"],
                    }
                    for r in rows
                ],
                many=True,
            ).data
        )


class CapitalSubaccountSerializer(StrictModelSerializer):
    class Meta:
        model = CapitalSubaccount
        fields = ["id", "name", "is_active", "version"]
        read_only_fields = ["id", "version"]


class CapitalSubaccountViewSet(CatalogViewSet):
    queryset = CapitalSubaccount.objects.all()
    serializer_class = CapitalSubaccountSerializer
    resource = "capital_accounts"


class CapitalTransactionInput(SubledgerInput):
    account_id = TenantRelatedField(source="account", queryset=CapitalAccount.objects.all())
    subaccount_id = TenantRelatedField(source="subaccount", queryset=CapitalSubaccount.objects.all())


class CapitalTransactionSerializer(SubledgerOutput):
    subaccount_id = serializers.UUIDField()
    subaccount_name = serializers.CharField(source="subaccount.name")

    class Meta(SubledgerOutput.Meta):
        model = CapitalTransaction
        fields = [*SubledgerOutput.Meta.fields, "subaccount_id", "subaccount_name"]
        read_only_fields = fields


@document_schema(CapitalTransactionInput, CapitalTransactionSerializer, ("reference", "account_id"))
class CapitalTransactionViewSet(SubledgerTransactionViewSet):
    queryset = CapitalTransaction.objects.select_related("account", "subaccount", "source")
    serializer_class = CapitalTransactionSerializer
    input_class = CapitalTransactionInput
    resource = "capital_accounts"
    kind = "capital_transaction"
