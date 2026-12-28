from collections import deque
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
from typing import Any
from uuid import UUID, uuid5

from django.db.models import F, Q, Sum
from rest_framework.exceptions import ValidationError

from apps.businesses.models import Business
from apps.common.money import checked_amount, quantize_amount
from apps.currencies.services import ensure_base_currency
from apps.inventory_items.models import (
    InventoryItem,
    InventoryUnitCost,
    StockCostAllocation,
    StockCostLayer,
    ValuationMethod,
)
from apps.ledger.models import (
    Account,
    AccountingSource,
    AccountKind,
    AccountRole,
    Posting,
    PostingLine,
    SourceKind,
)
from apps.ledger.services import LineInput, check_historical_date, post_document, reverse_posting
from apps.purchase_invoices.models import PurchaseInvoiceLine
from apps.sales_invoices.models import SalesInvoiceLine
from apps.users.models import User

ZERO = Decimal(0)


@dataclass(frozen=True)
class CarryingBalance:
    ordinal: int = 0
    quantity: Decimal = ZERO
    value: Decimal = ZERO
    effective_date: date | None = None

    @classmethod
    def latest(cls, business: Business, item_id: UUID) -> "CarryingBalance":
        layer = StockCostLayer.objects.filter(business=business, inventory_item_id=item_id).order_by("-ordinal").first()
        return cls(layer.ordinal, layer.balance_quantity, layer.balance_value_base, layer.effective_date) if layer else cls()

    def add(self, quantity: Decimal, value: Decimal, day: date) -> "CarryingBalance":
        with localcontext() as ctx:
            ctx.prec = 64
            updated = CarryingBalance(self.ordinal + 1, self.quantity + quantity, self.value + value, day)
        if updated.quantity < 0 or updated.value < 0 or (updated.quantity == 0 and updated.value != 0):
            raise ValidationError("Las existencias propias y su valor deben conservar un saldo válido.")
        return updated

    def cost(self, quantity: Decimal, precision: int) -> Decimal:
        if quantity > self.quantity:
            raise ValidationError("Cantidad insuficiente en el inventario propio. Registre primero la factura de compra.")
        if quantity == self.quantity:
            return checked_amount(self.value, precision)
        with localcontext() as ctx:
            ctx.prec = 96
            factor = Decimal(10) ** precision
            rounded_units = (2 * self.value * quantity * factor + self.quantity) // (2 * self.quantity)
            return checked_amount(rounded_units / factor, precision)


@dataclass
class FifoLot:
    layer: StockCostLayer
    quantity: Decimal
    value: Decimal


@dataclass
class PreparedValuation:
    layers: list[StockCostLayer]
    allocations: list[StockCostAllocation]


def fifo_lots(item: InventoryItem) -> deque[FifoLot]:
    active = Q(fifo_consumptions__outgoing_layer__reversal__isnull=True)
    rows = StockCostLayer.objects.filter(business=item.business, inventory_item=item, quantity__gt=0,
        reversal_of__isnull=True, reversal__isnull=True).annotate(
        consumed=Sum("fifo_consumptions__quantity", filter=active, default=ZERO),
        consumed_value=Sum("fifo_consumptions__value_base", filter=active, default=ZERO),
    ).order_by("ordinal")
    with localcontext() as context:
        context.prec = 64
        return deque(FifoLot(row,row.quantity-getattr(row,"consumed"),row.value_base-getattr(row,"consumed_value"))
                     for row in rows if row.quantity>getattr(row,"consumed"))


def consume_fifo(lots: deque[FifoLot], quantity: Decimal, precision: int) -> list[tuple[StockCostLayer,Decimal,Decimal]]:
    consumed = []
    with localcontext() as context:
        context.prec = 64
        remaining=quantity
        while remaining>ZERO and lots:
            lot=lots[0]
            take=min(remaining,lot.quantity)
            value=CarryingBalance(quantity=lot.quantity,value=lot.value).cost(take,precision)
            consumed.append((lot.layer,take,value))
            lot.quantity-=take
            lot.value-=value
            remaining-=take
            if not lot.quantity:
                lots.popleft()
        if remaining:
            raise ValidationError("Cantidad insuficiente en los lotes propios FIFO.")
    return consumed


