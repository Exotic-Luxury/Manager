from decimal import Decimal, localcontext
from typing import Any

from rest_framework.exceptions import ValidationError

from apps.inventory_kits.models import InventoryKit


def expand_kit(kit: InventoryKit, quantity: Decimal, unit_price: Decimal | None = None, *, historical: bool = False) -> list[dict[str, Any]]:
    """Snapshot the recipe into a revenue line and zero-price inventory lines."""
    if not historical and not kit.is_active:
        raise ValidationError("El kit está inactivo.")
    if not kit.sales_account.is_active:
        raise ValidationError("La cuenta de ingresos del kit está inactiva.")
    components = list(kit.components.select_related("inventory_item").order_by("id"))
    if not components:
        raise ValidationError("Defina los componentes del kit antes de venderlo.")
    if quantity <= 0 or (unit_price is not None and unit_price < 0):
        raise ValidationError("La cantidad y el precio del kit son inválidos.")
    description = kit.description or " · ".join(filter(None, [kit.item_code, kit.name]))
    lines: list[dict[str, Any]] = [{
        "description": description,
        "account": kit.sales_account,
        "tax_code": kit.tax_code,
        "quantity": quantity,
        "unit_price": kit.sales_price if unit_price is None else unit_price,
    }]
    for component in components:
        item = component.inventory_item
        if not item.is_active:
            raise ValidationError(f"El componente {item.name} está inactivo.")
        with localcontext() as context:
            context.prec = 64
            required = component.quantity * quantity
        if required != required.quantize(Decimal("0.0000000001")) or required >= Decimal("100000000000000"):
            raise ValidationError("La cantidad resultante supera la precisión de inventario.")
        lines.append({
            "inventory_item": item,
            "description": f"{kit.item_code or kit.name} · {item.name}",
            "account": kit.sales_account,
            "quantity": required,
            "unit_price": Decimal(0),
        })
    return lines
