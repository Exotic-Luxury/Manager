from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext
from typing import Any
from uuid import UUID, uuid5

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import model_snapshot, record_change
from apps.businesses.access import lock_business, require_module
from apps.businesses.models import Business
from apps.common.catalog import get_locked_record, validate_instance
from apps.common.document_models import DocumentStatus
from apps.common.stock_models import StockDocument
from apps.delivery_notes.models import DeliveryNote, DeliveryNoteLine
from apps.goods_receipts.models import GoodsReceipt, GoodsReceiptLine
from apps.inventory_items.models import StockMovement
from apps.inventory_items.valuation import (
    PreparedValuation,
    prepare_write_off,
    reverse_inventory,
    save_layers,
)
from apps.inventory_transfers.models import InventoryTransfer, InventoryTransferLine
from apps.inventory_write_offs.models import InventoryWriteOff, InventoryWriteOffLine
from apps.ledger.services import check_historical_date, open_period
from apps.users.models import User


@dataclass(frozen=True)
class StockSpec:
    resource: str
    model: type[StockDocument]
    line_model: type[GoodsReceiptLine] | type[DeliveryNoteLine] | type[InventoryTransferLine] | type[InventoryWriteOffLine]
    movement_field: str
    direction: int
    order_resource: str = ""
    party_resource: str = ""


RECEIPT = StockSpec("goods_receipts", GoodsReceipt, GoodsReceiptLine, "receipt_line", 1,
                    "purchase_orders", "suppliers")
DELIVERY = StockSpec("delivery_notes", DeliveryNote, DeliveryNoteLine, "delivery_line", -1,
                     "sales_orders", "customers")
TRANSFER = StockSpec("inventory_transfers", InventoryTransfer, InventoryTransferLine, "transfer_line", -1)
WRITE_OFF = StockSpec("inventory_write_offs", InventoryWriteOff, InventoryWriteOffLine, "write_off_line", -1)


def snapshot(doc: Any) -> dict[str, Any]:
    return {**model_snapshot(doc), "lines": [model_snapshot(line) for line in doc.lines.all()]}


def change(spec: StockSpec, doc: Any, actor: User, action: str, before: dict | None = None) -> None:
    record_change(business=doc.business, actor=actor, resource=spec.resource, object_id=doc.pk,
                  version=doc.version, action=action, before=before,
                  after=None if action == "deleted" else snapshot(doc))


def validate_links(spec: StockSpec, doc: Any, actor: User, *, confirmed: bool) -> None:
    require_module(actor, doc.business, "inventory_locations")
    require_module(actor, doc.business, "inventory_items")
    if confirmed and not doc.location.is_active:
        raise ValidationError("El almacén está inactivo.")
    if spec == WRITE_OFF:
        require_module(actor, doc.business, "ledger")
        if confirmed and not doc.expense_account.is_active:
            raise ValidationError("La cuenta de gasto está inactiva.")
        return
    if not spec.order_resource:
        if confirmed and not doc.destination.is_active:
            raise ValidationError("El almacén de destino está inactivo.")
        return
    require_module(actor, doc.business, spec.party_resource)
    if doc.invoice_id:
        require_module(actor, doc.business, "purchase_invoices" if spec == RECEIPT else "sales_invoices")
        if (doc.invoice.party_id != doc.party_id or doc.invoice.physical_location_id != doc.location_id
                or doc.invoice.document_date != doc.document_date or doc.invoice.status != DocumentStatus.POSTED):
            raise ValidationError("La recepción o entrega automática debe corresponder a su factura contabilizada.")
    if confirmed and not doc.party.is_active:
        raise ValidationError("El tercero está inactivo.")
    if doc.order_id:
        require_module(actor, doc.business, spec.order_resource)
        if (doc.order.party_id != doc.party_id or doc.order.document_date is None
                or doc.order.document_date > doc.document_date):
            raise ValidationError("La orden y el documento de inventario deben coincidir en tercero y fecha.")
        if confirmed and doc.order.status != DocumentStatus.ISSUED:
            raise ValidationError("La orden debe estar emitida.")


def validate_line(spec: StockSpec, doc: Any, line: Any, *, confirmed: bool) -> None:
    if confirmed and not line.inventory_item.is_active:
        raise ValidationError("El producto está inactivo.")
    if spec.order_resource:
        if doc.invoice_id and (not line.invoice_line_id or line.invoice_line.document_id != doc.invoice_id
                or line.invoice_line.inventory_item_id != line.inventory_item_id or line.invoice_line.quantity != line.quantity):
            raise ValidationError("La cantidad y el artículo deben coincidir con la línea de factura.")
        if not doc.invoice_id and line.invoice_line_id:
            raise ValidationError("La línea de factura requiere un documento físico vinculado.")
        if doc.order_id and (
            not line.order_line_id or line.order_line.document_id != doc.order_id
            or line.order_line.inventory_item_id != line.inventory_item_id
        ):
            raise ValidationError("Seleccione la línea de inventario correspondiente de la orden.")
        if not doc.order_id and line.order_line_id:
            raise ValidationError("La línea vinculada requiere una orden.")