def legacy_blocked(item: InventoryItem) -> bool:
    return any(model.objects.filter(inventory_item=item, document__source__unvalued_inventory__isnull=False).exists()
               for model in (PurchaseInvoiceLine, SalesInvoiceLine))


def require_valuation_accounts(item: InventoryItem, expense: Account | None, *, outgoing: bool) -> None:
    if legacy_blocked(item):
        raise ValidationError(f"El producto {item.item_code or item.name} tiene historial pendiente de conciliación de inventario.")
    account = item.inventory_account
    if not account or not account.is_active or account.role != AccountRole.INVENTORY:
        raise ValidationError(f"Configure la cuenta de inventario de {item.item_code or item.name}.")
    if outgoing and (not expense or not expense.is_active or expense.role != AccountRole.GENERAL
                     or expense.group.kind != AccountKind.EXPENSE):
        raise ValidationError(f"Configure una cuenta de gasto válida para {item.item_code or item.name}.")


def prepare_layers(business: Business, lines: list[Any], field: str, effective_date: date,
                   *, purchase_posting: Posting | None = None, expense_account: Account | None = None, production: bool = False) -> PreparedValuation:
    """Compute the movement sequence while the caller holds the company lock."""
    check_historical_date(business, effective_date)
    base = ensure_base_currency(business)
    precision = base.currency.decimal_places
    balances: dict[UUID, CarryingBalance] = {}
    fifo_states: dict[UUID, deque[FifoLot]] = {}
    layers: list[StockCostLayer] = []
    allocations: list[StockCostAllocation] = []
    purchase_amounts = {
        row.source_line_id: row.debit_base for row in purchase_posting.lines.all()
    } if purchase_posting else {}

    if purchase_posting:
        for cost in PurchaseInvoiceLine.objects.filter(document_id=purchase_posting.source.document_id, landed_cost_for__isnull=False):
            assert cost.landed_cost_for_id is not None
            purchase_amounts[cost.landed_cost_for_id] = purchase_amounts.get(cost.landed_cost_for_id, ZERO) + purchase_amounts.get(cost.pk, ZERO)
    for line in lines:
        item = line.inventory_item
        if item.pk not in balances:
            balances[item.pk] = CarryingBalance.latest(business, item.pk)
        previous = balances[item.pk]
        if previous.effective_date and effective_date < previous.effective_date:
            raise ValidationError("La fecha precede a una valoración ya registrada para el producto.")
        expense = None if purchase_posting or production else expense_account or item.cost_account
        require_valuation_accounts(item, expense, outgoing=purchase_posting is None and not production)
        consumed: list[tuple[StockCostLayer, Decimal, Decimal]] = []
        manual_cost = None
        if purchase_posting:
            if line.account_id != item.inventory_account_id:
                raise ValidationError("La cuenta de la línea de compra debe ser la cuenta de inventario del producto.")
            quantity, value = line.quantity, purchase_amounts.get(line.pk, ZERO)
        elif item.valuation_method == ValuationMethod.FIFO:
            if item.pk not in fifo_states:
                fifo_states[item.pk]=fifo_lots(item)
            consumed=consume_fifo(fifo_states[item.pk],line.quantity,precision)
            quantity=-line.quantity
            with localcontext() as context:
                context.prec=64
                value=-sum((cost for _,_,cost in consumed),ZERO)
        elif item.valuation_method == ValuationMethod.MANUAL:
            manual_cost = InventoryUnitCost.objects.filter(inventory_item=item, effective_date__lte=effective_date, legacy_reference_only=False).first()
            if manual_cost is None:
                raise ValidationError(f"Configure un costo unitario manual vigente para {item.item_code or item.name}.")
            with localcontext() as context:
                context.prec = 64
                quantity = -line.quantity
                value = -checked_amount(quantize_amount(line.quantity * manual_cost.unit_cost_base, precision), precision)
            if previous.quantity + quantity < 0:
                raise ValidationError("Cantidad insuficiente en el inventario propio.")
            if previous.value + value < 0 or (previous.quantity + quantity == 0 and previous.value + value != 0):
                raise ValidationError("El costo manual requiere un ajuste previo del valor contable del inventario.")
        else:
            quantity, value = -line.quantity, -previous.cost(line.quantity, precision)
        updated = previous.add(quantity, value, effective_date)
        balances[item.pk] = updated
        layer=StockCostLayer(
            business=business, inventory_item=item, inventory_account=item.inventory_account, expense_account=expense,
            quantity=quantity, value_base=value, effective_date=effective_date, ordinal=updated.ordinal,
            balance_quantity=updated.quantity, balance_value_base=updated.value, manual_unit_cost=manual_cost, **{field: line},
        )
        layers.append(layer)
        allocations.extend(StockCostAllocation(business=business,lot_layer=lot,outgoing_layer=layer,quantity=qty,value_base=cost)
                           for lot,qty,cost in consumed)
    return PreparedValuation(layers,allocations)


