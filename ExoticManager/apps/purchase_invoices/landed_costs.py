from decimal import Decimal, localcontext
from typing import Any

from rest_framework.exceptions import ValidationError

from apps.common.catalog import validate_instance
from apps.common.money import checked_amount, quantize_amount
from apps.purchase_invoices.models import PurchaseInvoice, PurchaseInvoiceLine, PurchaseLandedCost

ZERO = Decimal(0)


def replace_landed_costs(document: PurchaseInvoice, payloads: list[dict[str, Any]]) -> None:
    document.landed_costs.all().delete()
    for position, payload in enumerate(payloads, 1):
        cost = PurchaseLandedCost(business=document.business, document=document, position=position, **payload)
        validate_instance(cost)
        cost.save()


def allocate_landed_costs(document: PurchaseInvoice, regular_lines: list[PurchaseInvoiceLine]) -> list[PurchaseInvoiceLine]:
    """Apportion each acquisition charge by the untaxed value of purchased inventory."""
    from apps.common.document_services import PURCHASE_INVOICE, calculate_line

    document.lines.filter(landed_cost_for__isnull=False).delete()
    charges = list(document.landed_costs.all())
    if not charges:
        return []
    items = [line for line in regular_lines if line.inventory_item_id and line.subtotal > 0]
    if not items:
        raise ValidationError("Los costos adicionales requieren partidas de inventario con valor positivo.")
    if document.currency is None:
        raise ValidationError("Defina la moneda de la factura.")
    precision = document.currency.currency.decimal_places
    generated: list[PurchaseInvoiceLine] = []
    with localcontext() as context:
        context.prec = 64
        for charge in charges:
            remaining = checked_amount(charge.amount, precision)
            remaining_weight = sum((line.subtotal for line in items), ZERO)
            for original in items:
                share = remaining if original.subtotal == remaining_weight else quantize_amount(original.subtotal * remaining / remaining_weight, precision)
                remaining -= share
                remaining_weight -= original.subtotal
                if not share:
                    continue
                line = PurchaseInvoiceLine(
                    business=document.business, document=document, position=len(regular_lines) + len(generated) + 1,
                    landed_cost=charge, landed_cost_for=original, account=original.account, project=original.project,
                    description=(charge.description or "Costo de adquisición")[:255], quantity=Decimal(1), unit_price=share, tax_code=charge.tax_code,
                )
                calculate_line(line, document, PURCHASE_INVOICE)
                line.save()
                generated.append(line)
    return generated
