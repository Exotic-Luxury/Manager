from __future__ import annotations

from typing import Any, cast
from uuid import UUID

from drf_spectacular.utils import extend_schema, extend_schema_field, extend_schema_view
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.common.catalog_api import TenantRelatedField, TenantViewSet
from apps.common.concurrency import expected_version
from apps.common.json_contract import StrictSerializer
from apps.common.money import ExactDecimalField
from apps.customers.models import Customer
from apps.divisions.models import Division
from apps.inventory_items.models import InventoryItem
from apps.inventory_locations.models import InventoryLocation
from apps.journal_entries.api import LineInputSerializer, ReversalInputSerializer, original_posting
from apps.ledger.api import VERSION
from apps.ledger.models import Posting
from apps.opening_balances.models import (
    OpeningBalanceImport,
    OpeningBalanceLine,
    OpeningInventoryCommitment,
    OpeningInventoryItem,
    OpeningInventoryLocation,
)
from apps.opening_balances.services import create_opening_balance, reverse_opening_balance
from apps.suppliers.models import Supplier
from apps.users.models import User


class OpeningLocationInput(StrictSerializer):
    location_id = TenantRelatedField(source="location", queryset=InventoryLocation.objects.filter(is_active=True))
    quantity = ExactDecimalField(max_digits=24, decimal_places=10)


class OpeningCommitmentInput(StrictSerializer):
    supplier_id = TenantRelatedField(source="supplier", queryset=Supplier.objects.all(), required=False, allow_null=True)
    customer_id = TenantRelatedField(source="customer", queryset=Customer.objects.all(), required=False, allow_null=True)
    quantity = ExactDecimalField(max_digits=24, decimal_places=10)


class OpeningInventoryInput(StrictSerializer):
    inventory_item_id = TenantRelatedField(source="inventory_item", queryset=InventoryItem.objects.filter(is_active=True))
    division_id = TenantRelatedField(source="division", queryset=Division.objects.all(), required=False, allow_null=True)
    value_base = ExactDecimalField(max_digits=24, decimal_places=8)
    locations: serializers.ListSerializer[Any] = serializers.ListSerializer(child=OpeningLocationInput(), max_length=200)
    commitments: serializers.ListSerializer[Any] = serializers.ListSerializer(child=OpeningCommitmentInput(), max_length=200, required=False)


class OpeningInputSerializer(StrictSerializer):
    effective_date = serializers.DateField()
    description = serializers.CharField(max_length=255, allow_blank=True, default="")
    lines: serializers.ListSerializer[Any] = serializers.ListSerializer(
        child=LineInputSerializer(), max_length=200
    )
    inventory: serializers.ListSerializer[Any] = serializers.ListSerializer(child=OpeningInventoryInput(), max_length=200, required=False)


class OpeningLineSerializer(serializers.ModelSerializer):
    account_id = serializers.UUIDField()
    currency_id = serializers.UUIDField()
    division_id = serializers.UUIDField(allow_null=True)

    class Meta:
        model = OpeningBalanceLine
        fields = [
            "id",
            "account_id",
            "currency_id",
            "debit",
            "credit",
            "division_id",
            "position",
            "description",
        ]
        read_only_fields = fields


class OpeningLocationOutput(serializers.ModelSerializer):
    location_id = serializers.UUIDField()
    location_name = serializers.CharField(source="location.name")

    class Meta:
        model = OpeningInventoryLocation
        fields = ["id", "location_id", "location_name", "quantity"]
        read_only_fields = fields


class OpeningCommitmentOutput(serializers.ModelSerializer):
    customer_id = serializers.UUIDField(allow_null=True)
    supplier_id = serializers.UUIDField(allow_null=True)

    class Meta:
        model = OpeningInventoryCommitment
        fields = ["id", "customer_id", "supplier_id", "quantity"]
        read_only_fields = fields


class OpeningInventoryOutput(serializers.ModelSerializer):
    inventory_item_id = serializers.UUIDField()
    inventory_account_id = serializers.UUIDField()
    item_name = serializers.CharField(source="inventory_item.name")
    division_id = serializers.UUIDField(allow_null=True)
    locations = OpeningLocationOutput(many=True)
    commitments = OpeningCommitmentOutput(many=True)

    class Meta:
        model = OpeningInventoryItem
        fields = ["id", "inventory_item_id", "item_name", "inventory_account_id", "division_id", "owned_quantity", "value_base", "locations", "commitments"]
        read_only_fields = fields


class OpeningSerializer(serializers.ModelSerializer):
    lines = OpeningLineSerializer(many=True)
    inventory = OpeningInventoryOutput(source="inventory_items", many=True)
    posting_id = serializers.SerializerMethodField()
    reversal_id = serializers.SerializerMethodField()

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_posting_id(self, obj: OpeningBalanceImport) -> UUID | None:
        posting = original_posting(obj.source_id)
        return posting.pk if posting else None

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_reversal_id(self, obj: OpeningBalanceImport) -> UUID | None:
        return (
            Posting.objects.filter(source_id=obj.source_id, reversal_of__isnull=False)
            .values_list("id", flat=True)
            .first()
            if obj.source_id
            else None
        )

    class Meta:
        model = OpeningBalanceImport
        fields = [
            "id",
            "effective_date",
            "description",
            "reference",
            "version",
            "posting_id",
            "reversal_id",
            "lines",
            "inventory",
            "stock_finalized",
            "stock_reversal_date",
        ]
        read_only_fields = fields


@extend_schema_view(create=extend_schema(request=OpeningInputSerializer, responses={201: OpeningSerializer}))
class OpeningViewSet(TenantViewSet, viewsets.ModelViewSet):
    queryset = OpeningBalanceImport.objects.prefetch_related("lines", "inventory_items__locations", "inventory_items__commitments")
    serializer_class = OpeningSerializer
    resource = "opening_balances"
    http_method_names = ["get", "post", "head", "options"]

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        serializer = OpeningInputSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        opening = create_opening_balance(
            business=self.business(write=True), actor=cast(User, request.user), **serializer.validated_data
        )
        return Response(
            self.get_serializer(opening).data, status=201, headers={"ETag": f'"{opening.version}"'}
        )

    @extend_schema(request=ReversalInputSerializer, responses=OpeningSerializer, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def reverse(self, request: Request, pk: UUID, business_id: UUID) -> Response:
        serializer = ReversalInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        opening = reverse_opening_balance(
            business=self.business(write=True),
            actor=cast(User, request.user),
            entry_id=pk,
            version=expected_version(request),
            **serializer.validated_data,
        )
        return Response(self.get_serializer(opening).data, headers={"ETag": f'"{opening.version}"'})
