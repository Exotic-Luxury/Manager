from decimal import Decimal
from typing import Any, cast

from django.db import transaction
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.bank_and_cash_accounts.models import BankAccount
from apps.bank_rules.models import (
    AllocationMode,
    AmountMatcher,
    BankRule,
    BankRuleLine,
    BankStatementRow,
    Direction,
)
from apps.bank_rules.services import (
    apply_rule,
    audit,
    discard_application,
    import_rows,
    rule_snapshot,
    save_rule,
    suggestions,
)
from apps.businesses.access import lock_business
from apps.common.catalog_api import TenantRelatedField, TenantViewSet
from apps.common.concurrency import expected_version, require_version
from apps.common.filters import validate_query
from apps.common.json_contract import StrictSerializer
from apps.common.money import ExactDecimalField
from apps.customers.models import Customer
from apps.divisions.models import Division
from apps.ledger.api import VERSION
from apps.ledger.models import Account
from apps.projects.models import Project
from apps.suppliers.models import Supplier
from apps.users.models import User


class RuleLineInput(StrictSerializer):
    account_id = TenantRelatedField(
        source="account", queryset=Account.objects.all(), allow_null=True, required=False, default=None
    )
    project_id = TenantRelatedField(
        source="project", queryset=Project.objects.all(), allow_null=True, required=False, default=None
    )
    description = serializers.CharField(max_length=255, allow_blank=True, default="")
    mode = serializers.ChoiceField(choices=AllocationMode.choices)
    amount = ExactDecimalField(max_digits=24, decimal_places=8, min_value=0)


class RuleInput(StrictSerializer):
    name = serializers.CharField(max_length=255)
    direction = serializers.ChoiceField(choices=Direction.choices)
    bank_account_id = TenantRelatedField(
        source="bank_account",
        queryset=BankAccount.objects.all(),
        allow_null=True,
        required=False,
        default=None,
    )
    customer_id = TenantRelatedField(
        source="customer", queryset=Customer.objects.all(), allow_null=True, required=False, default=None
    )
    supplier_id = TenantRelatedField(
        source="supplier", queryset=Supplier.objects.all(), allow_null=True, required=False, default=None
    )
    division_id = TenantRelatedField(
        source="division", queryset=Division.objects.all(), allow_null=True, required=False, default=None
    )
    other_contact = serializers.CharField(max_length=255, allow_blank=True, default="")
    conditions = serializers.ListField(
        child=serializers.CharField(max_length=255), min_length=1, max_length=20
    )
    amount_matcher = serializers.ChoiceField(choices=AmountMatcher.choices, default=AmountMatcher.ANY)
    amount = ExactDecimalField(max_digits=24, decimal_places=8, min_value=0, default=Decimal(0))
    priority = serializers.IntegerField(min_value=0, max_value=100000, default=100)
    is_active = serializers.BooleanField(default=True)
    lines: serializers.ListSerializer[Any] = serializers.ListSerializer(
        child=RuleLineInput(), min_length=1, max_length=20
    )


class RuleLineOutput(serializers.ModelSerializer):
    account_id = serializers.UUIDField(allow_null=True)
    project_id = serializers.UUIDField(allow_null=True)

    class Meta:
        model = BankRuleLine
        fields = ["id", "account_id", "project_id", "description", "mode", "amount"]
        read_only_fields = fields


class RuleOutput(serializers.ModelSerializer):
    bank_account_id = serializers.UUIDField(allow_null=True)
    customer_id = serializers.UUIDField(allow_null=True)
    supplier_id = serializers.UUIDField(allow_null=True)
    division_id = serializers.UUIDField(allow_null=True)
    conditions = serializers.ListField(child=serializers.CharField())
    lines = RuleLineOutput(many=True)

    class Meta:
        model = BankRule
        fields = [
            "id",
            "name",
            "direction",
            "bank_account_id",
            "customer_id",
            "supplier_id",
            "division_id",
            "other_contact",
            "conditions",
            "amount_matcher",
            "amount",
            "priority",
            "is_active",
            "lines",
            "version",
        ]
        read_only_fields = fields


