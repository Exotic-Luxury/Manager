from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db import models

from apps.audit.models import AuditEntry
from apps.businesses.models import Business
from apps.common.json_contract import validate_keys
from apps.integrations.events import record_event
from apps.legacy_import.context import migration_business
from apps.users.models import User


def json_value(value: Any) -> Any:
    if isinstance(value, models.Model):
        return str(value.pk)
    if isinstance(value, (UUID, Decimal)):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: json_value(child) for key, child in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_value(child) for child in value]
    return value


def model_snapshot(instance: models.Model) -> dict[str, Any]:
    data = {
        field.attname: json_value(getattr(instance, field.attname))
        for field in instance._meta.concrete_fields
    }
    validate_keys(data)
    return data


def record_change(
    *,
    business: Business,
    actor: User,
    resource: str,
    object_id: UUID,
    version: int,
    action: str,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    event_type: str | None = None,
    event_data: dict[str, Any] | None = None,
) -> None:
    validate_keys(before)
    validate_keys(after)
    AuditEntry.objects.create(
        business=business,
        actor=actor,
        service_credential=actor.service_credential,
        resource=resource,
        object_id=object_id,
        action=action,
        before=before,
        after=after,
    )
    if migration_business.get() == business.pk:
        return
    record_event(
        business=business,
        resource=resource,
        event_type=event_type or f"{resource}_{action}",
        aggregate_id=object_id,
        aggregate_version=version,
        data=event_data if event_data is not None else {"id": str(object_id), "action": action},
    )
