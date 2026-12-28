import logging
from datetime import UTC
from typing import Any
from uuid import UUID

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction
from django.db.models import Exists
from django.utils import timezone

from apps.businesses.models import Business
from apps.common.json_contract import validate_keys
from apps.integrations.event_types import PUBLIC_EVENT_RESOURCES
from apps.integrations.models import DomainEvent, WebhookDelivery, WebhookSettings, WebhookSubscription

logger = logging.getLogger(__name__)

STOCK_RESOURCES = {
    "goods_receipts",
    "delivery_notes",
    "inventory_transfers",
    "inventory_write_offs",
}

BANK_LEDGER_RESOURCES = {"capital_accounts","special_accounts","investments","fixed_assets","intangible_assets","employees","expense_claims","inter_account_transfers", "payments", "receipts", "journal_entries", "opening_balances", "credit_notes", "debit_notes"}

PROJECT_REPORT_RESOURCES = {
    "late_payment_fees","billable_time","withholding_tax_receipts",
    "investments","capital_accounts","special_accounts",
    "fixed_assets", "intangible_assets", "depreciation_entries", "amortization_entries",
    "investments", "payslips", "expense_claims", "late_payment_fees", "billable_time", "withholding_tax_receipts", "capital_accounts", "special_accounts", "production_orders","sales_invoices", "purchase_invoices", "journal_entries", "payments", "receipts", "credit_notes", "debit_notes", "inventory_write_offs"}

REPORT_RESOURCES = {
    "late_payment_fees","billable_time","withholding_tax_receipts",
    "investments","capital_accounts","special_accounts",
    "fixed_assets", "intangible_assets", "depreciation_entries", "amortization_entries", "employees", "payslips", "expense_claims",
    "ledger",
    "journal_entries",
    "inventory_write_offs",
    "inventory_items",
    "opening_balances",
    "sales_invoices",
    "purchase_invoices",
    "credit_notes",
    "debit_notes",
    "payments",
    "receipts",
    "bank_and_cash_accounts",
    "inter_account_transfers",
    "customers",
    "suppliers",
    "divisions",
    "currencies",
}


def event_payload(event: DomainEvent) -> dict[str, Any]:
    return {
        "event_id": str(event.pk),
        "event_type": event.event_type,
        "schema_version": 1,
        "occurred_at": event.created_at.astimezone(UTC).isoformat().replace("+00:00", "Z"),
        "business_id": str(event.business_id),
        "aggregate_id": str(event.aggregate_id),
        "aggregate_version": event.aggregate_version,
        "data": event.data,
    }


def notify_event(event_id: UUID) -> None:
    event = DomainEvent.objects.filter(pk=event_id, notified_at__isnull=True).first()
    if event is None:
        return
    layer = get_channel_layer()
    if layer is None:
        return
    async def publish() -> None:
        async def send(resource: str, event_type: str, **details: Any) -> None:
            await layer.group_send(
                f"business.{event.business_id}.{resource}",
                {
                    "type": "resource.changed",
                    "message": {
                        "event_id": str(event.pk),
                        "event_type": event_type,
                        "resource": resource,
                        **details,
                    },
                },
            )

        details = (
            {"aggregate_id": str(event.aggregate_id), "aggregate_version": event.aggregate_version}
            if event.resource != "reports" else {}
        )
        await send(event.resource, event.event_type, **details)
        if event.resource in REPORT_RESOURCES:
            await send("reports", "financial_report_changed")
        if event.resource in PROJECT_REPORT_RESOURCES and event.event_type.endswith(("_posted", "_reversed")):
            await send("projects", "project_performance_changed")
        if event.resource in BANK_LEDGER_RESOURCES and event.event_type.endswith(("_posted", "_reversed", "_balance_changed")):
            for resource in ("bank_and_cash_accounts", "bank_reconciliations"):
                await send(resource, "bank_movements_changed")
        stock_change = event.resource in STOCK_RESOURCES and event.event_type in (
            f"{event.resource}_posted", f"{event.resource}_reversed"
        )
        note_change = event.event_type in (
            "credit_note_posted", "credit_note_reversed", "debit_note_posted", "debit_note_reversed"
        )
        invoice_change = event.event_type in (
            "purchase_invoice_posted", "purchase_invoice_reversed", "sales_invoice_posted", "sales_invoice_reversed"
        )
        if stock_change or note_change:
            await send("inventory_locations", "stock_changed")
        if stock_change or note_change or invoice_change:
            await send("inventory_items", "inventory_valuation_changed")

    try:
        async_to_sync(publish)()
    except Exception as exc:
        logger.warning(
            "No se pudo publicar el evento",
            extra={"event_id": str(event_id), "error_code": type(exc).__name__},
        )
        return
    DomainEvent.objects.filter(pk=event.pk, notified_at__isnull=True).update(notified_at=timezone.now())


def record_event(
    *,
    business: Business,
    resource: str,
    event_type: str,
    aggregate_id: UUID,
    aggregate_version: int,
    data: dict[str, Any],
) -> DomainEvent:
    validate_keys(data)
    event = DomainEvent.objects.create(
        business=business,
        resource=resource,
        event_type=event_type,
        aggregate_id=aggregate_id,
        aggregate_version=aggregate_version,
        data=data,
    )
    now = timezone.now()
    if (
        PUBLIC_EVENT_RESOURCES.get(event_type) == resource
        and business.is_active and business.migration_status == "active"
    ):
        enabled = business.modules.filter(enabled=True)
        subscriptions = (
            WebhookSubscription.objects.filter(
                business=business, is_active=True, event_types__contains=[event_type],
            )
            .filter(
                Exists(enabled.filter(code="integrations")),
                Exists(enabled.filter(code=resource)),
                ~Exists(WebhookSettings.objects.filter(business=business, delivery_paused=True)),
            )
            .order_by()
            .values_list("pk", flat=True)
        )
        WebhookDelivery.objects.bulk_create([
            WebhookDelivery(event=event, subscription_id=key, available_at=now)
            for key in subscriptions
        ])
    transaction.on_commit(lambda: notify_event(event.pk), robust=True)
    return event
