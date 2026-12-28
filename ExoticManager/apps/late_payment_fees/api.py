from rest_framework import serializers

from apps.common.catalog_api import TenantRelatedField
from apps.common.money import ExactDecimalField
from apps.late_payment_fees.models import LatePaymentFee
from apps.late_payment_fees.services import post_fee, reverse_fee
from apps.ledger.models import Account
from apps.sales_invoices.models import SalesInvoice
from apps.specialized.api import DocumentFields, DocumentOutput, SpecializedViewSet
from apps.specialized.party_api import document_schema


class FeeInput(DocumentFields):
    invoice_id = TenantRelatedField(source="invoice", queryset=SalesInvoice.objects.all())
    income_account_id = TenantRelatedField(source="income_account", queryset=Account.objects.all())
    amount = ExactDecimalField(max_digits=24, decimal_places=8, min_value=0)


class FeeOutput(DocumentOutput):
    invoice_id = serializers.UUIDField()
    invoice_reference = serializers.CharField(source="invoice.reference")
    income_account_id = serializers.UUIDField()
    customer_name = serializers.CharField(source="invoice.party_name")

    class Meta:
        model = LatePaymentFee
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
            "invoice_id",
            "invoice_reference",
            "customer_name",
            "income_account_id",
            "amount",
        ]
        read_only_fields = fields


@document_schema(FeeInput, FeeOutput, ("reference", "invoice_id"))
class FeeViewSet(SpecializedViewSet):
    queryset = LatePaymentFee.objects.select_related("invoice", "source")
    serializer_class = FeeOutput
    input_class = FeeInput
    post_handler = staticmethod(post_fee)
    reverse_handler = staticmethod(reverse_fee)
    resource = "late_payment_fees"
    kind = "late_payment_fee"
    exact_fields = ("reference", "invoice_id")