@extend_schema_view(
    create=extend_schema(request=RuleInput, responses={201: RuleOutput}),
    update=extend_schema(request=RuleInput, responses=RuleOutput, parameters=[VERSION]),
    partial_update=extend_schema(request=RuleInput, responses=RuleOutput, parameters=[VERSION]),
    destroy=extend_schema(parameters=[VERSION]),
)
class BankRuleViewSet(TenantViewSet, viewsets.ModelViewSet):
    resource = "bank_rules"
    queryset = BankRule.objects.prefetch_related("lines")
    serializer_class = RuleOutput

    def get_queryset(self):
        queryset = super().get_queryset()
        if not getattr(self, "swagger_fake_view", False) and self.action == "list":
            validate_query(self.request, {"page", "page_size"})
        return queryset

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = RuleInput(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        rule = save_rule(self.business(write=True), cast(User, request.user), serializer.validated_data)
        return Response(RuleOutput(rule).data, status=201, headers={"ETag": f'"{rule.version}"'})

    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        instance = self.get_object()
        serializer = RuleInput(
            data=request.data, context=self.get_serializer_context(), partial=kwargs.get("partial", False)
        )
        serializer.is_valid(raise_exception=True)
        rule = save_rule(
            self.business(write=True),
            cast(User, request.user),
            serializer.validated_data,
            key=instance.pk,
            version=expected_version(request),
        )
        return Response(RuleOutput(rule).data, headers={"ETag": f'"{rule.version}"'})

    @transaction.atomic
    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        actor = cast(User, request.user)
        business = lock_business(actor, self.business(write=True), "bank_rules")
        rule = BankRule.objects.select_for_update().get(business=business, pk=self.get_object().pk)
        require_version(rule.version, expected_version(request))
        if rule.bankstatementrow_set.exists():
            raise serializers.ValidationError("La regla tiene movimientos vinculados. Puede desactivarla.")
        before = rule_snapshot(rule)
        rule.version += 1
        audit(rule, actor, "deleted", before, None)
        rule.delete()
        return Response(status=204)


class RowInput(StrictSerializer):
    external_id = serializers.CharField(max_length=255, trim_whitespace=False)
    document_date = serializers.DateField()
    description = serializers.CharField(max_length=255, allow_blank=True)
    amount = ExactDecimalField(max_digits=24, decimal_places=8)


class ImportInput(StrictSerializer):
    bank_account_id = TenantRelatedField(source="bank", queryset=BankAccount.objects.all())
    rows: serializers.ListSerializer[Any] = serializers.ListSerializer(
        child=RowInput(), min_length=1, max_length=500
    )


class ApplyInput(StrictSerializer):
    rule_id = serializers.UUIDField()


class DiscardInput(StrictSerializer):
    document_version = serializers.IntegerField(min_value=1)


class RowOutput(serializers.ModelSerializer):
    bank_account_id = serializers.UUIDField()
    bank_account_name = serializers.CharField(source="bank_account.name")
    currency_code = serializers.CharField(source="bank_account.currency.currency_id")
    rule_id = serializers.UUIDField(allow_null=True)
    document_id = serializers.SerializerMethodField()
    document_resource = serializers.SerializerMethodField()
    document_status = serializers.SerializerMethodField()
    document_version = serializers.SerializerMethodField()

    class Meta:
        model = BankStatementRow
        fields = [
            "id",
            "bank_account_id",
            "bank_account_name",
            "currency_code",
            "external_id",
            "document_date",
            "description",
            "amount",
            "rule_id",
            "document_id",
            "document_resource",
            "document_status",
            "document_version",
            "version",
        ]

    def get_document_id(self, obj: BankStatementRow) -> str | None:
        return str(obj.receipt_id or obj.payment_id) if obj.receipt_id or obj.payment_id else None

    def get_document_resource(self, obj: BankStatementRow) -> str:
        return "receipts" if obj.amount > 0 else "payments"

    def get_document_status(self, obj: BankStatementRow) -> str:
        doc = obj.receipt or obj.payment
        return doc.status if doc else "unclassified"

    def get_document_version(self, obj: BankStatementRow) -> int | None:
        doc = obj.receipt or obj.payment
        return doc.version if doc else None


@extend_schema_view(list=extend_schema(parameters=[OpenApiParameter("bank_account_id", str)]))
class StatementRowViewSet(TenantViewSet, viewsets.ReadOnlyModelViewSet):
    resource = "bank_rules"
    queryset = BankStatementRow.objects.select_related("bank_account__currency", "receipt", "payment")
    serializer_class = RowOutput

    def get_queryset(self):
        queryset = super().get_queryset()
        if not getattr(self, "swagger_fake_view", False) and self.action == "list":
            validate_query(self.request, {"page", "page_size", "bank_account_id"})
            if "bank_account_id" in self.request.query_params:
                queryset = queryset.filter(
                    bank_account_id=serializers.UUIDField().run_validation(
                        self.request.query_params["bank_account_id"]
                    )
                )
        return queryset

    @extend_schema(request=ImportInput, responses={201: RowOutput(many=True)})
    @action(detail=False, methods=["post"], url_path="import_rows")
    def import_rows(self, request: Request, **kwargs: Any) -> Response:
        serializer = ImportInput(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        rows = import_rows(self.business(write=True), cast(User, request.user), **serializer.validated_data)
        return Response(RowOutput(rows, many=True).data, status=201)

    @extend_schema(responses=RuleOutput(many=True))
    @action(detail=True, methods=["get"])
    def suggestions(self, request: Request, **kwargs: Any) -> Response:
        row = self.get_object()
        return Response(RuleOutput(suggestions(row), many=True).data)

    @extend_schema(request=ApplyInput, responses=RowOutput, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def apply(self, request: Request, **kwargs: Any) -> Response:
        serializer = ApplyInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        row = apply_rule(
            self.business(write=True),
            cast(User, request.user),
            self.get_object().pk,
            serializer.validated_data["rule_id"],
            expected_version(request),
        )
        return Response(RowOutput(row).data)

    @extend_schema(request=DiscardInput, responses=RowOutput, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def discard(self, request: Request, **kwargs: Any) -> Response:
        serializer = DiscardInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        row = discard_application(
            self.business(write=True),
            cast(User, request.user),
            self.get_object().pk,
            expected_version(request),
            serializer.validated_data["document_version"],
        )
        return Response(RowOutput(row).data)
