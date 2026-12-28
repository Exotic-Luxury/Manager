from decimal import Decimal
from uuid import UUID

from django.db import connection, transaction
from django.db.models import Q, QuerySet, Sum
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.bank_and_cash_accounts.models import BankAccount
from apps.common.catalog_api import CatalogViewSet, TenantRelatedField
from apps.common.filters import validate_query
from apps.common.json_contract import StrictModelSerializer
from apps.common.pagination import ApiPagination
from apps.currencies.models import BusinessCurrency
from apps.ledger.models import Account, AccountRole, PostingLine


class BankAccountSerializer(StrictModelSerializer):
    account_id = TenantRelatedField(
        source="account", queryset=Account.objects.filter(role=AccountRole.BANK_CASH)
    )
    currency_id = TenantRelatedField(source="currency", queryset=BusinessCurrency.objects.all())
    account_code = serializers.CharField(source="account.code", read_only=True)
    currency_code = serializers.CharField(source="currency.currency_id", read_only=True)
    balance_base = serializers.DecimalField(
        max_digits=32, decimal_places=8, read_only=True, default=Decimal(0)
    )
    balance_currency = serializers.DecimalField(
        max_digits=32, decimal_places=8, read_only=True, default=Decimal(0)
    )

    class Meta:
        model = BankAccount
        fields = [
            "id",
            "code",
            "name",
            "account_id",
            "account_code",
            "currency_id",
            "currency_code",
            "account_type",
            "bank_name",
            "account_number",
            "is_active",
            "balance_base",
            "balance_currency",
            "version",
        ]
        read_only_fields = ["id", "version"]


class BankMovementSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    posting_id = serializers.UUIDField()
    document_id = serializers.UUIDField(source="posting.source.document_id")
    source_kind = serializers.CharField(source="posting.source.kind")
    reference = serializers.CharField(source="posting.reference")
    effective_date = serializers.DateField(source="posting.effective_date")
    description = serializers.CharField()
    debit = serializers.DecimalField(max_digits=24, decimal_places=8)
    credit = serializers.DecimalField(max_digits=24, decimal_places=8)
    debit_base = serializers.DecimalField(max_digits=24, decimal_places=8)
    credit_base = serializers.DecimalField(max_digits=24, decimal_places=8)


class BankStatementSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    currency_code = serializers.CharField()
    date_from = serializers.DateField(allow_null=True)
    date_to = serializers.DateField(allow_null=True)
    opening = serializers.CharField()
    opening_base = serializers.CharField()
    inflow = serializers.CharField()
    outflow = serializers.CharField()
    inflow_base = serializers.CharField()
    outflow_base = serializers.CharField()
    closing = serializers.CharField()
    closing_base = serializers.CharField()
    count = serializers.IntegerField()
    next = serializers.CharField(allow_null=True)
    previous = serializers.CharField(allow_null=True)
    results = BankMovementSerializer(many=True)


def statement_totals(queryset: QuerySet) -> dict[str, Decimal]:
    return queryset.aggregate(
        debit=Sum("debit", default=Decimal(0)),
        credit=Sum("credit", default=Decimal(0)),
        debit_base=Sum("debit_base", default=Decimal(0)),
        credit_base=Sum("credit_base", default=Decimal(0)),
    )


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("code", str)]))
class BankAccountViewSet(CatalogViewSet):
    queryset = (
        BankAccount.objects.select_related("account", "currency")
        .annotate(
            balance_base=Sum(
                "account__posting_lines__debit_base",
                filter=Q(account__posting_lines__posting__is_finalized=True),
                default=Decimal(0),
            )
            - Sum(
                "account__posting_lines__credit_base",
                filter=Q(account__posting_lines__posting__is_finalized=True),
                default=Decimal(0),
            ),
            balance_currency=Sum(
                "account__posting_lines__debit",
                filter=Q(account__posting_lines__posting__is_finalized=True),
                default=Decimal(0),
            )
            - Sum(
                "account__posting_lines__credit",
                filter=Q(account__posting_lines__posting__is_finalized=True),
                default=Decimal(0),
            ),
        )
        .order_by("code", "id")
    )
    serializer_class = BankAccountSerializer
    resource = "bank_and_cash_accounts"
    exact_fields = ("code",)

    @extend_schema(
        parameters=[
            OpenApiParameter("date_from", {"type": "string", "format": "date"}),
            OpenApiParameter("date_to", {"type": "string", "format": "date"}),
            OpenApiParameter("page", int),
            OpenApiParameter("page_size", int),
        ],
        responses=BankStatementSerializer,
    )
    @action(detail=True, methods=["get"], pagination_class=None)
    def statement(self, request: Request, pk: UUID, business_id: UUID) -> Response:
        return bank_statement(self, request)


def bank_statement(view: BankAccountViewSet, request: Request) -> Response:
    if connection.in_atomic_block:
        return statement_response(view, request)
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        return statement_response(view, request)


def statement_response(view: BankAccountViewSet, request: Request) -> Response:
    bank = view.get_object()
    validate_query(request, {"date_from", "date_to", "page", "page_size"})
    date_from = (
        serializers.DateField().run_validation(request.query_params["date_from"])
        if "date_from" in request.query_params
        else None
    )
    date_to = (
        serializers.DateField().run_validation(request.query_params["date_to"])
        if "date_to" in request.query_params
        else None
    )
    if date_from and date_to and date_from > date_to:
        raise serializers.ValidationError("El inicio no puede ser posterior al final.")
    movements = PostingLine.objects.filter(
        business=bank.business, account=bank.account, posting__is_finalized=True
    )
    opening_query = movements.filter(posting__effective_date__lt=date_from) if date_from else movements.none()
    opening = statement_totals(opening_query)
    if date_from:
        movements = movements.filter(posting__effective_date__gte=date_from)
    if date_to:
        movements = movements.filter(posting__effective_date__lte=date_to)
    totals = statement_totals(movements)
    rows = movements.select_related("posting__source").order_by(
        "posting__effective_date", "posting__reference", "position", "id"
    )
    paginator = ApiPagination()
    page = paginator.paginate_queryset(rows, request, view=view)
    response = paginator.get_paginated_response(BankMovementSerializer(page, many=True).data)
    opening_currency = opening["debit"] - opening["credit"]
    opening_base = opening["debit_base"] - opening["credit_base"]
    return Response(
        {
            "account_id": str(bank.pk),
            "currency_code": bank.currency.currency_id,
            "date_from": date_from,
            "date_to": date_to,
            "opening": str(opening_currency),
            "opening_base": str(opening_base),
            "inflow": str(totals["debit"]),
            "outflow": str(totals["credit"]),
            "inflow_base": str(totals["debit_base"]),
            "outflow_base": str(totals["credit_base"]),
            "closing": str(opening_currency + totals["debit"] - totals["credit"]),
            "closing_base": str(opening_base + totals["debit_base"] - totals["credit_base"]),
            **response.data,
        }
    )
