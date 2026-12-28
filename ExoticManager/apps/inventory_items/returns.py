from collections import deque
from datetime import date
from decimal import Decimal, localcontext
from typing import Any
from uuid import UUID, uuid5

from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.businesses.access import require_module
from apps.common.stock_services import historical_balances
from apps.currencies.services import ensure_base_currency
from apps.inventory_items.models import StockCostAllocation, StockCostLayer, StockMovement, ValuationMethod
from apps.inventory_items.valuation import (
    CarryingBalance,
    FifoLot,
    PreparedValuation,
    consume_fifo,
    fifo_lots,
    prepare_reversals,
    require_valuation_accounts,
    save_layers,
)
from apps.ledger.models import AccountingSource, SourceKind
from apps.ledger.services import LineInput, post_document, reverse_posting
from apps.users.models import User

ZERO = Decimal(0)


def prepare_returns(document: Any, *, sale: bool, lines: list[Any]) -> PreparedValuation:
    business = document.business
    precision = ensure_base_currency(business).currency.decimal_places
    main_posting = document.source.postings.get(reversal_of__isnull=True, is_finalized=True)
    credits = {line.source_line_id: line.credit_base for line in main_posting.lines.all()}
    balances: dict[UUID, CarryingBalance] = {}
    remaining: dict[UUID, CarryingBalance] = {}
    fifo_states: dict[UUID, deque[FifoLot]] = {}
    layers: list[StockCostLayer] = []
    allocations: list[StockCostAllocation] = []
    source_field = "sales_line" if sale else "purchase_line"
    note_field = "credit_note_line" if sale else "debit_note_line"
    for line in lines:
        item = line.inventory_item
        original = StockCostLayer.objects.filter(business=business, reversal_of__isnull=True, reversal__isnull=True,
                        **{source_field + "_id": line.return_invoice_line_id}).first()
        if original is None or original.inventory_item_id != item.pk:
            raise ValidationError("La línea de factura no tiene un movimiento de valoración propio conciliado.")
        expense = original.expense_account if sale else None
        require_valuation_accounts(item, expense, outgoing=sale)
        if item.pk not in balances:
            balances[item.pk] = CarryingBalance.latest(business, item.pk)
        previous = balances[item.pk]
        if previous.effective_date and document.document_date < previous.effective_date:
            raise ValidationError("La devolución precede a una valoración registrada del producto.")
        if original.pk not in remaining:
            returned = original.inventory_returns.filter(reversal_of__isnull=True, reversal__isnull=True).aggregate(
                quantity=Sum("quantity", default=ZERO), value=Sum("value_base", default=ZERO))
            remaining[original.pk] = CarryingBalance(quantity=abs(original.quantity)-abs(returned["quantity"]),
                                                     value=abs(original.value_base)-abs(returned["value"]))
        unreturned = remaining[original.pk]
        if line.quantity > unreturned.quantity:
            raise ValidationError("La devolución supera las unidades disponibles de la línea de factura original.")
        consumed: list[tuple[StockCostLayer, Decimal, Decimal]] = []
        with localcontext() as context:
            context.prec = 64
            if sale:
                quantity, value = line.quantity, unreturned.cost(line.quantity, precision)
                remaining[original.pk] = CarryingBalance(quantity=unreturned.quantity-quantity, value=unreturned.value-value)
            else:
                if line.account_id != item.inventory_account_id:
                    raise ValidationError("La devolución al proveedor requiere la cuenta de inventario del producto.")
                quantity, value = -line.quantity, -credits.get(line.pk, ZERO)
                if item.valuation_method == ValuationMethod.FIFO:
                    if item.pk not in fifo_states:
                        fifo_states[item.pk] = fifo_lots(item)
                    lot = next((lot for lot in fifo_states[item.pk] if lot.layer.pk == original.pk and lot.quantity > ZERO), None)
                    if lot is None or lot.quantity < line.quantity:
                        raise ValidationError("El lote de la factura de compra ya no tiene suficientes unidades disponibles.")
                    consumed = consume_fifo(deque([lot]), line.quantity, precision)
                    if -value != sum((cost for _, _, cost in consumed), ZERO):
                        raise ValidationError("El importe de inventario de la nota debe coincidir con el costo del lote devuelto.")
                remaining[original.pk] = CarryingBalance(quantity=unreturned.quantity+quantity, value=unreturned.value)
        updated = previous.add(quantity, value, document.document_date)
        balances[item.pk] = updated
        layer = StockCostLayer(business=business, inventory_item=item, inventory_account=item.inventory_account,
            expense_account=expense, return_of=original, quantity=quantity, value_base=value,
            effective_date=document.document_date, ordinal=updated.ordinal, balance_quantity=updated.quantity,
            balance_value_base=updated.value, **{note_field: line})
        layers.append(layer)
        allocations.extend(StockCostAllocation(business=business, lot_layer=lot, outgoing_layer=layer, quantity=qty, value_base=cost)
                           for lot, qty, cost in consumed)
    return PreparedValuation(layers, allocations)


