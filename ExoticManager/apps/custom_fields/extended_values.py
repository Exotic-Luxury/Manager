"""Independent, versioned descriptive metadata for finalized transactions and line items."""

from typing import Any
from uuid import UUID

from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.audit.services import record_change
from apps.businesses.access import lock_business
from apps.businesses.models import Business
from apps.common.concurrency import require_version
from apps.custom_fields.extended_registry import EXTENDED_TARGETS, MODEL_RESOURCES
from apps.custom_fields.models import CustomFieldDefinition, ExtendedFieldRecord, ExtendedFieldValue
from apps.users.models import User


def field_output(field: CustomFieldDefinition, value: Any) -> dict[str, Any]:
    return {
        "field_id": str(field.pk),
        "code": field.code,
        "name": field.name,
        "field_type": field.field_type,
        "options": field.options,
        "value": value,
        "description": field.description,
        "display_on_view": field.display_on_view,
        "show_at_top": field.show_at_top,
        "locked": field.locked_for_manual_editing or not field.is_active,
    }


def output(business: Business, resource: str, key: UUID) -> dict[str, Any]:
    record = ExtendedFieldRecord.objects.filter(business=business, resource=resource, record_id=key).first()
    values = {row.definition_id: row.value for row in record.values.all()} if record else {}
    definitions = CustomFieldDefinition.objects.filter(business=business, resource=resource, is_active=True)
    return {
        "version": record.version if record else 1,
        "values": [field_output(field, values.get(field.pk)) for field in definitions],
    }


@transaction.atomic
def update_extended(
    business: Business, actor: User, resource: str, key: UUID, version: int, items: list[dict[str, Any]]
) -> dict[str, Any]:
    from apps.custom_fields.api import normalize_value

    target = EXTENDED_TARGETS[resource]
    business = lock_business(actor, business, target.module)
    entity = target.resolve(business, key, lock=True)
    before = output(business, resource, key)
    require_version(before["version"], version)
    ids = [item["field_id"] for item in items]
    definitions = CustomFieldDefinition.objects.filter(
        business=business, resource=resource, is_active=True
    ).in_bulk(ids)
    if len(ids) != len(set(ids)) or len(definitions) != len(ids):
        raise ValidationError("Identificador de campo inválido o duplicado.")
    record = (
        ExtendedFieldRecord.objects.select_for_update()
        .filter(business=business, resource=resource, record_id=key)
        .first()
    )
    changed = False
    for item in items:
        field = definitions[item["field_id"]]
        value = normalize_value(field, item["value"])
        current = (
            ExtendedFieldValue.objects.filter(record=record, definition=field).first() if record else None
        )
        if field.locked_for_manual_editing:
            if value != (current.value if current else None):
                raise ValidationError(f"El campo {field.name} está bloqueado para edición manual.")
            continue
        if current and value is None:
            current.delete()
            changed = True
        elif value is not None and (current is None or current.value != value):
            if record is None:
                record = ExtendedFieldRecord.objects.create(
                    business=business, resource=resource, record_id=key
                )
            ExtendedFieldValue.objects.update_or_create(
                business=business, record=record, definition=field, defaults={"value": value}
            )
            changed = True
    if changed and record:
        record.version += 1
        record.save(update_fields=["version", "updated_at"])
        after = output(business, resource, key)
        record_change(
            business=business,
            actor=actor,
            resource=target.module,
            object_id=record.pk,
            version=record.version,
            action="custom_fields_updated",
            before={"record_id": str(key), **before},
            after={"record_id": str(key), **after},
            event_data={
                "id": str(key),
                "action": "custom_fields_updated",
                "document_id": str(getattr(entity, target.parent_field + "_id", key))
                if target.parent_field
                else str(key),
            },
        )
        return after
    return before


def copy_values(
    business: Business, source_resource: str, source_id: UUID, destination_resource: str, destination_id: UUID
) -> None:
    """Copy matching field codes during conversion, while preserving excluded fields."""
    from apps.custom_fields.api import normalize_value

    source = ExtendedFieldRecord.objects.filter(
        business=business, resource=source_resource, record_id=source_id
    ).first()
    if source is None:
        return
    definitions = {
        d.code: d
        for d in CustomFieldDefinition.objects.filter(
            business=business, resource=destination_resource, is_active=True, exclude_from_copying=False
        )
    }
    pending = []
    for item in source.values.select_related("definition"):
        target = definitions.get(item.definition.code)
        if (
            target is None
            or target.field_type != item.definition.field_type
            or item.definition.exclude_from_copying
        ):
            continue
        try:
            value = normalize_value(target, item.value)
        except ValidationError:
            continue
        pending.append((target, value))
    if pending:
        record = ExtendedFieldRecord.objects.create(
            business=business, resource=destination_resource, record_id=destination_id
        )
        ExtendedFieldValue.objects.bulk_create(
            [
                ExtendedFieldValue(business=business, record=record, definition=field, value=value)
                for field, value in pending
            ]
        )


