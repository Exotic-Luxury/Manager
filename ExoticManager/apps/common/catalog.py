from typing import Any
from uuid import UUID

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Model
from django.http import Http404
from rest_framework.exceptions import ValidationError

from apps.audit.services import model_snapshot, record_change
from apps.businesses.access import lock_business
from apps.businesses.models import Business
from apps.common.concurrency import require_version, translate_integrity_error
from apps.common.models import VersionedRecord
from apps.users.models import User


def validate_instance(instance: Model, *, exclude: set[str] | None = None) -> None:
    try:
        instance.full_clean(exclude=exclude)
    except DjangoValidationError as exc:
        raise ValidationError(exc.message_dict if hasattr(exc, "message_dict") else exc.messages) from exc


def audit_catalog(
    instance: VersionedRecord, actor: User, resource: str, action: str, before: dict[str, Any] | None = None
) -> None:
    record_change(
        business=instance.business,
        actor=actor,
        resource=resource,
        object_id=instance.pk,
        version=instance.version,
        action=action,
        before=before,
        after=None if action == "deleted" else model_snapshot(instance),
    )


@transaction.atomic
def create_record[Record: VersionedRecord](
    model: type[Record], *, actor: User, business: Business, resource: str, data: dict[str, Any]
) -> Record:
    business = lock_business(actor, business, resource)
    record = model(business=business, **data)
    validate_instance(record)
    try:
        record.save()
    except IntegrityError as exc:
        raise translate_integrity_error(exc) from exc
    audit_catalog(record, actor, resource, "created")
    return record


def get_locked_record[Record: VersionedRecord](
    model: type[Record], business: Business, record_id: UUID, version: int
) -> Record:
    try:
        record = model._default_manager.select_for_update().get(business=business, pk=record_id)
    except model.DoesNotExist as exc:
        raise Http404 from exc
    require_version(record.version, version)
    return record


@transaction.atomic
def update_record[Record: VersionedRecord](
    model: type[Record],
    *,
    actor: User,
    business: Business,
    resource: str,
    record_id: UUID,
    version: int,
    data: dict[str, Any],
) -> Record:
    business = lock_business(actor, business, resource)
    record = get_locked_record(model, business, record_id, version)
    before = model_snapshot(record)
    changed = {key: value for key, value in data.items() if getattr(record, key) != value}
    if not changed:
        return record
    for key, value in changed.items():
        setattr(record, key, value)
    record.version += 1
    validate_instance(record)
    try:
        record.save(update_fields=[*changed, "version", "updated_at"])
    except IntegrityError as exc:
        raise translate_integrity_error(exc) from exc
    audit_catalog(record, actor, resource, "updated", before)
    return record


@transaction.atomic
def delete_record[Record: VersionedRecord](
    model: type[Record], *, actor: User, business: Business, resource: str, record_id: UUID, version: int
) -> None:
    business = lock_business(actor, business, resource)
    record = get_locked_record(model, business, record_id, version)
    before = model_snapshot(record)
    record.version += 1
    audit_catalog(record, actor, resource, "deleted", before)
    try:
        record.delete()
    except IntegrityError as exc:
        raise translate_integrity_error(exc) from exc
