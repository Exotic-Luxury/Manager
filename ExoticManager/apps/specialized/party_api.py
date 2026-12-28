from decimal import Decimal

from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers

from apps.bank_and_cash_accounts.models import BankAccount
from apps.common.catalog_api import CatalogViewSet, TenantRelatedField
from apps.common.json_contract import StrictModelSerializer, StrictSerializer
from apps.common.money import ExactDecimalField
from apps.currencies.models import BusinessCurrency
from apps.divisions.models import Division
from apps.ledger.api import VERSION
from apps.ledger.models import Account
from apps.projects.models import Project
from apps.specialized.api import DocumentFields, DocumentOutput, SpecializedViewSet
from apps.specialized.party_models import Party
from apps.specialized.party_services import party_balance, reverse_party_document, settle
from apps.specialized.selectors import dimension_amount


class PartySerializer(StrictModelSerializer):
    code = serializers.CharField(max_length=64, trim_whitespace=False, allow_blank=True, required=False)
    currency_id = TenantRelatedField(source="currency", queryset=BusinessCurrency.objects.all())
    control_account_id = TenantRelatedField(source="control_account", queryset=Account.objects.all())
    division_id = TenantRelatedField(
        source="division", queryset=Division.objects.all(), allow_null=True, required=False
    )
    outstanding = serializers.SerializerMethodField()
    outstanding_base = serializers.SerializerMethodField()

    def _balance(self, obj: Party):
        if hasattr(obj, "_native_net"):
            return {"outstanding": -obj._native_net, "outstanding_base": -getattr(obj, "_base_net")}
        if not hasattr(obj, "_calculated_balance"):
            setattr(obj, "_calculated_balance", party_balance(obj))
        return getattr(obj, "_calculated_balance")

    def get_outstanding(self, obj: Party) -> str:
        return str(self._balance(obj)["outstanding"])

    def get_outstanding_base(self, obj: Party) -> str:
        return str(self._balance(obj)["outstanding_base"])

    class Meta:
        fields = [
            "id",
            "code",
            "name",
            "currency_id",
            "control_account_id",
            "division_id",
            "is_active",
            "outstanding",
            "outstanding_base",
            "version",
        ]
        read_only_fields = ["id", "version", "outstanding", "outstanding_base"]


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("code", str)]))
class PartyViewSet(CatalogViewSet):
    exact_fields = ("code",)

    def get_queryset(self):
        queryset = super().get_queryset()
        if getattr(self, "action", None) in ("list", "retrieve"):
            kind = "employee" if self.resource == "employees" else "expense_claim_payer"
            queryset = queryset.annotate(
                _native_net=dimension_amount(kind, "control_account_id", native=True),
                _base_net=dimension_amount(kind, "control_account_id"),
            )
        return queryset


class SettlementInput(DocumentFields):
    bank_account_id = TenantRelatedField(source="bank_account", queryset=BankAccount.objects.all())
    amount = ExactDecimalField(max_digits=24, decimal_places=8, min_value=0)


class SettlementOutput(DocumentOutput):
    bank_account_id = serializers.UUIDField()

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
            "bank_account_id",
            "amount",
        ]
        read_only_fields = fields


class SettlementViewSet(SpecializedViewSet):
    post_handler = staticmethod(settle)
    reverse_handler = staticmethod(reverse_party_document)


class PartyLineInput(StrictSerializer):
    description = serializers.CharField(max_length=255, allow_blank=True, default="")
    quantity = ExactDecimalField(max_digits=18, decimal_places=8, min_value=0, default=Decimal(1))
    unit_price = ExactDecimalField(max_digits=24, decimal_places=8, min_value=0)
    division_id = TenantRelatedField(
        source="division", queryset=Division.objects.all(), allow_null=True, required=False
    )
    project_id = TenantRelatedField(
        source="project", queryset=Project.objects.all(), allow_null=True, required=False
    )


class PartyLineOutput(serializers.ModelSerializer):
    division_id = serializers.UUIDField(allow_null=True)
    project_id = serializers.UUIDField(allow_null=True)

    class Meta:
        fields = ["id", "description", "quantity", "unit_price", "division_id", "project_id"]
        read_only_fields = fields


def document_schema(input_class, output_class, fields=("reference",)):
    return extend_schema_view(
        create=extend_schema(request=input_class, responses={201: output_class}),
        update=extend_schema(request=input_class, responses=output_class, parameters=[VERSION]),
        partial_update=extend_schema(request=input_class, responses=output_class, parameters=[VERSION]),
        destroy=extend_schema(parameters=[VERSION]),
        list=extend_schema(parameters=[OpenApiParameter(field, str) for field in fields]),
    )
