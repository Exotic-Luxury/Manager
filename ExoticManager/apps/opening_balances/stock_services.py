from collections import defaultdict
from datetime import date
from decimal import Decimal, localcontext
from typing import Any

from rest_framework.exceptions import ValidationError

from apps.common.catalog import validate_instance
from apps.common.money import checked_amount
from apps.common.stock_services import historical_balances
from apps.currencies.services import ensure_base_currency
from apps.inventory_items.models import StockCostLayer, StockMovement
from apps.inventory_items.valuation import (
    CarryingBalance,
    PreparedValuation,
    prepare_reversals,
    require_valuation_accounts,
    save_layers,
)
from apps.ledger.models import AccountRole, Posting
from apps.opening_balances.models import (
    OpeningBalanceImport,
    OpeningInventoryCommitment,
    OpeningInventoryItem,
    OpeningInventoryLocation,
)

ZERO = Decimal(0)


def prepare_inventory(opening: OpeningBalanceImport, values: list[dict[str, Any]]) -> None:
    base = ensure_base_currency(opening.business)
    expected: dict[tuple[Any, Any], Decimal] = defaultdict(Decimal)
    actual: dict[tuple[Any, Any], Decimal] = defaultdict(Decimal)
    for raw in values:
        item = raw["inventory_item"]
        if not item.is_active:
            raise ValidationError("El inventario inicial requiere productos activos.")
        require_valuation_accounts(item, None, outgoing=False)
        positions = raw.get("locations", [])
        obligations = raw.get("commitments", [])
        with localcontext() as context:
            context.prec = 64
            owned = sum((record["quantity"] for record in positions), ZERO) + sum(
                (record["quantity"] if record.get("supplier") is not None else -record["quantity"] for record in obligations), ZERO
            )
        value = checked_amount(raw["value_base"], base.currency.decimal_places)
        record = OpeningInventoryItem(business=opening.business, opening_balance=opening, inventory_item=item,
            inventory_account=item.inventory_account, division=raw.get("division"), owned_quantity=owned, value_base=value)
        validate_instance(record)
        record.save()
        for payload in positions:
            position = OpeningInventoryLocation(business=opening.business, opening_item=record, **payload)
            validate_instance(position)
            if not position.location.is_active:
                raise ValidationError("Seleccione almacenes activos.")
            position.save()
        for payload in obligations:
            commitment = OpeningInventoryCommitment(business=opening.business, opening_item=record, **payload)
            validate_instance(commitment)
            commitment.save()
        if value:
            expected[(record.inventory_account_id, record.division_id)] += value
    for line in opening.lines.select_related("account", "currency").all():
        if line.account.role == AccountRole.INVENTORY:
            if line.currency_id != base.pk or line.credit:
                raise ValidationError("El saldo inicial de inventario requiere un débito en moneda base.")
            actual[(line.account_id, line.division_id)] += line.debit
    if dict(actual) != dict(expected):
        raise ValidationError("Los débitos iniciales de inventario deben coincidir con el valor de los productos por cuenta y división.")


def apply_inventory(opening: OpeningBalanceImport, posting: Posting | None) -> None:
    business = opening.business
    layers = []
    moves: list[StockMovement] = []
    for record in opening.inventory_items.prefetch_related("locations"):
        previous = CarryingBalance.latest(business, record.inventory_item_id)
        if previous.ordinal:
            raise ValidationError("El producto ya tiene valoraciones anteriores.")
        if record.owned_quantity:
            updated = previous.add(record.owned_quantity, record.value_base, opening.effective_date)
            layers.append(StockCostLayer(business=business, inventory_item_id=record.inventory_item_id,
                inventory_account_id=record.inventory_account_id, opening_item=record, effective_date=opening.effective_date,
                ordinal=updated.ordinal, quantity=record.owned_quantity, value_base=record.value_base,
                balance_quantity=updated.quantity, balance_value_base=updated.value))
        moves.extend(StockMovement(business=business, inventory_item_id=record.inventory_item_id, location_id=position.location_id,
            opening_location=position, effective_date=opening.effective_date, quantity=position.quantity) for position in record.locations.all())
    StockMovement.objects.bulk_create(moves)
    save_layers(business, PreparedValuation(layers, []), posting)


def prepare_inventory_reversal(opening: OpeningBalanceImport, effective_date: date) -> PreparedValuation:
    originals = list(StockCostLayer.objects.filter(opening_item__opening_balance=opening, reversal_of__isnull=True).order_by("inventory_item_id", "-ordinal"))
    return PreparedValuation(prepare_reversals(opening.business, originals, effective_date), [])


def reverse_inventory(opening: OpeningBalanceImport, effective_date: date, prepared: PreparedValuation, posting: Posting | None) -> None:
    business = opening.business
    moves = [StockMovement(business=business, inventory_item_id=record.inventory_item_id, location_id=record.location_id,
        opening_location_id=record.opening_location_id, effective_date=effective_date, quantity=-record.quantity, reversal_of=record)
        for record in StockMovement.objects.filter(opening_location__opening_item__opening_balance=opening,reversal_of__isnull=True)]
    StockMovement.objects.bulk_create(moves)
    for item_id,location_id in {(move.inventory_item_id,move.location_id) for move in moves}:
        rows=StockMovement.objects.filter(business=business,inventory_item_id=item_id,location_id=location_id)
        if any(value < 0 for value in historical_balances(rows)):
            raise ValidationError("La reversión dejaría existencias físicas negativas.")
    save_layers(business, prepared, posting)
