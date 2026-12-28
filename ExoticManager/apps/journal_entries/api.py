from __future__ import annotations

from decimal import Decimal
from typing import Any, cast
from uuid import UUID

from drf_spectacular.utils import extend_schema, extend_schema_field, extend_schema_view
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.common.catalog_api import TenantRelatedField, TenantViewSet
from apps.common.concurrency import expected_version
from apps.common.json_contract import StrictSerializer
from apps.common.money import ExactDecimalField
from apps.currencies.models import BusinessCurrency
from apps.divisions.models import Division
from apps.journal_entries.models import JournalEntry, JournalEntryLine
from apps.journal_entries.services import (
    create_journal,
    delete_journal,
    post_journal,
    reverse_journal,
    update_journal,
)
from apps.ledger.api import VERSION
from apps.ledger.models import Account, Posting
from apps.ledger.selectors import with_posting_ids
from apps.projects.models import Project
from apps.users.models import User


class LineInputSerializer(StrictSerializer):
    account_id = TenantRelatedField(source="account", queryset=Account.objects.all())
    currency_id = TenantRelatedField(source="currency", queryset=BusinessCurrency.objects.all())
    debit = ExactDecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    credit = ExactDecimalField(max_digits=24, decimal_places=8, default=Decimal(0))
    division_id = TenantRelatedField(
        source="division", queryset=Division.objects.all(), allow_null=True, required=False
    )
    description = serializers.CharField(max_length=255, allow_blank=True, default="")

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if "account" not in attrs or "currency" not in attrs:
            raise serializers.ValidationError("Cada partida requiere cuenta y moneda.")
        attrs.setdefault("debit", Decimal(0))
        attrs.setdefault("credit", Decimal(0))
        attrs.setdefault("description", "")
        attrs.setdefault("division", None)
        debit, credit = attrs["debit"], attrs["credit"]
        if debit < 0 or credit < 0 or (debit > 0) == (credit > 0):
            raise serializers.ValidationError("Cada partida requiere un único lado positivo.")
        return attrs


class JournalProjectLineInputSerializer(LineInputSerializer):
    line_id = serializers.UUIDField(required=False, allow_null=True)
    project_id = TenantRelatedField(source="project", queryset=Project.objects.all(), allow_null=True, required=False)


class JournalInputSerializer(StrictSerializer):
    entry_date = serializers.DateField()
    description = serializers.CharField(max_length=255, allow_blank=True, default="")
    lines: serializers.ListSerializer[Any] = serializers.ListSerializer(
        child=JournalProjectLineInputSerializer(), max_length=200, allow_empty=True
    )


class ReversalInputSerializer(StrictSerializer):
    effective_date = serializers.DateField()
    reason = serializers.CharField(max_length=255)


class JournalLineSerializer(serializers.ModelSerializer):
    project_id = serializers.UUIDField(allow_null=True)
    account_id = serializers.UUIDField()
    currency_id = serializers.UUIDField()
    division_id = serializers.UUIDField(allow_null=True)
    account_code = serializers.CharField(source="account.code")
    currency_code = serializers.CharField(source="currency.currency_id")

    class Meta:
        model = JournalEntryLine
        fields = [
            "id",
            "account_id",
            "account_code",
            "currency_id",
            "currency_code",
            "debit",
            "credit",
            "division_id",
            "project_id",
            "description",
            "position",
        ]
        read_only_fields = fields


def original_posting(source_id: UUID | None) -> Posting | None:
    return (
        Posting.objects.filter(source_id=source_id, reversal_of__isnull=True, is_finalized=True).first()
        if source_id
        else None
    )


class JournalSerializer(serializers.ModelSerializer):
    lines = JournalLineSerializer(many=True)
    posting_id = serializers.SerializerMethodField()
    reversal_id = serializers.SerializerMethodField()

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_posting_id(self, obj: JournalEntry) -> UUID | None:
        if hasattr(obj, "_posting_id"):
            return obj._posting_id
        posting = original_posting(obj.source_id)
        return posting.pk if posting else None

    @extend_schema_field(serializers.UUIDField(allow_null=True))
    def get_reversal_id(self, obj: JournalEntry) -> UUID | None:
        if hasattr(obj, "_reversal_id"):
            return obj._reversal_id
        if obj.source_id:
            return (
                Posting.objects.filter(source_id=obj.source_id, reversal_of__isnull=False)
                .values_list("id", flat=True)
                .first()
            )
        return None

    class Meta:
        model = JournalEntry
        fields = [
            "id",
            "entry_date",
            "description",
            "reference",
            "status",
            "version",
            "posted_at",
            "posting_id",
            "reversal_id",
            "lines",
        ]
        read_only_fields = fields


@extend_schema_view(
    create=extend_schema(request=JournalInputSerializer, responses={201: JournalSerializer}),
    update=extend_schema(request=JournalInputSerializer, responses=JournalSerializer, parameters=[VERSION]),
    partial_update=extend_schema(
        request=JournalInputSerializer, responses=JournalSerializer, parameters=[VERSION]
    ),
    destroy=extend_schema(parameters=[VERSION]),
)
class JournalViewSet(TenantViewSet, viewsets.ModelViewSet):
    queryset = JournalEntry.objects.prefetch_related("lines__account", "lines__currency")
    serializer_class = JournalSerializer
    resource = "journal_entries"

    def get_queryset(self):
        queryset = super().get_queryset()
        if getattr(self, "action", None) in ("list", "retrieve"):
            queryset = with_posting_ids(queryset, finalized_original=True)
        return queryset

    def output(self, entry: JournalEntry, *, created: bool = False) -> Response:
        return Response(
            self.get_serializer(entry).data,
            status=201 if created else 200,
            headers={"ETag": f'"{entry.version}"'},
        )

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        business = self.business(write=True)
        serializer = JournalInputSerializer(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        return self.output(
            create_journal(business=business, actor=cast(User, request.user), **serializer.validated_data),
            created=True,
        )

    def retrieve(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        return self.output(self.get_object())

    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        business = self.business(write=True)
        serializer = JournalInputSerializer(
            data=request.data, partial=kwargs.get("partial", False), context=self.get_serializer_context()
        )
        serializer.is_valid(raise_exception=True)
        return self.output(
            update_journal(
                business=business,
                actor=cast(User, request.user),
                entry_id=self.kwargs["pk"],
                version=expected_version(request),
                data=dict(serializer.validated_data),
            )
        )

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        delete_journal(
            business=self.business(write=True),
            actor=cast(User, request.user),
            entry_id=self.kwargs["pk"],
            version=expected_version(request),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(request=None, responses=JournalSerializer, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def post(self, request: Request, pk: UUID, business_id: UUID) -> Response:
        return self.output(
            post_journal(
                business=self.business(write=True),
                actor=cast(User, request.user),
                entry_id=pk,
                version=expected_version(request),
            )
        )

    @extend_schema(request=ReversalInputSerializer, responses=JournalSerializer, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    def reverse(self, request: Request, pk: UUID, business_id: UUID) -> Response:
        serializer = ReversalInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self.output(
            reverse_journal(
                business=self.business(write=True),
                actor=cast(User, request.user),
                entry_id=pk,
                version=expected_version(request),
                **serializer.validated_data,
            )
        )
