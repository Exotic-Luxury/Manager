from typing import Any
from uuid import UUID

from django.db import transaction
from django.http import Http404

from apps.audit.models import AuditEntry
from apps.audit.services import json_value
from apps.businesses.access import lock_business
from apps.businesses.models import Business
from apps.common.catalog import validate_instance
from apps.common.concurrency import VersionConflict
from apps.customers.models import Customer
from apps.integrations.events import record_event
from apps.users.models import User


def snapshot(customer: Customer) -> dict[str, Any]:
    return {
        "id": str(customer.id),
        "code": customer.code,
        "name": customer.name,
        "email": customer.email,
        "phone": customer.phone,
        "billing_address": customer.billing_address,
        "is_active": customer.is_active,
        "version": customer.version,
        "currency_id": json_value(customer.currency_id),
        "control_account_id": json_value(customer.control_account_id),
        "division_id": json_value(customer.division_id),
        "tax_identifier": customer.tax_identifier,
        "payment_terms_days": customer.payment_terms_days,
    }


def record_change(
    *,
    customer: Customer,
    actor: User,
    action: str,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
) -> None:
    AuditEntry.objects.create(
        actor=actor,
        service_credential=actor.service_credential,
        business=customer.business,
        resource="customers",
        object_id=customer.id,
        action=action,
        before=before,
        after=after,
    )
    record_event(
        business=customer.business,
        resource="customers",
        event_type=f"customer_{action}",
        aggregate_id=customer.id,
        aggregate_version=customer.version,
        data={
            "id": str(customer.id),
            "code": customer.code,
            "name": customer.name,
            "is_active": customer.is_active,
        },
    )


@transaction.atomic
def create_customer(*, business: Business, actor: User, data: dict[str, Any]) -> Customer:
    business = lock_business(actor, business, "customers")
    return create_locked_customer(business=business, actor=actor, data=data)


def create_locked_customer(*, business: Business, actor: User, data: dict[str, Any]) -> Customer:
    """Create the customer and its event within the caller's locked business transaction."""
    customer = Customer(business=business, **data)
    validate_instance(customer, exclude={"business"})
    customer.save()
    record_change(customer=customer, actor=actor, action="created", before=None, after=snapshot(customer))
    return customer


def locked_customer(business: Business, customer_id: UUID, version: int) -> Customer:
    try:
        customer = Customer.objects.select_for_update().get(business=business, pk=customer_id)
    except Customer.DoesNotExist as exc:
        raise Http404 from exc
    if customer.version != version:
        raise VersionConflict
    return customer


@transaction.atomic
def update_customer(
    *, business: Business, actor: User, customer_id: UUID, version: int, data: dict[str, Any]
) -> Customer:
    business = lock_business(actor, business, "customers")
    customer = locked_customer(business, customer_id, version)
    before = snapshot(customer)
    changed = {key: value for key, value in data.items() if getattr(customer, key) != value}
    if not changed:
        return customer
    for key, value in changed.items():
        setattr(customer, key, value)
    customer.version += 1
    validate_instance(customer, exclude={"business"})
    customer.save(update_fields=[*changed, "version", "updated_at"])
    action = "archived" if before["is_active"] and not customer.is_active else "updated"
    record_change(customer=customer, actor=actor, action=action, before=before, after=snapshot(customer))
    return customer


@transaction.atomic
def delete_customer(*, business: Business, actor: User, customer_id: UUID, version: int) -> None:
    business = lock_business(actor, business, "customers")
    customer = locked_customer(business, customer_id, version)
    before = snapshot(customer)
    customer.version += 1
    record_change(customer=customer, actor=actor, action="deleted", before=before, after=None)
    customer.delete()
