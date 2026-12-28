from rest_framework import serializers

from apps.billable_time.models import BillableTimeEntry, BillableTimeSettlement, SettlementMode
from apps.billable_time.services import post_time, reverse_time, settle_time
from apps.common.catalog_api import TenantRelatedField
from apps.common.money import ExactDecimalField
from apps.currencies.models import BusinessCurrency
from apps.customers.models import Customer
from apps.divisions.models import Division
from apps.ledger.models import Account
from apps.projects.models import Project
from apps.sales_invoices.models import SalesInvoice
from apps.specialized.api import DocumentFields, DocumentOutput, SpecializedViewSet
from apps.specialized.party_api import document_schema
from apps.specialized.services import reverse_specialized


class TimeInput(DocumentFields):
    customer_id = TenantRelatedField(source="customer", queryset=Customer.objects.all())
    currency_id = TenantRelatedField(source="currency", queryset=BusinessCurrency.objects.all())
    hours = serializers.IntegerField(min_value=0, default=0)
    minutes = serializers.IntegerField(min_value=0, max_value=59, default=0)
    hourly_rate = ExactDecimalField(max_digits=24, decimal_places=8, min_value=0)
    accrued_account_id = TenantRelatedField(source="accrued_account", queryset=Account.objects.all())
    income_account_id = TenantRelatedField(source="income_account", queryset=Account.objects.all())
    division_id = TenantRelatedField(
        source="division", queryset=Division.objects.all(), allow_null=True, required=False
    )
    project_id = TenantRelatedField(
        source="project", queryset=Project.objects.all(), allow_null=True, required=False
    )


class TimeOutput(DocumentOutput):
    customer_id = serializers.UUIDField()
    customer_name = serializers.CharField(source="customer.name")
    currency_id = serializers.UUIDField()
    accrued_account_id = serializers.UUIDField()
    income_account_id = serializers.UUIDField()
    division_id = serializers.UUIDField(allow_null=True)
    project_id = serializers.UUIDField(allow_null=True)
    billing_status = serializers.SerializerMethodField()
    invoice_id = serializers.SerializerMethodField()

    def get_billing_status(self, obj: BillableTimeEntry) -> str:
        settlement = obj.settlements.filter(status="posted").first()
        return settlement.mode if settlement else "pending"

    def get_invoice_id(self, obj: BillableTimeEntry) -> str | None:
        settlement = obj.settlements.filter(status="posted").first()
        return str(settlement.invoice_id) if settlement and settlement.invoice_id else None

    class Meta:
        model = BillableTimeEntry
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
            "hours",
            "minutes",
            "hourly_rate",
            "amount",
            "accrued_account_id",
            "income_account_id",
            "division_id",
            "project_id",
            "billing_status",
            "invoice_id",
        ]
        read_only_fields = fields


@document_schema(TimeInput, TimeOutput, ("reference", "customer_id"))
class BillableTimeViewSet(SpecializedViewSet):
    queryset = BillableTimeEntry.objects.select_related("customer", "source").prefetch_related("settlements")
    serializer_class = TimeOutput
    input_class = TimeInput
    post_handler = staticmethod(post_time)
    reverse_handler = staticmethod(reverse_time)
    resource = "billable_time"
    kind = "billable_time"
    exact_fields = ("reference", "customer_id")


class SettlementInput(DocumentFields):
    entry_id = TenantRelatedField(source="entry", queryset=BillableTimeEntry.objects.all())
    mode = serializers.ChoiceField(choices=SettlementMode.choices)
    invoice_id = TenantRelatedField(
        source="invoice", queryset=SalesInvoice.objects.all(), allow_null=True, required=False
    )


class SettlementOutput(DocumentOutput):
    entry_id = serializers.UUIDField()
    entry_reference = serializers.CharField(source="entry.reference")
    invoice_id = serializers.UUIDField(allow_null=True)

    class Meta:
        model = BillableTimeSettlement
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
            "entry_id",
            "entry_reference",
            "mode",
            "invoice_id",
        ]
        read_only_fields = fields


@document_schema(SettlementInput, SettlementOutput, ("reference", "entry_id"))
class TimeSettlementViewSet(SpecializedViewSet):
    queryset = BillableTimeSettlement.objects.select_related("entry", "source")
    serializer_class = SettlementOutput
    input_class = SettlementInput
    post_handler = staticmethod(settle_time)
    reverse_handler = staticmethod(reverse_specialized)
    resource = "billable_time"
    kind = "billable_time_settlement"
    exact_fields = ("reference", "entry_id")
