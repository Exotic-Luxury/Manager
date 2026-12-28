from typing import Any, cast
from uuid import UUID

from django.db.models import OuterRef, Q, QuerySet, Subquery, Sum
from drf_spectacular.utils import extend_schema, extend_schema_field
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.bank_and_cash_accounts.models import BankAccount
from apps.common.concurrency import expected_version
from apps.common.document_api import (
    AccountingOutput,
    AccountingViewSet,
    CommercialInput,
    CommercialLineOutput,
    decimal_amount,
    related,
)
from apps.common.document_services import available_note_credit
from apps.common.filters import validate_query
from apps.common.json_contract import StrictSerializer
from apps.common.note_services import apply_credit, reverse_credit
from apps.inventory_items.models import StockCostLayer
from apps.inventory_locations.models import InventoryLocation
from apps.journal_entries.api import ReversalInputSerializer
from apps.ledger.api import VERSION
from apps.ledger.models import AccountingSource, Posting, SourceKind
from apps.users.models import User


class NoteInput(CommercialInput):
    physical_location_id = related(InventoryLocation, "physical_location")


class NoteLineOutput(CommercialLineOutput):
    return_invoice_line_id = serializers.UUIDField(allow_null=True)


class NoteOutput(AccountingOutput):
    invoice_id = serializers.UUIDField(allow_null=True)
    invoice_reference = serializers.CharField(source="invoice.reference", allow_null=True, default=None)
    physical_location_id = serializers.UUIDField(allow_null=True)
    inventory_value_delta_base = serializers.SerializerMethodField()
    inventory_return_posting_id = serializers.SerializerMethodField()
    amount_includes_tax = serializers.BooleanField()
    withholding_percent = serializers.DecimalField(max_digits=12, decimal_places=6)
    withholding_amount = decimal_amount()
    withholding_total = decimal_amount()
    withholding_account_id = serializers.UUIDField(allow_null=True)
    subtotal = decimal_amount()
    tax_total = decimal_amount()
    lines = NoteLineOutput(many=True)
    applied_amount = decimal_amount()
    applied_base = decimal_amount()
    available_credit = serializers.SerializerMethodField()
    available_credit_base = serializers.SerializerMethodField()
    unallocated_base = decimal_amount()
    exchange_difference_base = decimal_amount()

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_inventory_value_delta_base(self, obj: Any) -> str | None:
        if hasattr(obj, "_inventory_return_value"):
            return format(obj._inventory_return_value, "f") if obj._inventory_return_value is not None else None
        value = StockCostLayer.objects.filter(business=obj.business, reversal_of__isnull=True).filter(
            Q(credit_note_line__document_id=obj.pk) | Q(debit_note_line__document_id=obj.pk)).aggregate(total=Sum("value_base"))["total"]
        return format(value, "f") if value is not None else None

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_inventory_return_posting_id(self, obj: Any) -> UUID | None:
        if hasattr(obj, "_inventory_return_posting_id"):
            return obj._inventory_return_posting_id
        source = AccountingSource.objects.filter(business=obj.business, document_id=obj.pk, kind=SourceKind.INVENTORY_CREDIT_RETURN).first()
        return source.postings.filter(reversal_of__isnull=True).values_list("id", flat=True).first() if source else None

    @extend_schema_field(serializers.CharField())
    def get_available_credit(self, obj: Any) -> str:
        return format(self.credit_balances(obj)[0], "f")

    @extend_schema_field(serializers.CharField())
    def get_available_credit_base(self, obj: Any) -> str:
        return format(self.credit_balances(obj)[1], "f")

    def credit_balances(self, obj: Any) -> Any:
        if not hasattr(obj, "_available_note_credit"):
            obj._available_note_credit = available_note_credit(obj)
        return obj._available_note_credit