@transaction.atomic
def save_stock(spec: StockSpec, *, business: Business, actor: User, data: dict[str, Any],
               key: UUID | None = None, version: int | None = None) -> StockDocument:
    business = lock_business(actor, business, spec.resource)
    doc: Any
    if key is None:
        doc = spec.model(business=business)
    else:
        if version is None:
            raise ValidationError("Se requiere la versión del documento.")
        doc = get_locked_record(spec.model, business, key, version)
    if doc.status != DocumentStatus.DRAFT:
        raise ValidationError("Solo puede editar borradores.")
    before = None if key is None else snapshot(doc)
    lines = data.pop("lines")
    if spec.order_resource:
        data.setdefault("order", None)
    for field, value in data.items():
        setattr(doc, field, value)
    if key is not None:
        doc.version += 1
    validate_instance(doc)
    validate_links(spec, doc, actor, confirmed=False)
    doc.save()
    from apps.custom_fields.extended_values import (
        copy_converted_document,
        restore_line_fields,
        snapshot_line_fields,
    )
    preserved = snapshot_line_fields(doc, lines)
    doc.lines.all().delete()
    for position, payload in enumerate(lines, start=1):
        values = dict(payload)
        source_id = values.pop("line_id", None)
        line: Any = spec.line_model(business=business, document=doc, position=position, **values)
        validate_instance(line)
        validate_line(spec, doc, line, confirmed=False)
        line.save()
        restore_line_fields(line, source_id, preserved)
    if key is None:
        copy_converted_document(doc)
    change(spec, doc, actor, "created" if key is None else "updated", before)
    return doc


def historical_balances(moves: Any) -> list[Decimal]:
    with localcontext() as context:
        context.prec = 64
        balance = Decimal(0)
        balances = []
        for row in moves.order_by("effective_date").values("effective_date").annotate(total=Sum("quantity")):
            balance += row["total"]
            balances.append(balance)
        return balances


def validate_balances(spec: StockSpec, doc: Any, movements: list[StockMovement]) -> None:
    for location_id, item_id in {(move.location_id, move.inventory_item_id) for move in movements}:
        rows = StockMovement.objects.filter(business=doc.business, location_id=location_id, inventory_item_id=item_id)
        if any(value < 0 for value in historical_balances(rows)):
            raise ValidationError("Existencias insuficientes en el almacén para la fecha del movimiento o una fecha posterior.")
    if spec.order_resource and doc.order_id:
        for line in doc.order.lines.filter(inventory_item__isnull=False):
            rows = StockMovement.objects.filter(**{f"{spec.movement_field}__order_line_id": line.pk})
            if any(not 0 <= spec.direction * value <= line.quantity for value in historical_balances(rows)):
                raise ValidationError("La cantidad recibida o entregada supera la cantidad pendiente de la orden.")


