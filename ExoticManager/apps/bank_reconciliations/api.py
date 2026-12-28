from typing import Any, cast

from drf_spectacular.utils import extend_schema, extend_schema_field
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.bank_and_cash_accounts.api import BankMovementSerializer
from apps.bank_and_cash_accounts.models import BankAccount
from apps.bank_reconciliations.models import BankReconciliation
from apps.bank_reconciliations.services import change_status, movements, select_movements, totals
from apps.businesses.access import require_module
from apps.businesses.models import Business
from apps.common.catalog_api import TenantRelatedField
from apps.common.concurrency import expected_version
from apps.common.filters import validate_query
from apps.common.json_contract import StrictModelSerializer, StrictSerializer
from apps.common.money import ExactDecimalField
from apps.common.treasury_api import TreasuryViewSet
from apps.ledger.api import VERSION
from apps.users.models import User


class TotalsSerializer(serializers.Serializer):
    book_balance = serializers.DecimalField(max_digits=32, decimal_places=8)
    cleared_balance = serializers.DecimalField(max_digits=32, decimal_places=8)
    pending_deposits = serializers.DecimalField(max_digits=32, decimal_places=8)
    pending_withdrawals = serializers.DecimalField(max_digits=32, decimal_places=8)
    difference = serializers.DecimalField(max_digits=32, decimal_places=8)


class ReconciliationSerializer(StrictModelSerializer):
    bank_account_id = TenantRelatedField(source="bank_account", queryset=BankAccount.objects.all())
    bank_account_name = serializers.CharField(source="bank_account.name", read_only=True)
    currency_code = serializers.CharField(source="bank_account.currency.currency_id", read_only=True)
    reference = serializers.CharField(max_length=255, trim_whitespace=False)
    statement_balance = ExactDecimalField(max_digits=32, decimal_places=8)
    totals = serializers.SerializerMethodField()

    class Meta:
        model = BankReconciliation
        fields = [
            "id",
            "version",
            "reference",
            "description",
            "bank_account_id",
            "bank_account_name",
            "currency_code",
            "statement_date",
            "statement_balance",
            "status",
            "totals",
        ]
        read_only_fields = ["id", "version", "status"]

    def validate_reference(self, value: str) -> str:
        if not value.strip():
            raise serializers.ValidationError("Ingrese una referencia.")
        return value

    @extend_schema_field(TotalsSerializer)
    def get_totals(self, obj: BankReconciliation) -> dict[str, Any]:
        return TotalsSerializer(totals(obj)).data


class ReconciliationMovementSerializer(BankMovementSerializer):
    is_cleared = serializers.BooleanField()
    previously_cleared = serializers.BooleanField()


class SelectionInput(StrictSerializer):
    posting_line_ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=False, max_length=500)
    is_cleared = serializers.BooleanField()


class ReconciliationReverseInput(StrictSerializer):
    reason = serializers.CharField(max_length=255)


class ReconciliationViewSet(TreasuryViewSet):
    queryset = BankReconciliation.objects.select_related("bank_account__currency")
    serializer_class = ReconciliationSerializer
    resource = "bank_reconciliations"
    exact_fields = ("reference", "status")

    def business(self, *, write: bool = False) -> Business:
        business = super().business(write=write)
        if write:
            require_module(cast(User, self.request.user), business, "bank_and_cash_accounts")
        return business

    def result(self, doc: BankReconciliation) -> Response:
        return Response(self.get_serializer(doc).data, headers={"ETag": f'"{doc.version}"'})

    @extend_schema(responses=ReconciliationMovementSerializer(many=True))
    @action(detail=True, methods=["get"])
    def movements(self, request: Request, **kwargs: Any) -> Response:
        validate_query(request, {"page", "page_size"})
        page = self.paginate_queryset(movements(self.get_object()))
        return self.get_paginated_response(ReconciliationMovementSerializer(page, many=True).data)

    @extend_schema(request=SelectionInput, responses=ReconciliationSerializer, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def selection(self, request: Request, **kwargs: Any) -> Response:
        data = SelectionInput(data=request.data)
        data.is_valid(raise_exception=True)
        return self.result(
            select_movements(
                business=self.business(write=True),
                actor=cast(User, request.user),
                key=self.get_object().pk,
                version=expected_version(request),
                ids=data.validated_data["posting_line_ids"],
                cleared=data.validated_data["is_cleared"],
            )
        )

    @extend_schema(request=StrictSerializer, responses=ReconciliationSerializer, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def confirm(self, request: Request, **kwargs: Any) -> Response:
        StrictSerializer(data=request.data).is_valid(raise_exception=True)
        return self.result(
            change_status(
                business=self.business(write=True),
                actor=cast(User, request.user),
                key=self.get_object().pk,
                version=expected_version(request),
            )
        )

    @extend_schema(
        request=ReconciliationReverseInput, responses=ReconciliationSerializer, parameters=[VERSION]
    )
    @action(detail=True, methods=["post"])
    def reverse(self, request: Request, **kwargs: Any) -> Response:
        data = ReconciliationReverseInput(data=request.data)
        data.is_valid(raise_exception=True)
        return self.result(
            change_status(
                business=self.business(write=True),
                actor=cast(User, request.user),
                key=self.get_object().pk,
                version=expected_version(request),
                reverse=True,
                reason=data.validated_data["reason"],
            )
        )