class NoteApplicationInput(StrictSerializer):
    bank_account_id = related(BankAccount, "bank_account")
    effective_date = serializers.DateField()
    amount = decimal_amount(write=True)
    settlement_amount = decimal_amount(write=True)
    description = serializers.CharField(max_length=255, allow_blank=True, default="")


class NoteApplicationOutput(serializers.Serializer):
    id = serializers.UUIDField()
    invoice_id = serializers.UUIDField(allow_null=True)
    invoice_reference = serializers.CharField(source="invoice.reference", allow_null=True, default=None)
    bank_account_id = serializers.UUIDField(allow_null=True)
    bank_account_name = serializers.CharField(source="bank_account.name", allow_null=True, default=None)
    effective_date = serializers.DateField()
    description = serializers.CharField(allow_blank=True)
    amount = decimal_amount()
    note_base = decimal_amount()
    settlement_amount = decimal_amount()
    settlement_base = decimal_amount()
    exchange_difference_base = decimal_amount()
    posting_id = serializers.SerializerMethodField()
    reversal_id = serializers.SerializerMethodField()
    reversal_date = serializers.DateField(allow_null=True)
    reversal_reason = serializers.CharField(allow_blank=True)

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_posting_id(self, obj: Any) -> UUID | None:
        return (
            obj.source.postings.filter(reversal_of__isnull=True).values_list("pk", flat=True).first()
            if obj.source_id
            else None
        )

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_reversal_id(self, obj: Any) -> UUID | None:
        return (
            obj.source.postings.filter(reversal_of__isnull=False).values_list("pk", flat=True).first()
            if obj.source_id
            else None
        )


class ApplicationReverseInput(ReversalInputSerializer):
    application_id = serializers.UUIDField()


class NoteViewSet(AccountingViewSet):
    application_input: type[NoteApplicationInput]

    def get_queryset(self) -> QuerySet:
        query = super().get_queryset()
        if getattr(self, "swagger_fake_view", False) or self.action not in ("list", "retrieve"):
            return query
        field = "credit_note_line__document_id" if self.spec.sale else "debit_note_line__document_id"
        layers = StockCostLayer.objects.filter(**{field: OuterRef("pk")}, reversal_of__isnull=True).order_by().values(field).annotate(total=Sum("value_base"))
        return query.annotate(_inventory_return_value=Subquery(layers.values("total")[:1]),
            _inventory_return_posting_id=Subquery(Posting.objects.filter(source__kind=SourceKind.INVENTORY_CREDIT_RETURN,
                source__document_id=OuterRef("pk"), business_id=OuterRef("business_id"), reversal_of__isnull=True).values("pk")[:1]))

    @extend_schema(responses=NoteApplicationOutput(many=True))
    @action(detail=True, methods=["get"])
    def applications(self, request: Request, pk: UUID, business_id: UUID) -> Response:
        validate_query(request, {"page", "page_size"})
        rows = self.get_object().applications.select_related("invoice", "bank_account", "source")
        page = self.paginate_queryset(rows)
        return self.get_paginated_response(NoteApplicationOutput(page, many=True).data)

    @extend_schema(request=NoteApplicationInput, responses={201: NoteApplicationOutput}, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def apply_credit(self, request: Request, pk: UUID, business_id: UUID) -> Response:
        serializer = self.application_input(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        application = apply_credit(
            spec=self.spec,
            business=self.business(write=True),
            actor=cast(User, request.user),
            key=pk,
            version=expected_version(request),
            **serializer.validated_data,
        )
        return Response(NoteApplicationOutput(application).data, status=201)

    @extend_schema(request=ApplicationReverseInput, responses=NoteApplicationOutput, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def reverse_application(self, request: Request, pk: UUID, business_id: UUID) -> Response:
        serializer = ApplicationReverseInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        application = reverse_credit(
            spec=self.spec,
            business=self.business(write=True),
            actor=cast(User, request.user),
            key=pk,
            version=expected_version(request),
            **serializer.validated_data,
        )
        return Response(NoteApplicationOutput(application).data)
