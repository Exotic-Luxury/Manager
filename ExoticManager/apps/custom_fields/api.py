from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, cast
from uuid import UUID

from django.db import transaction
from django.http import Http404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.services import model_snapshot, record_change
from apps.businesses.access import get_business, lock_business, require_module
from apps.common.catalog import validate_instance
from apps.common.catalog_api import CatalogViewSet
from apps.common.concurrency import expected_version, require_version
from apps.common.json_contract import StrictModelSerializer, StrictSerializer
from apps.custom_fields.extended_registry import EXTENDED_TARGETS
from apps.custom_fields.extended_values import field_output, update_extended
from apps.custom_fields.extended_values import output as extended_output
from apps.custom_fields.images import validated_image_bytes
from apps.custom_fields.models import TARGETS, CustomFieldDefinition, CustomFieldValue, FieldType
from apps.customers.models import Customer
from apps.inventory_items.models import InventoryItem
from apps.non_inventory_items.models import NonInventoryItem
from apps.suppliers.models import Supplier
from apps.taxes.models import TaxCode
from apps.users.models import User

TARGET_MODELS = {
    "customers": Customer,
    "suppliers": Supplier,
    "inventory_items": InventoryItem,
    "non_inventory_items": NonInventoryItem,
    "taxes": TaxCode,
}


class FieldDefinitionSerializer(StrictModelSerializer):
    options = serializers.ListField(
        child=serializers.CharField(max_length=255), required=False, allow_empty=True
    )

    class Meta:
        model = CustomFieldDefinition
        fields = [
            "id",
            "code",
            "name",
            "resource",
            "field_type",
            "options",
            "is_active",
            "description",
            "position",
            "display_on_view",
            "show_at_top",
            "exclude_from_copying",
            "locked_for_manual_editing",
            "version",
        ]
        read_only_fields = ["id", "version"]


class FieldDefinitionViewSet(CatalogViewSet):
    queryset = CustomFieldDefinition.objects.all()
    serializer_class = FieldDefinitionSerializer
    resource = "custom_fields"


class FieldValueInput(StrictSerializer):
    field_id = serializers.UUIDField()
    value = serializers.JSONField(allow_null=True)


class FieldValuesInput(StrictSerializer):
    values: serializers.ListSerializer[Any] = serializers.ListSerializer(
        child=FieldValueInput(), max_length=100
    )


class FieldValueSerializer(serializers.Serializer):
    field_id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField()
    field_type = serializers.CharField()
    options = serializers.ListField(child=serializers.CharField())
    value = serializers.JSONField(allow_null=True)
    description = serializers.CharField()
    display_on_view = serializers.BooleanField()
    show_at_top = serializers.BooleanField()
    locked = serializers.BooleanField()


class FieldValuesResult(serializers.Serializer):
    version = serializers.IntegerField()
    values = FieldValueSerializer(many=True)


def normalize_value(definition: CustomFieldDefinition, value: Any) -> Any:
    if value is None:
        return None
    kind = definition.field_type
    if (
        kind in (FieldType.TEXT, FieldType.PARAGRAPH, FieldType.QR_CODE)
        and isinstance(value, str)
        and len(value) <= 4000
    ):
        if kind != FieldType.QR_CODE or len(value.encode("utf-8")) <= 2000:
            return value
    if kind == FieldType.IMAGE:
        try:
            validated_image_bytes(value)
            return value
        except ValueError:
            pass
    if kind == FieldType.CHECKBOX and isinstance(value, bool):
        return value
    if kind == FieldType.NUMBER and isinstance(value, str):
        try:
            number = Decimal(value)
            if number.is_finite() and len(value) <= 64:
                return value
        except InvalidOperation:
            pass
    if kind == FieldType.DATE and isinstance(value, str):
        try:
            if date.fromisoformat(value).isoformat() == value:
                return value
        except ValueError:
            pass
    if kind == FieldType.SELECT and isinstance(value, str) and value in definition.options:
        return value
    if (
        kind == FieldType.MULTI_SELECT
        and isinstance(value, list)
        and all(isinstance(v, str) and v in definition.options for v in value)
    ):
        if len(set(value)) == len(value):
            return value
    raise ValidationError(f"Valor inválido para {definition.name}.")


def results(business, resource: str, entity) -> list[dict]:
    target = TARGETS[resource]
    fields = CustomFieldDefinition.objects.filter(business=business, resource=resource, is_active=True)
    values = {
        record.definition_id: record.value
        for record in CustomFieldValue.objects.filter(
            business=business,
            **{target: entity},
        )
    }
    return [field_output(f, values.get(f.pk)) for f in fields]


