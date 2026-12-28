import json
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from apps.businesses.models import Business
from apps.custom_fields.api import normalize_value
from apps.custom_fields.extended_registry import EXTENDED_TARGETS
from apps.custom_fields.models import (
    CustomFieldDefinition,
    CustomFieldValue,
    ExtendedFieldRecord,
    ExtendedFieldValue,
)


class Command(BaseCommand):
    help = "Verifica tipos, alcance y correspondencia de campos personalizados históricos y actuales."

    def handle(self, *args: Any, **options: Any) -> None:
        data = []
        for business in Business.objects.all():
            records = ExtendedFieldRecord.objects.filter(business=business)
            for record in records:
                target = EXTENDED_TARGETS.get(record.resource)
                if not target:
                    raise CommandError(f"Recurso personalizado desconocido: {record.resource}.")
                target.resolve(business, record.record_id)
            for item in CustomFieldValue.objects.filter(business=business).select_related("definition"):
                normalize_value(item.definition, item.value)
            extended = ExtendedFieldValue.objects.filter(business=business).select_related(
                "record", "definition"
            )
            for extended_item in extended:
                if (
                    extended_item.record.resource != extended_item.definition.resource
                    or extended_item.record.business_id != business.pk
                    or extended_item.definition.business_id != business.pk
                ):
                    raise CommandError(f"Campo personalizado inconsistente: {extended_item.pk}.")
                normalize_value(extended_item.definition, extended_item.value)
            data.append(
                {
                    "business_id": str(business.pk),
                    "definitions": CustomFieldDefinition.objects.filter(business=business).count(),
                    "catalog_values": CustomFieldValue.objects.filter(business=business).count(),
                    "extended_values": extended.count(),
                }
            )
        self.stdout.write(json.dumps({"businesses": data}))
