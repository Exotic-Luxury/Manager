from rest_framework import serializers

from apps.common.catalog_api import TenantRelatedField
from apps.employees.models import Employee
from apps.expense_claims.models import ClaimReimbursement, ExpenseClaim, ExpenseClaimLine, ExpenseClaimsPayer
from apps.expense_claims.services import post_claim
from apps.ledger.models import Account
from apps.specialized.api import DocumentFields, DocumentOutput, SpecializedViewSet
from apps.specialized.party_api import (
    PartyLineInput,
    PartyLineOutput,
    PartySerializer,
    PartyViewSet,
    SettlementInput,
    SettlementOutput,
    SettlementViewSet,
    document_schema,
)
from apps.specialized.party_services import reverse_party_document
from apps.taxes.models import TaxCode


class ExpenseClaimsPayerSerializer(PartySerializer):
    class Meta(PartySerializer.Meta):
        model = ExpenseClaimsPayer


class ExpenseClaimsPayerViewSet(PartyViewSet):
    queryset = ExpenseClaimsPayer.objects.select_related("control_account", "currency")
    serializer_class = ExpenseClaimsPayerSerializer
    resource = "expense_claims"


class ExpenseClaimLineInput(PartyLineInput):
    line_id = serializers.UUIDField(required=False, allow_null=True)
    account_id = TenantRelatedField(source="account", queryset=Account.objects.all())
    tax_code_id = TenantRelatedField(
        source="tax_code", queryset=TaxCode.objects.all(), allow_null=True, required=False
    )


class ExpenseClaimLineSerializer(PartyLineOutput):
    account_id = serializers.UUIDField()
    tax_code_id = serializers.UUIDField(allow_null=True)

    class Meta(PartyLineOutput.Meta):
        model = ExpenseClaimLine
        fields = [*PartyLineOutput.Meta.fields, "account_id", "tax_code_id"]
        read_only_fields = fields


class ExpenseClaimInput(DocumentFields):
    employee_id = TenantRelatedField(
        source="employee", queryset=Employee.objects.all(), allow_null=True, required=False
    )
    payer_id = TenantRelatedField(
        source="payer", queryset=ExpenseClaimsPayer.objects.all(), allow_null=True, required=False
    )
    payee = serializers.CharField(max_length=255, allow_blank=True, default="")
    amount_includes_tax = serializers.BooleanField(default=False)
    lines = ExpenseClaimLineInput(many=True, allow_empty=False)


class ExpenseClaimSerializer(DocumentOutput):
    employee_id = serializers.UUIDField(allow_null=True)
    payer_id = serializers.UUIDField(allow_null=True)
    party_name = serializers.SerializerMethodField()
    lines = ExpenseClaimLineSerializer(many=True)

    def get_party_name(self, obj: ExpenseClaim) -> str:
        party = obj.employee or obj.payer
        return party.name if party else ""

    class Meta:
        model = ExpenseClaim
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
            "payer_id",
            "party_name",
            "payee",
            "amount_includes_tax",
            "net_amount",
            "lines",
        ]
        read_only_fields = fields


@document_schema(ExpenseClaimInput, ExpenseClaimSerializer, ("reference", "employee_id", "payer_id"))
class ExpenseClaimViewSet(SpecializedViewSet):
    queryset = ExpenseClaim.objects.select_related("employee", "payer", "source").prefetch_related("lines")
    serializer_class = ExpenseClaimSerializer
    input_class = ExpenseClaimInput
    line_model = ExpenseClaimLine
    post_handler = staticmethod(post_claim)
    reverse_handler = staticmethod(reverse_party_document)
    kind = "expense_claim"
    resource = "expense_claims"
    exact_fields = ("reference", "employee_id", "payer_id")


class ClaimReimbursementInput(SettlementInput):
    payer_id = TenantRelatedField(source="payer", queryset=ExpenseClaimsPayer.objects.all())


class ClaimReimbursementSerializer(SettlementOutput):
    payer_id = serializers.UUIDField()
    payer_name = serializers.CharField(source="payer.name")

    class Meta(SettlementOutput.Meta):
        model = ClaimReimbursement
        fields = [*SettlementOutput.Meta.fields, "payer_id", "payer_name"]
        read_only_fields = fields


@document_schema(ClaimReimbursementInput, ClaimReimbursementSerializer, ("reference", "payer_id"))
class ClaimReimbursementViewSet(SettlementViewSet):
    queryset = ClaimReimbursement.objects.select_related("payer", "source")
    serializer_class = ClaimReimbursementSerializer
    input_class = ClaimReimbursementInput
    resource = "expense_claims"
    kind = "expense_claim_reimbursement"
    exact_fields = ("reference", "payer_id")
