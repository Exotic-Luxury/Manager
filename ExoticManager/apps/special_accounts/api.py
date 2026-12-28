from rest_framework import serializers

from apps.common.catalog_api import TenantRelatedField
from apps.special_accounts.models import SpecialAccount, SpecialAccountTransaction
from apps.specialized.party_api import document_schema
from apps.specialized.subledger_api import (
    SubledgerInput,
    SubledgerOutput,
    SubledgerSerializer,
    SubledgerTransactionViewSet,
    SubledgerViewSet,
)
from apps.taxes.models import TaxCode


class SpecialAccountSerializer(SubledgerSerializer):
    tax_code_id = TenantRelatedField(
        source="tax_code", queryset=TaxCode.objects.all(), allow_null=True, required=False
    )

    class Meta(SubledgerSerializer.Meta):
        model = SpecialAccount
        fields = [*SubledgerSerializer.Meta.fields, "tax_code_id"]


class SpecialAccountViewSet(SubledgerViewSet):
    queryset = SpecialAccount.objects.select_related("control_account", "currency")
    serializer_class = SpecialAccountSerializer
    resource = "special_accounts"


class SpecialTransactionInput(SubledgerInput):
    account_id = TenantRelatedField(source="account", queryset=SpecialAccount.objects.all())
    tax_code_id = TenantRelatedField(
        source="tax_code", queryset=TaxCode.objects.all(), allow_null=True, required=False
    )
    amount_includes_tax = serializers.BooleanField(default=False)


class SpecialTransactionSerializer(SubledgerOutput):
    tax_code_id = serializers.UUIDField(allow_null=True)

    class Meta(SubledgerOutput.Meta):
        model = SpecialAccountTransaction
        fields = [*SubledgerOutput.Meta.fields, "tax_code_id", "amount_includes_tax"]
        read_only_fields = fields


@document_schema(SpecialTransactionInput, SpecialTransactionSerializer, ("reference", "account_id"))
class SpecialTransactionViewSet(SubledgerTransactionViewSet):
    queryset = SpecialAccountTransaction.objects.select_related("account", "source")
    serializer_class = SpecialTransactionSerializer
    input_class = SpecialTransactionInput
    resource = "special_accounts"
    kind = "special_account_transaction"
