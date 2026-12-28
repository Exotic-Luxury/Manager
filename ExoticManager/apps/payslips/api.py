from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers

from apps.common.catalog_api import CatalogViewSet, TenantRelatedField
from apps.common.json_contract import StrictModelSerializer
from apps.employees.models import Employee
from apps.ledger.models import Account
from apps.payslips.models import Payslip, PayslipItem, PayslipLine
from apps.payslips.services import post_payslip
from apps.specialized.api import DocumentFields, DocumentOutput, SpecializedViewSet
from apps.specialized.party_api import PartyLineInput, PartyLineOutput, document_schema
from apps.specialized.party_services import reverse_party_document


class PayslipItemSerializer(StrictModelSerializer):
    expense_account_id = TenantRelatedField(
        source="expense_account", queryset=Account.objects.all(), allow_null=True, required=False
    )
    liability_account_id = TenantRelatedField(
        source="liability_account", queryset=Account.objects.all(), allow_null=True, required=False
    )

    class Meta:
        model = PayslipItem
        fields = ["id", "name", "kind", "expense_account_id", "liability_account_id", "is_active", "version"]
        read_only_fields = ["id", "version"]


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("kind", str)]))
class PayslipItemViewSet(CatalogViewSet):
    queryset = PayslipItem.objects.all()
    serializer_class = PayslipItemSerializer
    resource = "payslips"
    exact_fields = ("kind",)


class PayslipLineInput(PartyLineInput):
    item_id = TenantRelatedField(source="item", queryset=PayslipItem.objects.all())


class PayslipLineSerializer(PartyLineOutput):
    item_id = serializers.UUIDField()
    item_name = serializers.CharField(source="item.name")

    class Meta(PartyLineOutput.Meta):
        model = PayslipLine
        fields = [*PartyLineOutput.Meta.fields, "item_id", "item_name"]
        read_only_fields = fields


class PayslipInput(DocumentFields):
    employee_id = TenantRelatedField(source="employee", queryset=Employee.objects.all())
    period_start = serializers.DateField()
    period_end = serializers.DateField()
    lines = PayslipLineInput(many=True, allow_empty=False)


class PayslipSerializer(DocumentOutput):
    employee_id = serializers.UUIDField()
    employee_name = serializers.CharField(source="employee.name")
    lines = PayslipLineSerializer(many=True)

    class Meta:
        model = Payslip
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
            "employee_id",
            "employee_name",
            "period_start",
            "period_end",
            "earnings",
            "deductions",
            "contributions",
            "net_amount",
            "lines",
        ]
        read_only_fields = fields


@document_schema(PayslipInput, PayslipSerializer, ("reference", "employee_id"))
class PayslipViewSet(SpecializedViewSet):
    queryset = Payslip.objects.select_related("employee", "source").prefetch_related("lines__item")
    serializer_class = PayslipSerializer
    input_class = PayslipInput
    line_model = PayslipLine
    post_handler = staticmethod(post_payslip)
    reverse_handler = staticmethod(reverse_party_document)
    resource = "payslips"
    kind = "payslip"
    exact_fields = ("reference", "employee_id")
