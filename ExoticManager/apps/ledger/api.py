from decimal import Decimal
from typing import Any, cast
from uuid import UUID

from django.db.models import Q, Sum
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field, extend_schema_view
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.businesses.access import get_business, require_module, require_owner
from apps.businesses.models import Business
from apps.common.catalog_api import CatalogViewSet, TenantRelatedField, TenantViewSet
from apps.common.concurrency import expected_version
from apps.common.filters import validate_query
from apps.common.json_contract import StrictModelSerializer
from apps.ledger.models import Account, AccountGroup, AccountingPeriod, DocumentSequence, Posting, PostingLine
from apps.ledger.services import close_period
from apps.users.models import User

VERSION = OpenApiParameter("If-Match", str, OpenApiParameter.HEADER, required=True)


class AccountGroupSerializer(StrictModelSerializer):
    parent_id = TenantRelatedField(
        source="parent", queryset=AccountGroup.objects.all(), required=False, allow_null=True
    )

    class Meta:
        model = AccountGroup
        fields = ["id", "code", "name", "kind", "parent_id", "version"]
        read_only_fields = ["id", "version"]


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("code", str)]))
class AccountGroupViewSet(CatalogViewSet):
    queryset = AccountGroup.objects.all()
    serializer_class = AccountGroupSerializer
    resource = "ledger"
    exact_fields = ("code",)


class AccountSerializer(StrictModelSerializer):
    group_id = TenantRelatedField(source="group", queryset=AccountGroup.objects.all())
    group_kind = serializers.CharField(source="group.kind", read_only=True)

    class Meta:
        model = Account
        fields = ["id", "code", "name", "group_id", "group_kind", "role", "is_active", "version"]
        read_only_fields = ["id", "version"]


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("code", str)]))
class AccountViewSet(CatalogViewSet):
    queryset = Account.objects.select_related("group")
    serializer_class = AccountSerializer
    resource = "ledger"
    exact_fields = ("code",)


class PeriodSerializer(StrictModelSerializer):
    class Meta:
        model = AccountingPeriod
        fields = ["id", "name", "start_date", "end_date", "status", "closed_at", "version"]
        read_only_fields = ["id", "status", "closed_at", "version"]


