from rest_framework import serializers

from apps.common.catalog_api import TenantRelatedField
from apps.common.money import ExactDecimalField
from apps.currencies.models import BusinessCurrency
from apps.customers.models import Customer
from apps.ledger.models import Account
from apps.specialized.api import DocumentFields, DocumentOutput, SpecializedViewSet
from apps.specialized.party_api import document_schema
from apps.specialized.services import reverse_specialized
from apps.withholding_tax_receipts.models import WithholdingTaxReceipt
from apps.withholding_tax_receipts.services import post_receipt


class WithholdingReceiptInput(DocumentFields):
    customer_id = TenantRelatedField(source="customer", queryset=Customer.objects.all())
    currency_id = TenantRelatedField(source="currency", queryset=BusinessCurrency.objects.all())
    receivable_account_id = TenantRelatedField(source="receivable_account", queryset=Account.objects.all())
    recognized_account_id = TenantRelatedField(source="recognized_account", queryset=Account.objects.all())
    amount = ExactDecimalField(max_digits=24, decimal_places=8, min_value=0)


class WithholdingReceiptOutput(DocumentOutput):
    customer_id = serializers.UUIDField()
    customer_name = serializers.CharField(source="customer.name")
    currency_id = serializers.UUIDField()
    receivable_account_id = serializers.UUIDField()
    recognized_account_id = serializers.UUIDField()

    class Meta:
        model = WithholdingTaxReceipt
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
            "customer_id",
            "customer_name",
            "currency_id",
            "receivable_account_id",
            "recognized_account_id",
            "amount",
        ]
        read_only_fields = fields


@document_schema(WithholdingReceiptInput, WithholdingReceiptOutput, ("reference", "customer_id"))
class WithholdingReceiptViewSet(SpecializedViewSet):
    queryset = WithholdingTaxReceipt.objects.select_related("customer", "source")
    serializer_class = WithholdingReceiptOutput
    input_class = WithholdingReceiptInput
    post_handler = staticmethod(post_receipt)
    reverse_handler = staticmethod(reverse_specialized)
    resource = "withholding_tax_receipts"
    kind = "withholding_tax_receipt"
    exact_fields = ("reference", "customer_id")