@transaction.atomic
def confirm_stock(spec: StockSpec, *, business: Business, actor: User, key: UUID, version: int,
                  reversal_date: date | None = None, invoice_operation: bool = False) -> StockDocument:
    business = lock_business(actor, business, spec.resource)
    doc: Any = get_locked_record(spec.model, business, key, version)
    if spec.order_resource and doc.invoice_id and not invoice_operation:
        raise ValidationError("Confirme o revierta este movimiento desde su factura de origen.")
    before = snapshot(doc)
    effective_date = reversal_date or doc.document_date
    if effective_date < doc.document_date or effective_date > timezone.localdate():
        raise ValidationError("La fecha debe estar entre la fecha del documento y hoy.")
    open_period(business, effective_date)
    check_historical_date(business, effective_date)
    movements: list[StockMovement] = []
    layers = PreparedValuation([], [])
    posting = None
    if reversal_date is not None:
        if doc.status != DocumentStatus.POSTED:
            raise ValidationError("Solo puede revertir movimientos confirmados.")
        originals = StockMovement.objects.filter(
            **{f"{spec.movement_field}__document_id": doc.pk}, reversal_of__isnull=True
        )
        for original in originals:
            movements.append(StockMovement(
                business=business, inventory_item_id=original.inventory_item_id,
                location_id=original.location_id, effective_date=effective_date,
                quantity=-original.quantity, reversal_of=original,
                **{spec.movement_field + "_id": getattr(original, spec.movement_field + "_id")},
            ))
        doc.status = DocumentStatus.REVERSED
    else:
        if doc.status != DocumentStatus.DRAFT:
            raise ValidationError("Solo puede confirmar borradores.")
        validate_links(spec, doc, actor, confirmed=True)
        lines = list(doc.lines.select_related("inventory_item"))
        if not lines:
            raise ValidationError("Agregue al menos un producto.")
        for line in lines:
            validate_line(spec, doc, line, confirmed=True)
            movements.append(StockMovement(
                business=business, location=doc.location, inventory_item=line.inventory_item,
                effective_date=effective_date, quantity=spec.direction * line.quantity,
                **{spec.movement_field: line},
            ))
            if spec == TRANSFER:
                movements.append(StockMovement(
                    business=business, location=doc.destination, inventory_item=line.inventory_item,
                    effective_date=effective_date, quantity=line.quantity, transfer_line=line,
                ))
        if spec == WRITE_OFF:
            layers, posting = prepare_write_off(doc, actor, lines)
            doc.source = posting.source if posting else None
            doc.total_base = -sum(layer.value_base for layer in layers.layers)
        doc.status = DocumentStatus.POSTED
    doc.version += 1
    fields = ["status", "version", "updated_at"]
    if spec == WRITE_OFF and reversal_date is None:
        fields.extend(["source", "total_base"])
    doc.save(update_fields=fields)
    StockMovement.objects.bulk_create(movements)
    validate_balances(spec, doc, movements)
    if spec == WRITE_OFF:
        if reversal_date:
            reverse_inventory(doc, actor=actor, field="write_off_line", effective_date=effective_date,
                              reason=f"Reversión de {doc.reference}"[:255])
        else:
            save_layers(business, layers, posting)
    change(spec, doc, actor, "reversed" if reversal_date else "posted", before)
    if spec.order_resource and doc.order_id:
        # Preserve optimistic concurrency and notify open order screens of fulfillment changes.
        order = doc.order
        previous = model_snapshot(order)
        order.version += 1
        order.save(update_fields=["version", "updated_at"])
        record_change(business=business, actor=actor, resource=spec.order_resource, object_id=order.pk,
                      version=order.version, action="fulfillment_changed", before=previous,
                      after=model_snapshot(order),
                      event_type=f"{'purchase_order' if spec == RECEIPT else 'sales_order'}_status_changed",
                      event_data={"id": str(order.pk), "reference": order.reference, "status": order.status,
                                  "total_amount": format(order.total, "f"),
                                  "currency_code": order.currency.currency_id,
                                  "stock_document_id": str(doc.pk), "stock_status": doc.status,
                                  "stock_resource": spec.resource})
    return doc


@transaction.atomic
def delete_stock(spec: StockSpec, *, business: Business, actor: User, key: UUID, version: int) -> None:
    business = lock_business(actor, business, spec.resource)
    doc = get_locked_record(spec.model, business, key, version)
    if doc.status != DocumentStatus.DRAFT:
        raise ValidationError("Solo puede eliminar borradores.")
    before = snapshot(doc)
    doc.version += 1
    change(spec, doc, actor, "deleted", before)
    doc.delete()


def create_invoice_stock(document: Any, *, actor: User, sale: bool, lines: list[Any]) -> None:
    if not document.physical_location_id:
        return
    spec = DELIVERY if sale else RECEIPT
    order_field = "sales_order" if sale else "purchase_order"
    order = getattr(document, order_field)
    stock_lines = [line for line in lines if line.inventory_item_id]
    if not stock_lines:
        raise ValidationError("La recepción o entrega simultánea requiere productos de inventario.")
    reference = f"{document.reference or document.pk} · {'Entrega' if sale else 'Recepción'}"[:255]
    if spec.model._default_manager.filter(business=document.business, reference=reference).exists():
        reference = f"AUTO-{document.pk}"
    stock = save_stock(spec, business=document.business, actor=actor, data={
        "id": uuid5(document.pk, "physical_document"), "invoice": document, "party": document.party,
        "order": order, "location": document.physical_location, "document_date": document.document_date,
        "reference": reference, "description": document.description,
        "lines": [{"inventory_item": line.inventory_item, "quantity": line.quantity, "description": line.description,
                   "invoice_line": line, "order_line": getattr(line, order_field + "_line")} for line in stock_lines],
    })
    confirm_stock(spec, business=document.business, actor=actor, key=stock.pk, version=stock.version, invoice_operation=True)


def reverse_invoice_stock(document: Any, *, actor: User, sale: bool, effective_date: date) -> None:
    if not document.physical_location_id:
        return
    spec = DELIVERY if sale else RECEIPT
    model = DeliveryNote if sale else GoodsReceipt
    stock = model.objects.get(invoice=document)
    confirm_stock(spec, business=document.business, actor=actor, key=stock.pk, version=stock.version,
                  reversal_date=effective_date, invoice_operation=True)
