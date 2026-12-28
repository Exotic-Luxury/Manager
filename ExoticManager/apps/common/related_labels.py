from collections import defaultdict
from typing import Any

from django.apps import apps


def populate_related_labels(
    records: list[Any], targets: dict[str, str], id_field: str, label_fields: tuple[str, ...]
) -> None:
    """Resolve polymorphic target labels once per tenant and target model on a page."""
    grouped = defaultdict(list)
    for record in records:
        grouped[(record.business_id, record.resource)].append(record)
    for (business_id, resource), group in grouped.items():
        model = apps.get_model(targets[resource])
        field_names = {field.name for field in model._meta.concrete_fields}
        fields = [field for field in label_fields if field in field_names]
        ids = {getattr(record, id_field) for record in group}
        rows = model._default_manager.filter(business_id=business_id, pk__in=ids).order_by()
        labels = {
            pk: next((str(value) for value in values if value), str(pk))
            for pk, *values in rows.values_list("pk", *fields)
        }
        for record in group:
            key = getattr(record, id_field)
            record._related_label = labels.get(key, str(key))