def sale_return_entries(document: Any, layers: list[StockCostLayer]) -> list[LineInput]:
    base = ensure_base_currency(document.business)
    entries: list[LineInput] = []
    for layer in layers:
        if layer.value_base == ZERO:
            continue
        if layer.expense_account_id is None:
            raise ValidationError("La devolución requiere la cuenta de costo de la venta original.")
        description = f"Costo devuelto {layer.inventory_item.item_code or layer.inventory_item.name}"[:255]
        entries.extend([
            LineInput(layer.pk, layer.inventory_account_id, base.pk, layer.value_base, ZERO, document.division_id, description, len(entries)+1),
            LineInput(uuid5(layer.pk, "return-expense"), layer.expense_account_id, base.pk, ZERO, layer.value_base,
                      document.division_id, description, len(entries)+2, layer.credit_note_line.project_id if layer.credit_note_line else None),
        ])
    return entries


def apply_physical_returns(document: Any, *, actor: User, sale: bool, lines: list[Any], reversal_date: date | None = None) -> None:
    if not document.physical_location_id:
        return
    require_module(actor, document.business, "inventory_locations")
    if (reversal_date or document.document_date) > timezone.localdate():
        raise ValidationError("La devolución física requiere una fecha no posterior a hoy.")
    field = "credit_note_line" if sale else "debit_note_line"
    if reversal_date:
        originals = StockMovement.objects.filter(business=document.business, reversal_of__isnull=True,
                                                **{field + "__document_id": document.pk})
        movements = [StockMovement(business=document.business, inventory_item_id=row.inventory_item_id, location_id=row.location_id,
                    effective_date=reversal_date, quantity=-row.quantity, reversal_of=row, **{field + "_id": getattr(row, field + "_id")})
                    for row in originals]
    else:
        if not document.physical_location.is_active:
            raise ValidationError("El almacén de devolución está inactivo.")
        movements = [StockMovement(business=document.business, inventory_item=line.inventory_item, location=document.physical_location,
                    effective_date=document.document_date, quantity=line.quantity if sale else -line.quantity, **{field: line}) for line in lines]
    StockMovement.objects.bulk_create(movements)
    for item_id in {movement.inventory_item_id for movement in movements}:
        rows = StockMovement.objects.filter(business=document.business, inventory_item_id=item_id, location_id=document.physical_location_id)
        if any(balance < ZERO for balance in historical_balances(rows)):
            raise ValidationError("Existencias físicas insuficientes para la devolución o su reversión.")


def apply_note_returns(document: Any, *, actor: User, sale: bool, lines: list[Any]) -> None:
    stock_lines = [line for line in lines if line.inventory_item_id]
    if not stock_lines:
        if document.physical_location_id:
            raise ValidationError("Seleccione mercancía para registrar la devolución física.")
        return
    require_module(actor, document.business, "inventory_items")
    prepared = prepare_returns(document, sale=sale, lines=stock_lines)
    if sale:
        entries = sale_return_entries(document, prepared.layers)
        posting = post_document(business=document.business, actor=actor, resource="credit_notes", source_kind=SourceKind.INVENTORY_CREDIT_RETURN,
            document_id=document.pk, effective_date=document.document_date, description=f"Costo de devolución {document.reference}"[:255], lines=entries) if entries else None
    else:
        posting = document.source.postings.get(reversal_of__isnull=True, is_finalized=True)
    save_layers(document.business, prepared, posting)
    apply_physical_returns(document, actor=actor, sale=sale, lines=stock_lines)


def reverse_note_returns(document: Any, *, actor: User, sale: bool, effective_date: date, reason: str) -> None:
    field = "credit_note_line" if sale else "debit_note_line"
    originals = list(StockCostLayer.objects.filter(business=document.business, reversal_of__isnull=True,
        **{field + "__document_id": document.pk}).order_by("inventory_item_id", "-ordinal"))
    if not originals:
        return
    require_module(actor, document.business, "inventory_items")
    layers = prepare_reversals(document.business, originals, effective_date)
    if sale:
        source = AccountingSource.objects.filter(business=document.business, kind=SourceKind.INVENTORY_CREDIT_RETURN, document_id=document.pk).first()
        posting = reverse_posting(business=document.business, actor=actor, resource="credit_notes", source=source,
                                  effective_date=effective_date, description=reason) if source else None
    else:
        posting = document.source.postings.get(reversal_of__isnull=False, is_finalized=True)
    save_layers(document.business, PreparedValuation(layers, []), posting)
    apply_physical_returns(document, actor=actor, sale=sale, lines=[], reversal_date=effective_date)
