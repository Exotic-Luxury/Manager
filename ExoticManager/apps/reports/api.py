from __future__ import annotations

import csv
import re
from datetime import date
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, OpenApiTypes, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.businesses.access import get_business, module_access, require_module
from apps.businesses.models import Business
from apps.common.catalog_api import CatalogViewSet
from apps.common.filters import validate_query
from apps.common.json_contract import StrictModelSerializer
from apps.common.pagination import ApiPagination
from apps.customers.models import Customer
from apps.divisions.models import Division
from apps.ledger.models import Account
from apps.reports import selectors
from apps.reports.models import ReportKind, SavedReport
from apps.suppliers.models import Supplier
from apps.users.models import User

DATE_FROM = OpenApiParameter("date_from", OpenApiTypes.DATE)
DATE_TO = OpenApiParameter("date_to", OpenApiTypes.DATE)
DIVISION = OpenApiParameter("division_id", OpenApiTypes.UUID)
COMPARE_FROM = OpenApiParameter("comparison_date_from", OpenApiTypes.DATE)
COMPARE_TO = OpenApiParameter("comparison_date_to", OpenApiTypes.DATE)
EXPORT = OpenApiParameter("export", str, enum=["csv"])
ACCOUNT = OpenApiParameter("account_id", OpenApiTypes.UUID, required=True)
SIDE = OpenApiParameter("side", str, enum=["receivable", "payable"])
PARTY = OpenApiParameter("party_id", OpenApiTypes.UUID)
OVERDUE = OpenApiParameter("overdue_only", bool)
PAGING = [OpenApiParameter("page", int), OpenApiParameter("page_size", int)]
PERIOD = [DATE_FROM, DATE_TO, DIVISION]
REPORT_PARAMS: dict[str, set[str]] = {
    ReportKind.TRIAL_BALANCE: {"date_from", "date_to", "division_id"},
    ReportKind.BALANCE_SHEET: {"date_to", "comparison_date_to", "division_id"},
    ReportKind.PROFIT_AND_LOSS: {
        "date_from",
        "date_to",
        "comparison_date_from",
        "comparison_date_to",
        "division_id",
    },
    ReportKind.GENERAL_LEDGER: {"date_from", "date_to", "division_id", "account_id"},
    ReportKind.PORTFOLIO: {"date_to", "side", "party_id", "overdue_only"},
    ReportKind.BANK_BALANCES: {"date_from", "date_to", "division_id"},
}


def date_param(data: Any, name: str, default: date | None = None) -> date | None:
    return serializers.DateField().run_validation(data[name]) if name in data else default


def uuid_param(data: Any, name: str) -> UUID | None:
    return serializers.UUIDField().run_validation(data[name]) if name in data else None


def period_params(
    data: Any, business: Business, *, start_default: bool = False, cumulative: bool = False
) -> selectors.Period:
    end = cast(date, date_param(data, "date_to", timezone.localdate()))
    start = (
        None if cumulative else date_param(data, "date_from", date(end.year, 1, 1) if start_default else None)
    )
    if start and start > end:
        raise ValidationError({"date_from": "La fecha inicial supera la fecha final."})
    division = uuid_param(data, "division_id")
    if division and not Division.objects.filter(business=business, pk=division).exists():
        raise ValidationError({"division_id": "División no disponible en esta empresa."})
    return selectors.Period(start, end, division)


def comparison_params(
    data: Any, period: selectors.Period, *, cumulative: bool = False
) -> selectors.Period | None:
    end = date_param(data, "comparison_date_to")
    start = date_param(data, "comparison_date_from")
    if end is None:
        if start:
            raise ValidationError({"comparison_date_to": "Defina la fecha final de comparación."})
        return None
    if not cumulative and start is None:
        raise ValidationError({"comparison_date_from": "Defina la fecha inicial de comparación."})
    if start and start > end:
        raise ValidationError({"comparison_date_from": "Intervalo de comparación inválido."})
    return selectors.Period(start, end, period.division_id)