class FieldValuesView(APIView):
    @staticmethod
    def access_module(kwargs):
        resource = kwargs["resource"]
        if resource in EXTENDED_TARGETS:
            return EXTENDED_TARGETS[resource].module
        if resource not in TARGET_MODELS:
            raise Http404
        return resource


    @extend_schema(responses=FieldValuesResult)
    def get(self, request: Request, business_id: UUID, resource: str, record_id: UUID) -> Response:
        if resource in EXTENDED_TARGETS:
            actor = cast(User, request.user)
            business = get_business(actor, business_id)
            target = EXTENDED_TARGETS[resource]
            require_module(actor, business, target.module)
            target.resolve(business, record_id)
            return Response(extended_output(business, resource, record_id))
        if resource not in TARGET_MODELS:
            raise Http404
        business = get_business(cast(User, request.user), business_id)
        require_module(cast(User, request.user), business, resource)
        entity = TARGET_MODELS[resource]._default_manager.filter(business=business, pk=record_id).first()
        if entity is None:
            raise Http404
        return Response({"version": entity.version, "values": results(business, resource, entity)})

    @extend_schema(
        request=FieldValuesInput,
        responses=FieldValuesResult,
        parameters=[OpenApiParameter("If-Match", str, OpenApiParameter.HEADER, required=True)],
    )
    @transaction.atomic
    def patch(self, request: Request, business_id: UUID, resource: str, record_id: UUID) -> Response:
        if resource in EXTENDED_TARGETS:
            actor = cast(User, request.user)
            business = get_business(actor, business_id)
            serializer = FieldValuesInput(data=request.data)
            serializer.is_valid(raise_exception=True)
            return Response(
                update_extended(
                    business,
                    actor,
                    resource,
                    record_id,
                    expected_version(request),
                    serializer.validated_data["values"],
                )
            )
        if resource not in TARGET_MODELS:
            raise Http404
        actor = cast(User, request.user)
        business = lock_business(actor, get_business(actor, business_id), resource)
        entity = (
            TARGET_MODELS[resource]
            ._default_manager.select_for_update()
            .filter(business=business, pk=record_id)
            .first()
        )
        if entity is None:
            raise Http404
        require_version(entity.version, expected_version(request))
        serializer = FieldValuesInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data["values"]
        ids = [item["field_id"] for item in values]
        definitions = CustomFieldDefinition.objects.filter(
            business=business, resource=resource, is_active=True
        ).in_bulk(ids)
        if len(ids) != len(set(ids)) or len(definitions) != len(ids):
            raise ValidationError("Identificador de campo inválido o duplicado.")
        target = TARGETS[resource]
        before = model_snapshot(entity)
        before["custom_fields"] = results(business, resource, entity)
        changed = False
        for item in values:
            definition = definitions[item["field_id"]]
            value = normalize_value(definition, item["value"])
            current = CustomFieldValue.objects.filter(
                business=business, definition=definition, **{target: entity}
            ).first()
            if definition.locked_for_manual_editing:
                if value != (current.value if current else None):
                    raise ValidationError(f"El campo {definition.name} está bloqueado para edición manual.")
                continue
            if value is None:
                if current is not None:
                    current.delete()
                    changed = True
            elif current is None:
                record = CustomFieldValue(
                    business=business, definition=definition, value=value, **{target: entity}
                )
                validate_instance(record)
                record.save()
                changed = True
            elif current.value != value:
                current.value = value
                current.version += 1
                validate_instance(current)
                current.save(update_fields=["value", "version", "updated_at"])
                changed = True
        after_values = results(business, resource, entity)
        if changed:
            entity.version += 1
            entity.save(update_fields=["version", "updated_at"])
            after = model_snapshot(entity)
            after["custom_fields"] = after_values
            record_change(
                business=business,
                actor=actor,
                resource=resource,
                object_id=entity.pk,
                version=entity.version,
                action="custom_fields_updated",
                before=before,
                after=after,
                event_type="customer_updated"
                if resource == "customers"
                else f"{resource}_custom_fields_updated",
                event_data={
                    "id": str(entity.pk),
                    "action": "custom_fields_updated",
                    **(
                        {"code": entity.code, "name": entity.name, "is_active": entity.is_active}
                        if isinstance(entity, Customer)
                        else {}
                    ),
                },
            )
        return Response({"version": entity.version, "values": after_values})


class DocumentLineValues(FieldValuesResult):
    record_id = serializers.UUIDField()
    position = serializers.IntegerField()


class DocumentFieldValues(serializers.Serializer):
    line_resource = serializers.CharField()
    header = FieldValuesResult()
    lines = DocumentLineValues(many=True)


class CustomDocumentValuesView(APIView):
    access_module = staticmethod(FieldValuesView.access_module)


    @extend_schema(responses=DocumentFieldValues)
    def get(self, request: Request, business_id: UUID, resource: str, record_id: UUID) -> Response:
        from apps.custom_fields.extended_values import document_summary

        target = EXTENDED_TARGETS.get(resource)
        if target is None or target.parent_field:
            raise Http404
        actor = cast(User, request.user)
        business = get_business(actor, business_id)
        require_module(actor, business, target.module)
        entity = target.resolve(business, record_id)
        return Response(DocumentFieldValues(document_summary(business, resource, entity)).data)
