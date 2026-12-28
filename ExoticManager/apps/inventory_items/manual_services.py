from datetime import date
from decimal import Decimal, localcontext
from uuid import UUID, uuid5

from django.db import transaction
from django.http import Http404
from rest_framework.exceptions import ValidationError

from apps.audit.services import model_snapshot, record_change
from apps.businesses.access import lock_business
from apps.businesses.models import Business
from apps.common.catalog import validate_instance
from apps.common.money import checked_amount
from apps.currencies.services import ensure_base_currency
from apps.inventory_items.models import (
    InventoryItem,
    InventoryUnitCost,
    InventoryValueAdjustment,
    StockCostLayer,
    ValuationMethod,
)
from apps.inventory_items.valuation import (
    CarryingBalance,
    PreparedValuation,
    prepare_reversals,
    require_valuation_accounts,
    save_layers,
)
from apps.ledger.models import Account, AccountingSource, SourceKind
from apps.ledger.services import LineInput, check_historical_date, post_document, reverse_posting
from apps.users.models import User

ZERO = Decimal(0)


def manual_item(business: Business, item_id: UUID) -> InventoryItem:
    try:
        item = InventoryItem.objects.select_related("inventory_account", "cost_account__group").get(business=business, pk=item_id)
    except InventoryItem.DoesNotExist as exc:
        raise Http404 from exc
    if item.valuation_method != ValuationMethod.MANUAL or not item.is_active:
        raise ValidationError("Seleccione un producto activo con valoración manual.")
    return item


@transaction.atomic
def create_unit_cost(*, actor: User, business: Business, item_id: UUID, effective_date: date,
                     unit_cost_base: Decimal) -> InventoryUnitCost:
    business = lock_business(actor, business, "inventory_items")
    item = manual_item(business, item_id)
    check_historical_date(business, effective_date)
    if StockCostLayer.objects.filter(inventory_item=item, effective_date__gte=effective_date,
                                    quantity__lt=0, reversal_of__isnull=True).exists():
        raise ValidationError("La fecha modificaría costos de salidas que ya están contabilizadas.")
    cost = InventoryUnitCost(business=business, inventory_item=item, effective_date=effective_date,
                             unit_cost_base=unit_cost_base, created_by=actor)
    validate_instance(cost)
    cost.save()
    record_change(business=business, actor=actor, resource="inventory_items", object_id=cost.pk, version=1,
                  action="unit_cost_created", before=None, after=model_snapshot(cost))
    return cost


@transaction.atomic
def adjust_inventory_value(*, actor: User, business: Business, item_id: UUID, effective_date: date,
                           target_value_base: Decimal, expense_account: Account, reason: str) -> InventoryValueAdjustment:
    business = lock_business(actor, business, "inventory_items")
    item = manual_item(business, item_id)
    require_valuation_accounts(item, expense_account, outgoing=True)
    if expense_account.business_id != business.pk:
        raise ValidationError("La cuenta de ajuste pertenece a otra empresa.")
    check_historical_date(business, effective_date)
    previous = CarryingBalance.latest(business, item.pk)
    if previous.quantity <= ZERO or (previous.effective_date and effective_date < previous.effective_date):
        raise ValidationError("El ajuste requiere unidades propias y una fecha de valoración válida.")
    base = ensure_base_currency(business)
    checked_amount(target_value_base, base.currency.decimal_places)
    with localcontext() as context:
        context.prec = 64
        delta = target_value_base - previous.value
    if not delta:
        raise ValidationError("El valor objetivo coincide con el saldo actual.")
    record = InventoryValueAdjustment(business=business, inventory_item=item, effective_date=effective_date,
                                     previous_value_base=previous.value, target_value_base=target_value_base,
                                     expense_account=expense_account, reason=reason, created_by=actor)
    validate_instance(record)
    record.save()
    updated = previous.add(ZERO, delta, effective_date)
    layer = StockCostLayer(business=business, inventory_item=item, inventory_account=item.inventory_account,
                           expense_account=expense_account, adjustment=record, quantity=ZERO, value_base=delta,
                           ordinal=updated.ordinal, effective_date=effective_date, balance_quantity=updated.quantity,
                           balance_value_base=updated.value)
    posting = post_document(business=business, actor=actor, resource="inventory_items",
        source_kind=SourceKind.INVENTORY_ADJUSTMENT, document_id=record.pk, effective_date=effective_date,
        description=reason, lines=[
            LineInput(layer.pk, layer.inventory_account_id, base.pk, max(delta, ZERO), max(-delta, ZERO), None, reason, 1),
            LineInput(uuid5(layer.pk, "valuation-adjustment"), expense_account.pk, base.pk, max(-delta, ZERO), max(delta, ZERO), None, reason, 2),
        ])
    save_layers(business, PreparedValuation([layer], []), posting)
    record_change(business=business, actor=actor, resource="inventory_items", object_id=record.pk, version=1,
                  action="value_adjustment_posted", before=None, after=model_snapshot(record))
    return record


@transaction.atomic
def reverse_adjustment(*, actor: User, business: Business, item_id: UUID, adjustment_id: UUID,
                       effective_date: date, reason: str) -> InventoryValueAdjustment:
    business = lock_business(actor, business, "inventory_items")
    try:
        record = InventoryValueAdjustment.objects.get(business=business, inventory_item_id=item_id, pk=adjustment_id)
    except InventoryValueAdjustment.DoesNotExist as exc:
        raise Http404 from exc
    original = StockCostLayer.objects.get(adjustment=record, reversal_of__isnull=True)
    if StockCostLayer.objects.filter(reversal_of=original).exists():
        raise ValidationError("El ajuste ya está revertido.")
    layers = prepare_reversals(business, [original], effective_date)
    source = AccountingSource.objects.get(business=business, kind=SourceKind.INVENTORY_ADJUSTMENT, document_id=record.pk)
    posting = reverse_posting(business=business, actor=actor, resource="inventory_items", source=source,
                              effective_date=effective_date, description=reason)
    save_layers(business, PreparedValuation(layers, []), posting)
    record_change(business=business, actor=actor, resource="inventory_items", object_id=record.pk, version=2,
                  action="value_adjustment_reversed", before=model_snapshot(record),
                  after={**model_snapshot(record), "reversal_date": effective_date.isoformat(), "reversal_reason": reason})
    return record