def portfolio_params(data: Any, business: Business) -> tuple[str, date, UUID | None, bool]:
    side = serializers.ChoiceField(choices=["receivable", "payable"]).run_validation(
        data.get("side", "receivable")
    )
    cutoff = cast(date, date_param(data, "date_to", timezone.localdate()))
    party = uuid_param(data, "party_id")
    model = Customer if side == "receivable" else Supplier
    if party and not model.objects.filter(business=business, pk=party).exists():
        raise ValidationError({"party_id": "Tercero no disponible en esta empresa."})
    overdue = (
        serializers.BooleanField().run_validation(data["overdue_only"]) if "overdue_only" in data else False
    )
    return side, cutoff, party, overdue


def verify_preset(report: str, data: Any, business: Business) -> None:
    if not isinstance(data, dict) or set(data) - REPORT_PARAMS[report]:
        raise ValidationError({"filters": "Filtros de informe inválidos."})
    for value in data.values():
        if not isinstance(value, (str, bool)):
            raise ValidationError({"filters": "Los filtros requieren valores escalares."})
    if report == ReportKind.PORTFOLIO:
        portfolio_params(data, business)
        return
    period = period_params(
        data,
        business,
        start_default=report == ReportKind.PROFIT_AND_LOSS,
        cumulative=report == ReportKind.BALANCE_SHEET,
    )
    if report in (ReportKind.BALANCE_SHEET, ReportKind.PROFIT_AND_LOSS):
        comparison_params(data, period, cumulative=report == ReportKind.BALANCE_SHEET)
    if report == ReportKind.GENERAL_LEDGER:
        account = uuid_param(data, "account_id")
        if not account or not Account.objects.filter(business=business, pk=account).exists():
            raise ValidationError({"filters": "Seleccione una cuenta de esta empresa."})


def csv_cell(value: Any) -> Any:
    if (
        isinstance(value, str)
        and (
            value.startswith(("\t", "\r", "\n"))
            or value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))
        )
        and not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", value)
    ):
        return "'" + value
    return value