class PeriodViewSet(CatalogViewSet):
    queryset = AccountingPeriod.objects.all()
    serializer_class = PeriodSerializer
    resource = "ledger"

    @extend_schema(request=None, responses=PeriodSerializer, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def close(self, request: Request, pk: UUID, business_id: UUID) -> Response:
        period = close_period(
            actor=cast(User, request.user),
            business=self.business(write=True),
            period_id=pk,
            version=expected_version(request),
        )
        return Response(self.get_serializer(period).data, headers={"ETag": f'"{period.version}"'})


class SequenceSerializer(StrictModelSerializer):
    class Meta:
        model = DocumentSequence
        fields = ["id", "kind", "prefix", "width", "next_value", "version"]
        read_only_fields = ["id", "kind", "version"]


class SequenceViewSet(CatalogViewSet):
    queryset = DocumentSequence.objects.all()
    serializer_class = SequenceSerializer
    resource = "ledger"
    http_method_names = ["get", "put", "patch", "head", "options"]

    def business(self, *, write: bool = False) -> Business:
        business = super().business(write=write)
        if write:
            require_owner(cast(User, self.request.user), business)
        return business


class PostingLineSerializer(serializers.ModelSerializer):
    project_id = serializers.UUIDField(allow_null=True)
    currency_code = serializers.CharField(source="currency.currency_id")
    division_id = serializers.UUIDField(allow_null=True)
    account_id = serializers.UUIDField()
    source_line_id = serializers.UUIDField()

    class Meta:
        model = PostingLine
        fields = [
            "id",
            "position",
            "account_id",
            "account_code",
            "account_name",
            "currency_code",
            "exchange_rate",
            "debit",
            "credit",
            "debit_base",
            "credit_base",
            "description",
            "division_id",
            "project_id",
            "source_line_id",
        ]
        read_only_fields = fields


class PostingSerializer(serializers.ModelSerializer):
    resource_document_id = serializers.SerializerMethodField()

    @extend_schema_field(serializers.UUIDField())
    def get_resource_document_id(self,obj: Posting) -> UUID:
        from apps.ledger.selectors import resource_document_id
        return resource_document_id(obj.source)

    source_kind = serializers.CharField(source="source.kind")
    document_id = serializers.UUIDField(source="source.document_id")
    base_currency_code = serializers.CharField(source="base_currency.currency_id")
    reversal_of_id = serializers.UUIDField(allow_null=True)
    period_id = serializers.UUIDField()
    lines = PostingLineSerializer(many=True)
    debit_total = serializers.SerializerMethodField()
    credit_total = serializers.SerializerMethodField()

    @extend_schema_field(serializers.CharField())
    def get_debit_total(self, obj: Posting) -> str:
        return str(sum((line.debit_base for line in obj.lines.all()), Decimal(0)))

    @extend_schema_field(serializers.CharField())
    def get_credit_total(self, obj: Posting) -> str:
        return str(sum((line.credit_base for line in obj.lines.all()), Decimal(0)))

    class Meta:
        model = Posting
        fields = [
            "id",
            "reference",
            "effective_date",
            "description",
            "source_kind",
            "document_id",
            "resource_document_id",
            "period_id",
            "base_currency_code",
            "reversal_of_id",
            "lines",
            "debit_total",
            "credit_total",
            "created_at",
        ]
        read_only_fields = fields


class PostingViewSet(TenantViewSet, viewsets.ReadOnlyModelViewSet):
    queryset = (
        Posting.objects.filter(is_finalized=True)
        .select_related("source", "base_currency")
        .prefetch_related("lines__currency")
    )
    serializer_class = PostingSerializer
    resource = "ledger"


class TrialBalanceLineSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    account_code = serializers.CharField()
    account_name = serializers.CharField()
    kind = serializers.CharField()
    debit = serializers.CharField()
    credit = serializers.CharField()
    balance = serializers.CharField()


class TrialBalanceSerializer(serializers.Serializer):
    date_to = serializers.DateField(allow_null=True)
    currency_code = serializers.CharField()
    total_debit = serializers.CharField()
    total_credit = serializers.CharField()
    balanced = serializers.BooleanField()
    accounts = TrialBalanceLineSerializer(many=True)


class TrialBalanceView(APIView):
    access_module = "ledger"
    @extend_schema(
        parameters=[OpenApiParameter("date_to", {"type": "string", "format": "date"})],
        responses=TrialBalanceSerializer,
    )
    def get(self, request: Request, business_id: UUID) -> Response:
        user = cast(User, request.user)
        business = get_business(user, business_id)
        require_module(user, business, "ledger")
        validate_query(request, {"date_to"})
        date_to = (
            serializers.DateField().run_validation(request.query_params["date_to"])
            if "date_to" in request.query_params
            else None
        )
        filtering = Q(posting_lines__posting__is_finalized=True)
        if date_to is not None:
            filtering &= Q(posting_lines__posting__effective_date__lte=date_to)
        accounts = (
            Account.objects.filter(business=business)
            .select_related("group")
            .annotate(
                balance_debit=Sum("posting_lines__debit_base", filter=filtering, default=Decimal(0)),
                balance_credit=Sum("posting_lines__credit_base", filter=filtering, default=Decimal(0)),
            )
        )
        rows: list[dict[str, Any]] = []
        debit = Decimal(0)
        credit = Decimal(0)
        for account in accounts:
            d, c = account.balance_debit, account.balance_credit
            debit += d
            credit += c
            rows.append(
                {
                    "account_id": str(account.pk),
                    "account_code": account.code,
                    "account_name": account.name,
                    "kind": account.group.kind,
                    "debit": str(d),
                    "credit": str(c),
                    "balance": str(d - c),
                }
            )
        return Response(
            {
                "date_to": date_to,
                "currency_code": business.currency_code,
                "total_debit": str(debit),
                "total_credit": str(credit),
                "balanced": debit == credit,
                "accounts": rows,
            }
        )