def snapshot_line_fields(document: Any, lines: list[dict[str, Any]]) -> dict[UUID, list[tuple[UUID, Any]]]:
    old = list(document.lines.filter(landed_cost_for__isnull=True) if document._meta.label_lower == "purchase_invoices.purchaseinvoice" else document.lines.all())
    model = MODEL_RESOURCES.get(document.lines.model._meta.label_lower)
    if not model:
        return {}
    records = ExtendedFieldRecord.objects.filter(
        business=document.business, resource=model, record_id__in=[line.pk for line in old]
    ).prefetch_related("values")
    existing = {
        record.record_id: [(value.definition_id, value.value) for value in record.values.all()]
        for record in records
    }
    keys = {line.pk for line in old}
    seen = set()
    for payload in lines:
        line_id = payload.get("line_id")
        if line_id is not None:
            if line_id not in keys or line_id in seen:
                raise ValidationError("La línea de origen es inválida o está duplicada.")
            seen.add(line_id)
    if existing and not seen and len(lines) == len(old):
        for payload, line in zip(lines, old, strict=True):
            payload["line_id"] = line.pk
    elif existing and not seen:
        raise ValidationError(
            "Incluya los identificadores de las líneas existentes para conservar sus campos personalizados."
        )
    return existing


def restore_line_fields(
    line: Any, source_id: UUID | None, snapshots: dict[UUID, list[tuple[UUID, Any]]]
) -> None:
    if not source_id or source_id not in snapshots:
        return
    resource = MODEL_RESOURCES[line._meta.label_lower]
    record = ExtendedFieldRecord.objects.create(business=line.business, resource=resource, record_id=line.pk)
    ExtendedFieldValue.objects.bulk_create(
        [
            ExtendedFieldValue(business=line.business, record=record, definition_id=definition, value=value)
            for definition, value in snapshots[source_id]
        ]
    )


def copy_converted_document(document: Any) -> None:
    from apps.legacy_import.context import migration_business

    if migration_business.get() == document.business_id:
        return
    source = (
        getattr(document, "sales_order", None)
        or getattr(document, "purchase_order", None)
        or getattr(document, "quote", None)
        or getattr(document, "invoice", None)
        or getattr(document, "order", None)
    )
    if source is None:
        return
    source_resource = MODEL_RESOURCES.get(source._meta.label_lower)
    target_resource = MODEL_RESOURCES.get(document._meta.label_lower)
    if source_resource and target_resource:
        copy_values(document.business, source_resource, source.pk, target_resource, document.pk)
    if not hasattr(source, "lines") or not hasattr(document, "lines"):
        return
    source_lines = {line.position: line for line in source.lines.all()}
    for line in document.lines.all():
        original = (
            getattr(line, "sales_order_line", None)
            or getattr(line, "purchase_order_line", None)
            or getattr(line, "return_invoice_line", None)
            or getattr(line, "order_line", None)
        )
        if original is None:
            candidate = source_lines.get(line.position)
            if candidate and all(
                getattr(candidate, field, None) == getattr(line, field, None)
                for field in ("inventory_item_id", "non_inventory_item_id", "account_id", "description")
            ):
                original = candidate
        if original:
            source_line_resource = MODEL_RESOURCES.get(original._meta.label_lower)
            destination_line_resource = MODEL_RESOURCES.get(line._meta.label_lower)
            if source_line_resource and destination_line_resource:
                copy_values(
                    document.business, source_line_resource, original.pk, destination_line_resource, line.pk
                )


def document_summary(business: Business, resource: str, entity: Any) -> dict[str, Any]:
    header = output(business, resource, entity.pk)
    lines = []
    line_resource = ""
    if hasattr(entity, "lines"):
        line_resource = MODEL_RESOURCES.get(entity.lines.model._meta.label_lower, "")
        if line_resource:
            definitions = list(
                CustomFieldDefinition.objects.filter(
                    business=business, resource=line_resource, is_active=True
                )
            )
            if definitions:
                source_lines = list(entity.lines.all())
                records = {
                    record.record_id: record
                    for record in ExtendedFieldRecord.objects.filter(
                        business=business,
                        resource=line_resource,
                        record_id__in=[line.pk for line in source_lines],
                    ).prefetch_related("values")
                }
                for line in source_lines:
                    record = records.get(line.pk)
                    values = (
                        {item.definition_id: item.value for item in record.values.all()} if record else {}
                    )
                    lines.append(
                        {
                            "record_id": str(line.pk),
                            "position": line.position,
                            "version": record.version if record else 1,
                            "values": [field_output(field, values.get(field.pk)) for field in definitions],
                        }
                    )
    return {"header": header, "lines": lines, "line_resource": line_resource or ""}