def csv_report(name: str, rows: list[dict[str, Any]], columns: list[str]) -> HttpResponse:
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{name}.csv"'
    writer = csv.DictWriter(response, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({field: csv_cell(row.get(field, "")) for field in columns})
    return response


class AccountRowSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    account_code = serializers.CharField()
    account_name = serializers.CharField()
    kind = serializers.CharField()
    group_id = serializers.UUIDField()
    group_name = serializers.CharField()
    group_code = serializers.CharField()


class TrialReportRowSerializer(AccountRowSerializer):
    opening = serializers.CharField()
    debit = serializers.CharField()
    credit = serializers.CharField()
    balance = serializers.CharField()


class TrialReportSerializer(serializers.Serializer):
    date_from = serializers.DateField(allow_null=True)
    date_to = serializers.DateField()
    currency_code = serializers.CharField()
    division_id = serializers.UUIDField(allow_null=True)
    opening_difference = serializers.CharField()
    total_debit = serializers.CharField()
    total_credit = serializers.CharField()
    closing_difference = serializers.CharField()
    balanced = serializers.BooleanField()
    accounts = TrialReportRowSerializer(many=True)


class StatementRowSerializer(AccountRowSerializer):
    amount = serializers.CharField()
    comparison_amount = serializers.CharField(allow_null=True)


class BalanceTotalsSerializer(serializers.Serializer):
    assets = serializers.CharField()
    liabilities = serializers.CharField()
    equity_accounts = serializers.CharField()
    accumulated_result = serializers.CharField()
    equity = serializers.CharField()
    liabilities_and_equity = serializers.CharField()
    difference = serializers.CharField()


class BalanceReportSerializer(serializers.Serializer):
    date_to = serializers.DateField()
    comparison_date_to = serializers.DateField(allow_null=True)
    currency_code = serializers.CharField()
    division_id = serializers.UUIDField(allow_null=True)
    accounts = StatementRowSerializer(many=True)
    totals = BalanceTotalsSerializer()
    comparison_totals = BalanceTotalsSerializer(allow_null=True)
    balanced = serializers.BooleanField()


class ProfitTotalsSerializer(serializers.Serializer):
    income = serializers.CharField()
    expenses = serializers.CharField()
    net_income = serializers.CharField()


class ProfitReportSerializer(serializers.Serializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()
    comparison_date_from = serializers.DateField(allow_null=True)
    comparison_date_to = serializers.DateField(allow_null=True)
    currency_code = serializers.CharField()
    division_id = serializers.UUIDField(allow_null=True)
    accounts = StatementRowSerializer(many=True)
    totals = ProfitTotalsSerializer()
    comparison_totals = ProfitTotalsSerializer(allow_null=True)


class LedgerReportRowSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    posting_id = serializers.UUIDField(allow_null=True)
    reference = serializers.CharField()
    effective_date = serializers.DateField()
    description = serializers.CharField()
    source_kind = serializers.CharField()
    document_id = serializers.UUIDField(allow_null=True)
    division_id = serializers.UUIDField(allow_null=True)
    currency_code = serializers.CharField()
    debit = serializers.CharField()
    credit = serializers.CharField()
    debit_base = serializers.CharField()
    credit_base = serializers.CharField()
    balance = serializers.CharField()


class LedgerReportSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    account_code = serializers.CharField()
    account_name = serializers.CharField()
    currency_code = serializers.CharField()
    date_from = serializers.DateField(allow_null=True)
    date_to = serializers.DateField()
    division_id = serializers.UUIDField(allow_null=True)
    opening = serializers.CharField()
    total_debit = serializers.CharField()
    total_credit = serializers.CharField()
    closing = serializers.CharField()
    count = serializers.IntegerField()
    next = serializers.CharField(allow_null=True)
    previous = serializers.CharField(allow_null=True)
    results = LedgerReportRowSerializer(many=True)


class PortfolioRowSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    document_id = serializers.UUIDField(allow_null=True)
    resource = serializers.CharField()
    row_type = serializers.CharField()
    reference = serializers.CharField()
    party_id = serializers.UUIDField()
    party_name = serializers.CharField()
    document_date = serializers.DateField()
    due_date = serializers.DateField(allow_null=True)
    days_overdue = serializers.IntegerField()
    currency_code = serializers.CharField()
    total = serializers.CharField()
    outstanding = serializers.CharField()
    outstanding_base = serializers.CharField()


class AgingSerializer(serializers.Serializer):
    current = serializers.CharField()
    days_1_30 = serializers.CharField()
    days_31_60 = serializers.CharField()
    days_61_90 = serializers.CharField()
    days_over_90 = serializers.CharField()


class PortfolioReportSerializer(serializers.Serializer):
    side = serializers.CharField()
    date_to = serializers.DateField()
    currency_code = serializers.CharField()
    party_id = serializers.UUIDField(allow_null=True)
    overdue_only = serializers.BooleanField()
    outstanding_base = serializers.CharField()
    advances_base = serializers.CharField()
    net_base = serializers.CharField()
    aging = AgingSerializer()
    ledger_control_base = serializers.CharField(allow_null=True)
    document_control_base = serializers.CharField(allow_null=True)
    other_control_base = serializers.CharField(allow_null=True)
    difference_base = serializers.CharField(allow_null=True)
    reconciled = serializers.BooleanField(allow_null=True)
    count = serializers.IntegerField()
    next = serializers.CharField(allow_null=True)
    previous = serializers.CharField(allow_null=True)
    results = PortfolioRowSerializer(many=True)


class BankBalanceRowSerializer(serializers.Serializer):
    bank_account_id = serializers.UUIDField()
    account_id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField()
    currency_code = serializers.CharField()
    opening = serializers.CharField()
    inflow = serializers.CharField()
    outflow = serializers.CharField()
    closing = serializers.CharField()
    opening_base = serializers.CharField()
    inflow_base = serializers.CharField()
    outflow_base = serializers.CharField()
    closing_base = serializers.CharField()


class BankBalanceReportSerializer(serializers.Serializer):
    date_from = serializers.DateField(allow_null=True)
    date_to = serializers.DateField()
    division_id = serializers.UUIDField(allow_null=True)
    currency_code = serializers.CharField()
    opening_base = serializers.CharField()
    inflow_base = serializers.CharField()
    outflow_base = serializers.CharField()
    closing_base = serializers.CharField()
    accounts = BankBalanceRowSerializer(many=True)


class EvolutionSerializer(serializers.Serializer):
    month = serializers.DateField()
    income = serializers.CharField()
    expenses = serializers.CharField()
    net_income = serializers.CharField()


class DashboardSerializer(serializers.Serializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()
    currency_code = serializers.CharField()
    liquidity = serializers.CharField()
    receivable = serializers.CharField()
    payable = serializers.CharField()
    income = serializers.CharField()
    expenses = serializers.CharField()
    net_income = serializers.CharField()
    overdue_receivable = serializers.CharField(allow_null=True)
    overdue_payable = serializers.CharField(allow_null=True)
    evolution = EvolutionSerializer(many=True)


class ReportView(APIView):
    access_module = "reports"
    kind: str
    paged = False

    def get(self, request: Request, business_id: UUID) -> Response | HttpResponse:
        with selectors.read_snapshot():
            user = cast(User, request.user)
            business = get_business(user, business_id)
            require_module(user, business, "reports")
            allowed = REPORT_PARAMS[self.kind] | {"export"} | ({"page", "page_size"} if self.paged else set())
            validate_query(request, allowed)
            if "export" in request.query_params and request.query_params["export"] != "csv":
                raise ValidationError({"export": "Formato no disponible."})
            return self.build(request, business, user)

    def build(self, request: Request, business: Business, user: User) -> Response | HttpResponse:
        raise NotImplementedError

    @staticmethod
    def exported(request: Request) -> bool:
        return request.query_params.get("export") == "csv"


class TrialBalanceReportView(ReportView):
    kind = ReportKind.TRIAL_BALANCE

    @extend_schema(parameters=[*PERIOD, EXPORT], responses={200: TrialReportSerializer})
    def get(self, request: Request, business_id: UUID) -> Response | HttpResponse:
        return super().get(request, business_id)

    def build(self, request: Request, business: Business, user: User) -> Response | HttpResponse:
        data = selectors.trial_balance(business, period_params(request.query_params, business))
        if self.exported(request):
            rows = [
                *data["accounts"],
                {
                    "account_name": "Totales",
                    "opening": data["opening_difference"],
                    "debit": data["total_debit"],
                    "credit": data["total_credit"],
                    "balance": data["closing_difference"],
                },
            ]
            return csv_report(
                self.kind,
                rows,
                [
                    "account_code",
                    "account_name",
                    "kind",
                    "group_name",
                    "opening",
                    "debit",
                    "credit",
                    "balance",
                ],
            )
        return Response(data)


class BalanceSheetView(ReportView):
    kind = ReportKind.BALANCE_SHEET

    @extend_schema(
        parameters=[DATE_TO, COMPARE_TO, DIVISION, EXPORT], responses={200: BalanceReportSerializer}
    )
    def get(self, request: Request, business_id: UUID) -> Response | HttpResponse:
        return super().get(request, business_id)

    def build(self, request: Request, business: Business, user: User) -> Response | HttpResponse:
        period = period_params(request.query_params, business, cumulative=True)
        data = selectors.balance_sheet(
            business, period, comparison_params(request.query_params, period, cumulative=True)
        )
        if self.exported(request):
            totals = [
                {
                    "account_name": name,
                    "amount": value,
                    "comparison_amount": (data["comparison_totals"] or {}).get(name),
                }
                for name, value in data["totals"].items()
            ]
            return csv_report(
                self.kind,
                [*data["accounts"], *totals],
                ["account_code", "account_name", "kind", "group_name", "amount", "comparison_amount"],
            )
        return Response(data)


class ProfitAndLossView(ReportView):
    kind = ReportKind.PROFIT_AND_LOSS

    @extend_schema(
        parameters=[*PERIOD, COMPARE_FROM, COMPARE_TO, EXPORT], responses={200: ProfitReportSerializer}
    )
    def get(self, request: Request, business_id: UUID) -> Response | HttpResponse:
        return super().get(request, business_id)

    def build(self, request: Request, business: Business, user: User) -> Response | HttpResponse:
        period = period_params(request.query_params, business, start_default=True)
        data = selectors.profit_and_loss(business, period, comparison_params(request.query_params, period))
        if self.exported(request):
            totals = [
                {
                    "account_name": name,
                    "amount": value,
                    "comparison_amount": (data["comparison_totals"] or {}).get(name),
                }
                for name, value in data["totals"].items()
            ]
            return csv_report(
                self.kind,
                [*data["accounts"], *totals],
                ["account_code", "account_name", "kind", "group_name", "amount", "comparison_amount"],
            )
        return Response(data)


class GeneralLedgerView(ReportView):
    kind = ReportKind.GENERAL_LEDGER
    paged = True

    @extend_schema(parameters=[*PERIOD, ACCOUNT, *PAGING, EXPORT], responses={200: LedgerReportSerializer})
    def get(self, request: Request, business_id: UUID) -> Response | HttpResponse:
        return super().get(request, business_id)

    def build(self, request: Request, business: Business, user: User) -> Response | HttpResponse:
        account_id = uuid_param(request.query_params, "account_id")
        if account_id is None:
            raise ValidationError({"account_id": "Seleccione una cuenta."})
        account = get_object_or_404(Account.objects.filter(business=business), pk=account_id)
        period = period_params(request.query_params, business)
        data, rows = selectors.general_ledger(business, account, period)
        visible = {grant.code for grant in module_access(user, business)}
        if self.exported(request):
            result = selectors.ledger_rows(rows, Decimal(data["opening"]), visible)
            return csv_report(
                self.kind,
                result,
                [
                    "effective_date",
                    "reference",
                    "description",
                    "source_kind",
                    "currency_code",
                    "debit",
                    "credit",
                    "debit_base",
                    "credit_base",
                    "balance",
                ],
            )
        paginator = ApiPagination()
        page: Any = paginator.paginate_queryset(rows, request, view=self)
        result = selectors.ledger_rows(page, Decimal(data["opening"]), visible)
        return Response({**data, **paginator.get_paginated_response(result).data})


class PortfolioView(ReportView):
    kind = ReportKind.PORTFOLIO
    paged = True

    @extend_schema(
        parameters=[DATE_TO, SIDE, PARTY, OVERDUE, *PAGING, EXPORT],
        responses={200: PortfolioReportSerializer},
    )
    def get(self, request: Request, business_id: UUID) -> Response | HttpResponse:
        return super().get(request, business_id)

    def build(self, request: Request, business: Business, user: User) -> Response | HttpResponse:
        side, cutoff, party, overdue = portfolio_params(request.query_params, business)
        conf = selectors.PORTFOLIO[side]
        require_module(user, business, conf.invoice_resource)
        visible = {grant.code for grant in module_access(user, business)}
        data = selectors.portfolio(
            business, side, cutoff, party, overdue_only=overdue, visible_resources=visible
        )
        rows = data.pop("rows")
        if self.exported(request):
            return csv_report(
                self.kind,
                rows,
                [
                    "row_type",
                    "reference",
                    "party_name",
                    "document_date",
                    "due_date",
                    "days_overdue",
                    "currency_code",
                    "total",
                    "outstanding",
                    "outstanding_base",
                ],
            )
        paginator = ApiPagination()
        page: Any = paginator.paginate_queryset(rows, request, view=self)
        return Response({**data, **paginator.get_paginated_response(page).data})


class BankBalancesView(ReportView):
    kind = ReportKind.BANK_BALANCES

    @extend_schema(parameters=[*PERIOD, EXPORT], responses={200: BankBalanceReportSerializer})
    def get(self, request: Request, business_id: UUID) -> Response | HttpResponse:
        return super().get(request, business_id)

    def build(self, request: Request, business: Business, user: User) -> Response | HttpResponse:
        require_module(user, business, "bank_and_cash_accounts")
        data = selectors.bank_balances(business, period_params(request.query_params, business))
        if self.exported(request):
            return csv_report(
                self.kind,
                data["accounts"],
                [
                    "code",
                    "name",
                    "currency_code",
                    "opening",
                    "inflow",
                    "outflow",
                    "closing",
                    "opening_base",
                    "inflow_base",
                    "outflow_base",
                    "closing_base",
                ],
            )
        return Response(data)


class DashboardView(APIView):
    access_module = "reports"
    @extend_schema(parameters=[DATE_FROM, DATE_TO], responses=DashboardSerializer)
    def get(self, request: Request, business_id: UUID) -> Response:
        with selectors.read_snapshot():
            user = cast(User, request.user)
            business = get_business(user, business_id)
            require_module(user, business, "reports")
            validate_query(request, {"date_from", "date_to"})
            period = period_params(request.query_params, business, start_default=True)
            visible = {grant.code for grant in module_access(user, business)}
            return Response(selectors.dashboard(business, period, visible))


class SavedReportSerializer(StrictModelSerializer):
    owner = serializers.HiddenField(default=serializers.CurrentUserDefault())

    class Meta:
        model = SavedReport
        fields = ["id", "owner", "name", "report", "filters", "version"]
        read_only_fields = ["id", "version"]

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        report = attrs.get("report", getattr(self.instance, "report", None))
        filters = attrs.get("filters", getattr(self.instance, "filters", {}))
        business = self.context["view"].business()
        if report not in REPORT_PARAMS:
            raise ValidationError({"report": "Informe inválido."})
        verify_preset(cast(str, report), filters, business)
        return attrs


class SavedReportViewSet(CatalogViewSet):
    queryset = SavedReport.objects.all()
    serializer_class = SavedReportSerializer
    resource = "reports"

    def get_queryset(self):
        queryset = super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return queryset.none()
        return queryset.filter(owner=self.request.user)


class ReportOptionSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField()


class ReportOptionPageSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.CharField(allow_null=True)
    previous = serializers.CharField(allow_null=True)
    results = ReportOptionSerializer(many=True)


class ReportOptionsView(APIView):
    access_module = "reports"
    @extend_schema(parameters=PAGING, responses=ReportOptionPageSerializer)
    def get(self, request: Request, business_id: UUID, kind: str) -> Response:
        user = cast(User, request.user)
        business = get_business(user, business_id)
        require_module(user, business, "reports")
        validate_query(request, {"page", "page_size"})
        model: Any = {
            "accounts": Account,
            "divisions": Division,
            "customers": Customer,
            "suppliers": Supplier,
        }.get(kind)
        if model is None:
            raise ValidationError("Selector de informe no disponible.")
        if kind in ("customers", "suppliers"):
            require_module(user, business, "sales_invoices" if kind == "customers" else "purchase_invoices")
        rows = (
            model._default_manager.filter(business=business)
            .order_by("name", "id")
            .values("id", "code", "name")
        )
        paginator = ApiPagination()
        page: Any = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response(page)
