from typing import Any, cast
from uuid import UUID

from drf_spectacular.utils import extend_schema, extend_schema_field
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.bank_and_cash_accounts.models import BankAccount
from apps.businesses.access import require_module
from apps.businesses.models import Business
from apps.common.catalog_api import TenantRelatedField
from apps.common.concurrency import expected_version
from apps.common.json_contract import StrictModelSerializer, StrictSerializer
from apps.common.money import ExactDecimalField
from apps.common.treasury_api import TreasuryViewSet
from apps.inter_account_transfers.models import InterAccountTransfer
from apps.inter_account_transfers.services import post_transfer, reverse_transfer
from apps.journal_entries.api import ReversalInputSerializer
from apps.ledger.api import VERSION
from apps.ledger.models import Posting
from apps.ledger.selectors import with_posting_ids
from apps.users.models import User


class TransferSerializer(StrictModelSerializer):
    from_bank_id = TenantRelatedField(source="from_bank", queryset=BankAccount.objects.all())
    to_bank_id = TenantRelatedField(source="to_bank", queryset=BankAccount.objects.all())
    reference = serializers.CharField(max_length=255, allow_blank=True, required=False, trim_whitespace=False)
    sent_amount = ExactDecimalField(max_digits=24, decimal_places=8)
    received_amount = ExactDecimalField(max_digits=24, decimal_places=8)
    from_bank_name = serializers.CharField(source="from_bank.name", read_only=True)
    to_bank_name = serializers.CharField(source="to_bank.name", read_only=True)
    from_currency = serializers.CharField(source="from_bank.currency.currency_id", read_only=True)
    to_currency = serializers.CharField(source="to_bank.currency.currency_id", read_only=True)
    posting_id = serializers.SerializerMethodField()
    reversal_id = serializers.SerializerMethodField()

    class Meta:
        model = InterAccountTransfer
        fields = [
            "id",
            "version",
            "reference",
            "description",
            "document_date",
            "from_bank_id",
            "to_bank_id",
            "from_bank_name",
            "to_bank_name",
            "from_currency",
            "to_currency",
            "sent_amount",
            "received_amount",
            "sent_base",
            "received_base",
            "status",
            "posting_id",
            "reversal_id",
        ]
        read_only_fields = ["id", "version", "sent_base", "received_base", "status"]

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_posting_id(self, obj: InterAccountTransfer) -> UUID | None:
        if hasattr(obj, "_posting_id"):
            return obj._posting_id
        return (
            Posting.objects.filter(source_id=obj.source_id, reversal_of__isnull=True)
            .values_list("id", flat=True)
            .first()
            if obj.source_id
            else None
        )

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_reversal_id(self, obj: InterAccountTransfer) -> UUID | None:
        if hasattr(obj, "_reversal_id"):
            return obj._reversal_id
        return (
            Posting.objects.filter(source_id=obj.source_id, reversal_of__isnull=False)
            .values_list("id", flat=True)
            .first()
            if obj.source_id
            else None
        )


class TransferViewSet(TreasuryViewSet):
    queryset = InterAccountTransfer.objects.select_related("from_bank__currency", "to_bank__currency")
    serializer_class = TransferSerializer
    resource = "inter_account_transfers"
    exact_fields = ("reference", "status")

    def get_queryset(self):
        queryset = super().get_queryset()
        if getattr(self, "action", None) in ("list", "retrieve"):
            queryset = with_posting_ids(queryset)
        return queryset

    def business(self, *, write: bool = False) -> Business:
        business = super().business(write=write)
        if write:
            require_module(cast(User, self.request.user), business, "bank_and_cash_accounts")
        return business

    def result(self, obj: InterAccountTransfer) -> Response:
        return Response(self.get_serializer(obj).data, headers={"ETag": f'"{obj.version}"'})

    @extend_schema(request=StrictSerializer, responses=TransferSerializer, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def post(self, request: Request, **kwargs: Any) -> Response:
        StrictSerializer(data=request.data).is_valid(raise_exception=True)
        return self.result(
            post_transfer(
                business=self.business(write=True),
                actor=cast(User, request.user),
                key=self.get_object().pk,
                version=expected_version(request),
            )
        )

    @extend_schema(request=ReversalInputSerializer, responses=TransferSerializer, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def reverse(self, request: Request, **kwargs: Any) -> Response:
        data = ReversalInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return self.result(
            reverse_transfer(
                business=self.business(write=True),
                actor=cast(User, request.user),
                key=self.get_object().pk,
                version=expected_version(request),
                **data.validated_data,
            )
        )
