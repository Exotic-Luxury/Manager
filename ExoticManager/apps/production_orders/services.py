from datetime import date
from decimal import Decimal, localcontext

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import model_snapshot
from apps.businesses.access import lock_business, require_module
from apps.common.money import checked_amount
from apps.common.stock_services import historical_balances
from apps.currencies.services import ensure_base_currency
from apps.inventory_items.models import StockCostLayer, StockMovement
from apps.inventory_items.valuation import (
    CarryingBalance,
    PreparedValuation,
    prepare_layers,
    prepare_reversals,
    require_valuation_accounts,
    save_layers,
)
from apps.ledger.models import AccountRole, SequenceKind
from apps.ledger.services import check_historical_date, next_reference, open_period
from apps.production_orders.models import LineKind, ProductionOrder
from apps.specialized.services import Entry, audit, post_specialized, reverse_specialized
from apps.users.models import User

RESOURCE = "production_orders"
ZERO = Decimal(0)


def check_stock(document: ProductionOrder, movements: list[StockMovement]) -> None:
    StockMovement.objects.bulk_create(movements)
    for item_id in {move.inventory_item_id for move in movements}:
        rows = StockMovement.objects.filter(business=document.business, location=document.location, inventory_item_id=item_id)
        if any(value < 0 for value in historical_balances(rows)):
            raise ValidationError("Existencias insuficientes en el almacén para producir o revertir el lote.")


def zero_transition(document: ProductionOrder, actor: User, status: str) -> None:
    before = model_snapshot(document)
    if status == "posted":
        document.posted_at = timezone.now()
        document.reference = document.reference or next_reference(document.business, SequenceKind.PRODUCTION_ORDER)
    document.status = status
    document.version += 1
    document.save()
    audit(document, actor, RESOURCE, status, before)


@transaction.atomic
def post(document: ProductionOrder, actor: User, kind: str):
    business = lock_business(actor, document.business, RESOURCE)
    require_module(actor, business, "inventory_items")
    require_module(actor, business, "inventory_locations")
    if document.status != "draft" or not document.location.is_active or document.document_date > timezone.localdate():
        raise ValidationError("Seleccione un borrador y un almacén activo.")
    open_period(business, document.document_date)
    check_historical_date(business, document.document_date)
    lines = list(document.lines.select_related("inventory_item", "account", "division").all())
    materials = [line for line in lines if line.kind == LineKind.MATERIAL]
    outputs = [line for line in lines if line.kind == LineKind.FINISHED]
    expenses = [line for line in lines if line.kind == LineKind.OVERHEAD]
    if len(outputs) != 1 or not (materials or expenses):
        raise ValidationError("Defina exactamente un producto terminado y al menos un material o costo adicional.")
    if any(line.inventory_item is None or not line.inventory_item.is_active for line in [*materials, *outputs]):
        raise ValidationError("Los artículos de producción deben estar activos.")
    precision = ensure_base_currency(business).currency.decimal_places
    expense_entries = []
    for line in expenses:
        if line.account is None or not line.account.is_active or line.account.role != AccountRole.GENERAL:
            raise ValidationError("Seleccione cuentas generales activas para los costos adicionales.")
        checked_amount(line.amount_base, precision)
        expense_entries.append(Entry(account_id=line.account.pk, credit=line.amount_base, division_id=line.division_id, source_line_id=line.pk))
    prepared = prepare_layers(business, materials, "production_line", document.document_date, production=True)
    with localcontext() as context:
        context.prec = 64
        total = checked_amount(sum((line.amount_base for line in expenses), ZERO) - sum((layer.value_base for layer in prepared.layers), ZERO), precision)
    output = outputs[0]
    item = output.inventory_item
    assert item is not None
    require_valuation_accounts(item, None, outgoing=False)
    prior = CarryingBalance.latest(business, item.pk)
    if prior.effective_date and prior.effective_date > document.document_date:
        raise ValidationError("La producción precede una valoración registrada del producto terminado.")
    updated = prior.add(output.quantity, total, document.document_date)
    output_layer = StockCostLayer(
        business=business, inventory_item=item, inventory_account=item.inventory_account, production_line=output,
        effective_date=document.document_date, ordinal=updated.ordinal, quantity=output.quantity, value_base=total,
        balance_quantity=updated.quantity, balance_value_base=updated.value,
    )
    entries = [Entry(account_id=layer.inventory_account_id, credit=-layer.value_base, source_line_id=layer.production_line_id) for layer in prepared.layers]
    entries.extend(expense_entries)
    entries.append(Entry(account_id=output_layer.inventory_account_id, debit=total, source_line_id=output.pk))
    if total:
        posting = post_specialized(document, actor, kind, entries)
    else:
        zero_transition(document, actor, "posted")
        posting = None
    prepared.layers.append(output_layer)
    movements = [StockMovement(business=business, inventory_item_id=line.inventory_item_id, location=document.location,
                               effective_date=document.document_date, production_line=line,
                               quantity=line.quantity if line.kind==LineKind.FINISHED else -line.quantity)
                 for line in [*materials,*outputs]]
    check_stock(document, movements)
    save_layers(business, prepared, posting)
    return posting


@transaction.atomic
def reverse(document: ProductionOrder, actor: User, kind: str, effective_date: date, reason: str):
    business = lock_business(actor, document.business, RESOURCE)
    require_module(actor, business, "inventory_items")
    require_module(actor, business, "inventory_locations")
    if document.status != "posted" or effective_date < document.document_date or effective_date > timezone.localdate():
        raise ValidationError("La reversión requiere un lote contabilizado y una fecha igual o posterior.")
    open_period(business, effective_date)
    check_historical_date(business, effective_date)
    originals = list(StockCostLayer.objects.filter(production_line__document=document, reversal_of__isnull=True).order_by("inventory_item_id", "-ordinal"))
    layers = prepare_reversals(business, originals, effective_date)
    if document.source_id:
        posting = reverse_specialized(document, actor, kind, effective_date, reason)
    else:
        zero_transition(document, actor, "reversed")
        posting = None
    movements = [StockMovement(business=business, inventory_item_id=move.inventory_item_id, location_id=move.location_id,
                               production_line_id=move.production_line_id,effective_date=effective_date, quantity=-move.quantity, reversal_of=move)
                 for move in StockMovement.objects.filter(production_line__document=document,reversal_of__isnull=True)]
    check_stock(document, movements)
    save_layers(business, PreparedValuation(layers, []), posting)
    return posting