def cost_entries(business: Business, layers: list[StockCostLayer], division_id: UUID | None = None, project_id: UUID | None = None) -> list[LineInput]:
    base = ensure_base_currency(business)
    entries: list[LineInput] = []
    for layer in layers:
        cost = -layer.value_base
        if not cost:
            continue
        description = f"Costo de {layer.inventory_item.item_code or layer.inventory_item.name}"[:255]
        if layer.expense_account_id is None:
            raise ValidationError("La salida requiere una cuenta de gasto.")
        entries.append(LineInput(account_id=layer.expense_account_id, currency_id=base.pk, debit=cost, credit=ZERO,
                                 position=len(entries) + 1, source_line_id=layer.pk, division_id=division_id,
                                 description=description, project_id=layer.sales_line.project_id if layer.sales_line else project_id))
        entries.append(LineInput(account_id=layer.inventory_account_id, currency_id=base.pk, debit=ZERO, credit=cost,
                                 position=len(entries) + 1, source_line_id=uuid5(layer.pk, "inventory-credit"),
                                 division_id=division_id, description=description))
    return entries


def check_account_balances(business: Business, account_ids: set[UUID]) -> None:
    for account in Account.objects.filter(business=business, pk__in=account_ids):
        ledger = PostingLine.objects.filter(business=business, account=account, posting__is_finalized=True).order_by().values(
            "posting__effective_date").annotate(value=Sum(F("debit_base") - F("credit_base")))
        subledger = StockCostLayer.objects.filter(business=business, inventory_account=account).order_by().values(
            "effective_date").annotate(value=Sum("value_base"))
        gl = {row["posting__effective_date"]: row["value"] for row in ledger if row["value"]}
        owned = {row["effective_date"]: row["value"] for row in subledger if row["value"]}
        if gl != owned:
            raise ValidationError(f"La cuenta {account.code} contiene valores de inventario sin conciliación por producto.")


def save_layers(business: Business, prepared: PreparedValuation, posting: Posting | None) -> None:
    for layer in prepared.layers:
        layer.posting = posting
        layer.save(force_insert=True)
    StockCostAllocation.objects.bulk_create(prepared.allocations)
    check_account_balances(business, {layer.inventory_account_id for layer in prepared.layers})


def apply_invoice_valuation(document: Any, *, sale: bool, actor: User, lines: list[Any]) -> None:
    stock_lines = [line for line in lines if line.inventory_item_id]
    if not stock_lines:
        return
    business = document.business
    if sale:
        layers = prepare_layers(business, stock_lines, "sales_line", document.document_date)
        entries = cost_entries(business, layers.layers, document.division_id)
        posting = post_document(
            business=business, actor=actor, resource="sales_invoices", source_kind=SourceKind.INVENTORY_COST,
            document_id=document.pk, effective_date=document.document_date,
            description=f"Costo de ventas {document.reference}"[:255], lines=entries,
        ) if entries else None
    else:
        posting = document.source.postings.get(reversal_of__isnull=True, is_finalized=True)
        layers = prepare_layers(business, stock_lines, "purchase_line", document.document_date, purchase_posting=posting)
    save_layers(business, layers, posting)


