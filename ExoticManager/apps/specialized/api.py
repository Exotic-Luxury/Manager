from collections.abc import Callable
from typing import Any, cast

from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response

from apps.businesses.access import lock_business
from apps.common.catalog import validate_instance
from apps.common.catalog_api import TenantViewSet
from apps.common.concurrency import expected_version, require_version
from apps.common.filters import validate_query
from apps.common.json_contract import StrictSerializer
from apps.ledger.api import VERSION
from apps.ledger.selectors import with_posting_ids
from apps.specialized.models import SpecializedDocument
from apps.specialized.services import audit
from apps.users.models import User


class EmptyInput(StrictSerializer):
    pass


class ReverseInput(StrictSerializer):
    effective_date = serializers.DateField()
    reason = serializers.CharField(max_length=255)


class DocumentFields(StrictSerializer):
    reference = serializers.CharField(max_length=255, allow_blank=True, trim_whitespace=False, default="")
    document_date = serializers.DateField()
    description = serializers.CharField(max_length=255, allow_blank=True, default="")


class DocumentOutput(serializers.ModelSerializer):
    posting_id = serializers.SerializerMethodField()
    reversal_id = serializers.SerializerMethodField()

    def get_posting_id(self, obj: SpecializedDocument) -> str | None:
        if hasattr(obj, "_posting_id"):
            return str(obj._posting_id) if obj._posting_id else None
        row = obj.source.postings.filter(reversal_of__isnull=True).first() if obj.source else None
        return str(row.pk) if row else None

    def get_reversal_id(self, obj: SpecializedDocument) -> str | None:
        if hasattr(obj, "_reversal_id"):
            return str(obj._reversal_id) if obj._reversal_id else None
        row = obj.source.postings.filter(reversal_of__isnull=False).first() if obj.source else None
        return str(row.pk) if row else None


class SpecializedViewSet(TenantViewSet, viewsets.ModelViewSet):
    input_class: type[serializers.Serializer]
    line_model: type | None = None
    post_handler: Callable[..., Any]
    reverse_handler: Callable[..., Any]
    kind: str
    exact_fields: tuple[str, ...] = ("reference",)

    def get_queryset(self):
        queryset = super().get_queryset()
        if not getattr(self, "swagger_fake_view", False) and self.action == "list":
            validate_query(self.request, {"page", "page_size", *self.exact_fields})
            for key in self.exact_fields:
                if key in self.request.query_params:
                    value = (
                        serializers.UUIDField().run_validation(self.request.query_params[key])
                        if key.endswith("_id")
                        else self.request.query_params[key]
                    )
                    queryset = queryset.filter(**{key: value})
        if getattr(self, "action", None) in ("list", "retrieve"):
            queryset = with_posting_ids(queryset)
        return queryset

    def _draft(self, document: SpecializedDocument):
        if document.status != "draft":
            raise serializers.ValidationError("Solo se pueden modificar borradores.")

    def _locked(self, business, request):
        obj = self.get_object()
        document = (
            self.get_queryset().model._default_manager.select_for_update().get(business=business, pk=obj.pk)
        )
        require_version(document.version, expected_version(request))
        return document

    def _save(self, document, actor, data, creating):
        from apps.audit.services import model_snapshot

        before = None if creating else model_snapshot(document)
        values = dict(data)
        lines = values.pop("lines", None)
        for key, value in values.items():
            setattr(document, key, value)
        if not creating:
            document.version += 1
        validate_instance(document)
        document.save()
        if lines is not None:
            if self.line_model is None:
                raise serializers.ValidationError("El documento no permite partidas.")
            from apps.custom_fields.extended_values import restore_line_fields, snapshot_line_fields

            preserved = snapshot_line_fields(document, lines)
            document.lines.all().delete()
            for position, payload in enumerate(lines, 1):
                fields = dict(payload)
                source_id = fields.pop("line_id", None)
                line = self.line_model(
                    business=document.business, document=document, position=position, **fields
                )
                validate_instance(line)
                line.save()
                restore_line_fields(line, source_id, preserved)
        audit(document, actor, self.resource, "created" if creating else "updated", before)
        return Response(
            self.get_serializer(document).data,
            status=201 if creating else 200,
            headers={"ETag": f'"{document.version}"'},
        )

    @transaction.atomic
    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        actor = cast(User, request.user)
        business = lock_business(actor, self.business(write=True), self.resource)
        serializer = self.input_class(data=request.data, context=self.get_serializer_context())
        serializer.is_valid(raise_exception=True)
        document = self.get_queryset().model(business=business)
        return self._save(document, actor, serializer.validated_data, True)

    @transaction.atomic
    def update(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        actor = cast(User, request.user)
        business = lock_business(actor, self.business(write=True), self.resource)
        document = self._locked(business, request)
        self._draft(document)
        serializer = self.input_class(
            data=request.data, context=self.get_serializer_context(), partial=kwargs.get("partial", False)
        )
        serializer.is_valid(raise_exception=True)
        return self._save(document, actor, serializer.validated_data, False)

    @transaction.atomic
    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        from apps.audit.services import model_snapshot, record_change

        actor = cast(User, request.user)
        business = lock_business(actor, self.business(write=True), self.resource)
        document = self._locked(business, request)
        self._draft(document)
        record_change(
            business=business,
            actor=actor,
            resource=self.resource,
            object_id=document.pk,
            version=document.version + 1,
            action="deleted",
            before=model_snapshot(document),
            after=None,
        )
        document.delete()
        return Response(status=204)

    @extend_schema(request=EmptyInput, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    @transaction.atomic
    def post(self, request: Request, **kwargs: Any) -> Response:
        actor = cast(User, request.user)
        business = lock_business(actor, self.business(write=True), self.resource)
        document = self._locked(business, request)
        self._draft(document)
        serializer = EmptyInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.post_handler(document, actor, self.kind)
        return Response(self.get_serializer(document).data, headers={"ETag": f'"{document.version}"'})

    @extend_schema(request=ReverseInput, parameters=[VERSION])
    @action(detail=True, methods=["post"])
    @transaction.atomic
    def reverse(self, request: Request, **kwargs: Any) -> Response:
        actor = cast(User, request.user)
        business = lock_business(actor, self.business(write=True), self.resource)
        document = self._locked(business, request)
        serializer = ReverseInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        self.reverse_handler(document, actor, self.kind, **serializer.validated_data)
        return Response(self.get_serializer(document).data, headers={"ETag": f'"{document.version}"'})