def prepare_write_off(document: Any, actor: User, lines: list[Any]) -> tuple[PreparedValuation, Posting | None]:
    layers = prepare_layers(document.business, lines, "write_off_line", document.document_date,
                            expense_account=document.expense_account)
    entries = cost_entries(document.business, layers.layers, project_id=document.project_id)
    posting = post_document(
        business=document.business, actor=actor, resource="inventory_write_offs", source_kind=SourceKind.INVENTORY_WRITE_OFF,
        document_id=document.pk, effective_date=document.document_date, description=document.description, lines=entries,
    ) if entries else None
    return layers, posting


def prepare_reversals(business: Business, originals: list[StockCostLayer],
                      effective_date: date) -> list[StockCostLayer]:
    check_historical_date(business, effective_date)
    layers = []
    balances: dict[UUID, CarryingBalance] = {}
    for item_id in {row.inventory_item_id for row in originals}:
        group = [row for row in originals if row.inventory_item_id == item_id]
        active = StockCostLayer.objects.filter(
            business=business, inventory_item_id=item_id, reversal_of__isnull=True, reversal__isnull=True,
        ).order_by("-ordinal")
        if [row.pk for row in group] != list(active.values_list("pk", flat=True)[:len(group)]):
            raise ValidationError("Revierta primero las valoraciones posteriores del producto.")
        balances[item_id] = CarryingBalance.latest(business, item_id)

    for original in originals:
        previous = balances[original.inventory_item_id]
        if previous.effective_date and effective_date < previous.effective_date:
            raise ValidationError("La fecha de reversión precede a una valoración del producto.")
        updated = previous.add(-original.quantity, -original.value_base, effective_date)
        balances[original.inventory_item_id] = updated
        layers.append(StockCostLayer(
            business=business, inventory_item_id=original.inventory_item_id, inventory_account_id=original.inventory_account_id,
            expense_account_id=original.expense_account_id, purchase_line_id=original.purchase_line_id,
            sales_line_id=original.sales_line_id, write_off_line_id=original.write_off_line_id,
            manual_unit_cost_id=original.manual_unit_cost_id, adjustment_id=original.adjustment_id,
            credit_note_line_id=original.credit_note_line_id, debit_note_line_id=original.debit_note_line_id, return_of_id=original.return_of_id,
            production_line_id=original.production_line_id, opening_item_id=original.opening_item_id, reversal_of=original, quantity=-original.quantity, value_base=-original.value_base, effective_date=effective_date,
            ordinal=updated.ordinal, balance_quantity=updated.quantity, balance_value_base=updated.value,
        ))
    return layers


def reverse_inventory(document: Any, *, actor: User, field: str, effective_date: date, reason: str) -> None:
    business = document.business
    originals = list(StockCostLayer.objects.filter(
        business=business, reversal_of__isnull=True, **{f"{field}__document_id": document.pk},
    ).order_by("inventory_item_id", "-ordinal"))
    if not originals:
        return
    layers = prepare_reversals(business, originals, effective_date)
    posting = None
    if field == "purchase_line":
        posting = document.source.postings.get(reversal_of__isnull=False, is_finalized=True)
    else:
        source = document.source if field == "write_off_line" else AccountingSource.objects.filter(
            business=business, kind=SourceKind.INVENTORY_COST, document_id=document.pk
        ).first()
        if source:
            posting = reverse_posting(
                business=business, actor=actor, resource="inventory_write_offs" if field == "write_off_line" else "sales_invoices",
                source=source, effective_date=effective_date, description=reason,
            )
    save_layers(business, PreparedValuation(layers, []), posting)
