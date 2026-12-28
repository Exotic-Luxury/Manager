from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, localcontext
from typing import Any
from uuid import UUID, uuid5

from django.db import models, transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.audit.services import model_snapshot, record_change
from apps.business_settings.models import BusinessSettings
from apps.businesses.access import lock_business, require_module
from apps.businesses.models import Business
from apps.common.catalog import get_locked_record, validate_instance
from apps.common.document_models import DocumentStatus
from apps.common.money import checked_amount, convert_amount, quantize_amount
from apps.credit_notes.models import CreditNote, CreditNoteLine
from apps.currencies.services import effective_rate, ensure_base_currency
from apps.debit_notes.models import DebitNote, DebitNoteLine
from apps.ledger.models import AccountKind, AccountRole, SequenceKind, SourceKind
from apps.ledger.services import LineInput, next_reference, post_document, reverse_posting
from apps.legacy_import.context import migration_business
from apps.purchase_invoices.models import PurchaseInvoice, PurchaseInvoiceLine
from apps.purchase_orders.models import PurchaseOrder, PurchaseOrderLine
from apps.purchase_quotes.models import PurchaseQuote, PurchaseQuoteLine
from apps.sales_invoices.models import SalesInvoice, SalesInvoiceLine
from apps.sales_orders.models import SalesOrder, SalesOrderLine
from apps.sales_quotes.models import SalesQuote, SalesQuoteLine
from apps.users.models import User

ZERO = Decimal(0)


@dataclass(frozen=True)
class DocumentSpec:
    resource: str
    kind: str
    model: type[models.Model]
    line_model: type[models.Model]
    sale: bool = False
    order: bool = False
    allocation_model: type[models.Model] | None = None
    quote: bool = False
    note: bool = False


PURCHASE_ORDER = DocumentSpec(
    "purchase_orders", "purchase_order", PurchaseOrder, PurchaseOrderLine, order=True
)
SALES_ORDER = DocumentSpec("sales_orders", "sales_order", SalesOrder, SalesOrderLine, sale=True, order=True)
PURCHASE_QUOTE = DocumentSpec("purchase_quotes", "purchase_quote", PurchaseQuote, PurchaseQuoteLine, order=True, quote=True)
SALES_QUOTE = DocumentSpec("sales_quotes", "sales_quote", SalesQuote, SalesQuoteLine, sale=True, order=True, quote=True)
PURCHASE_INVOICE = DocumentSpec("purchase_invoices", "purchase_invoice", PurchaseInvoice, PurchaseInvoiceLine)
SALES_INVOICE = DocumentSpec("sales_invoices", "sales_invoice", SalesInvoice, SalesInvoiceLine, sale=True)
CREDIT_NOTE = DocumentSpec("credit_notes", "credit_note", CreditNote, CreditNoteLine, sale=True, note=True)
DEBIT_NOTE = DocumentSpec("debit_notes", "debit_note", DebitNote, DebitNoteLine, note=True)


def amount_sum(values: Any) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 64
        return sum(values, ZERO)


def snapshot(document: Any, spec: DocumentSpec) -> dict[str, Any]:
    data = {**model_snapshot(document), "lines": [model_snapshot(line) for line in document.lines.all()]}
    if spec == PURCHASE_INVOICE:
        data["landed_costs"] = [model_snapshot(cost) for cost in document.landed_costs.all()]
    if spec.note:
        data["applications"] = [model_snapshot(row) for row in document.applications.all()]
    if spec.allocation_model is not None:
        data["allocations"] = [model_snapshot(row) for row in document.allocations.all()]
    return data


def change(
    document: Any, spec: DocumentSpec, actor: User, action: str, before: dict[str, Any] | None
) -> None:
    record_change(
        business=document.business,
        actor=actor,
        resource=spec.resource,
        object_id=document.pk,
        version=document.version,
        action=action,
        before=before,
        after=None if action == "deleted" else snapshot(document, spec),
        event_type=f"{spec.kind}_status_changed"
        if spec.order and action == "issued"
        else f"{spec.kind}_{action}",
        event_data={
            "id": str(document.pk),
            "reference": document.reference,
            "status": document.status,
            "total_amount": format(document.total, "f"),
            "currency_code": document.currency.currency_id if document.currency_id else None,
            "document_date": document.document_date.isoformat() if document.document_date else None,
        },
    )


def require_draft(document: Any) -> None:
    if document.status != DocumentStatus.DRAFT:
        raise ValidationError("Solo se pueden modificar borradores.")


def get_document(spec: DocumentSpec, business: Business, key: UUID, version: int) -> Any:
    return get_locked_record(spec.model, business, key, version)  # type: ignore[type-var]


def party_snapshot(document: Any, *, required: bool) -> None:
    party = document.party
    if party is None:
        if required:
            raise ValidationError("Seleccione un tercero.")
        document.party_name = document.party_tax_identifier = document.billing_address = ""
        return
    party.refresh_from_db()
    if party.business_id != document.business_id or not party.is_active:
        raise ValidationError("El tercero está inactivo o pertenece a otra empresa.")
    document.party_name = party.name
    document.party_tax_identifier = party.tax_identifier
    document.billing_address = party.billing_address


def validate_header(document: Any, *, party_required: bool, match_party_currency: bool = True) -> None:
    party_snapshot(document, required=party_required)
    if not document.document_date or not document.currency_id:
        raise ValidationError("Seleccione fecha y moneda.")
    document.currency.refresh_from_db()
    if document.currency.business_id != document.business_id or not document.currency.is_active:
        raise ValidationError("La moneda no está habilitada para esta empresa.")
    if (
        match_party_currency
        and document.party
        and document.party.currency_id
        and document.party.currency_id != document.currency_id
    ):
        raise ValidationError("La moneda debe corresponder a la configurada para el tercero.")
    if document.division and (
        document.division.business_id != document.business_id or not document.division.is_active
    ):
        raise ValidationError("División inactiva o ajena a la empresa.")


def calculate_line(line: Any, document: Any, spec: DocumentSpec) -> None:
    from apps.taxes.services import calculate_tax

    if line.project_id and (line.project.business_id != document.business_id or not line.project.is_active):
        raise ValidationError("Proyecto inactivo o ajeno a la empresa.")
    if spec.note:
        if line.inventory_item_id:
            source = line.return_invoice_line
            if source is None or not document.invoice_id or source.document_id != document.invoice_id or source.inventory_item_id != line.inventory_item_id:
                raise ValidationError("Seleccione la línea de inventario de la factura original para la devolución.")
            if line.account_id and line.account_id != source.account_id:
                raise ValidationError("La devolución debe utilizar la cuenta de la línea de factura original.")
            line.account = source.account
        elif line.return_invoice_line_id:
            raise ValidationError("La línea original de inventario requiere un artículo de devolución.")
    item = line.inventory_item or line.non_inventory_item
    if line.inventory_item_id and line.non_inventory_item_id:
        raise ValidationError("Seleccione un solo tipo de producto.")
    if item:
        item.refresh_from_db()
        if item.business_id != document.business_id or not item.is_active:
            raise ValidationError("Producto inactivo o ajeno a la empresa.")
        line.item_code = item.item_code if line.inventory_item_id else item.code
        if not line.description:
            line.description = item.name
        if not spec.order and not line.account_id:
            line.account = (
                item.sales_account
                if spec.sale
                else (item.inventory_account if line.inventory_item_id else item.purchase_account)
            )
        if not line.tax_code_id and item.tax_code_id:
            line.tax_code = item.tax_code
    elif not line.description:
        raise ValidationError("Cada línea requiere un producto o descripción.")
    if not spec.order:
        if not line.account_id:
            raise ValidationError("Cada línea de factura requiere cuenta contable.")
        line.account.refresh_from_db()
        allowed_kinds = (AccountKind.INCOME,) if spec.sale else (AccountKind.ASSET, AccountKind.EXPENSE)
        if (
            not line.account.is_active
            or line.account.business_id != document.business_id
            or (
                line.account.group.kind not in allowed_kinds
                or line.account.role not in ((AccountRole.GENERAL,) if spec.note and (spec.sale or not line.inventory_item_id) else (AccountRole.GENERAL, AccountRole.INVENTORY))
            )
        ):
            raise ValidationError("Cuenta de línea incompatible con el tipo de factura.")
    precision = document.currency.currency.decimal_places
    with localcontext() as ctx:
        ctx.prec = 64
        if line.quantity <= 0 or line.unit_price < 0 or not ZERO <= line.discount_percent <= 100:
            raise ValidationError("Cantidad, precio o descuento inválidos.")
        if line.discount_percent and line.discount_amount:
            raise ValidationError("Seleccione descuento porcentual o por importe.")
        raw = quantize_amount(line.quantity * line.unit_price, precision)
        discount = (
            quantize_amount(raw * line.discount_percent / 100, precision)
            if line.discount_percent
            else checked_amount(line.discount_amount, precision)
        )
        amount = checked_amount(raw - discount, precision)
    line.tax_rate = None
    line.tax_detail = {}
    if line.tax_code_id:
        result = calculate_tax(
            business=document.business,
            tax_code=line.tax_code,
            currency=document.currency,
            effective_date=document.document_date,
            amount=amount,
            amount_includes_tax=document.amount_includes_tax,
        )
        line.tax_rate_id = UUID(result["rate_id"])
        line.tax_detail = result
        line.subtotal = Decimal(result["base_amount"])
        line.tax_total = Decimal(result["tax_amount"])
        line.total = Decimal(result["total_amount"])
    else:
        line.subtotal, line.tax_total, line.total = amount, ZERO, amount
    validate_instance(line)


def refresh_commercial(
    document: Any, spec: DocumentSpec, *, require_lines: bool, prepared_lines: list[Any] | None = None
) -> list[Any]:
    validate_header(document, party_required=True)
    if spec.order and document.expected_date and document.expected_date < document.document_date:
        raise ValidationError("La fecha de vigencia o entrega no puede preceder a la emisión.")
    if not spec.order and not spec.note:
        if document.due_date is None:
            try:
                document.due_date = document.document_date + timedelta(days=document.party.payment_terms_days)
            except OverflowError as exc:
                raise ValidationError("Plazo de pago fuera del rango permitido.") from exc
        if document.due_date < document.document_date:
            raise ValidationError("El vencimiento precede a la fecha de factura.")
    if prepared_lines is None:
        lines = list(document.lines.filter(landed_cost_for__isnull=True) if spec == PURCHASE_INVOICE else document.lines.all())
        for line in lines:
            calculate_line(line, document, spec)
            line.save()
    else:
        lines = prepared_lines
    if require_lines and not lines:
        raise ValidationError("Agregue al menos una línea.")
    if spec == PURCHASE_INVOICE:
        from apps.purchase_invoices.landed_costs import allocate_landed_costs
        lines.extend(allocate_landed_costs(document, lines))
    for field in ("subtotal", "tax_total", "total"):
        setattr(document, field, amount_sum(getattr(line, field) for line in lines))
    checked_amount(document.subtotal, document.currency.currency.decimal_places)
    precision = document.currency.currency.decimal_places
    gross = checked_amount(document.total, precision)
    percentage = document.withholding_percent
    fixed = document.withholding_amount
    if not ZERO <= percentage <= 100 or fixed < ZERO or (percentage and fixed):
        raise ValidationError("Defina una retención fija o porcentual válida.")
    with localcontext() as ctx:
        ctx.prec = 64
        document.withholding_total = (
            quantize_amount(gross * percentage / 100, precision)
            if percentage
            else checked_amount(fixed, precision)
        )
    document.total = checked_amount(gross - document.withholding_total, precision)
    if document.withholding_total and not spec.order:
        account = document.withholding_account
        if (
            not account
            or not account.is_active
            or account.business_id != document.business_id
            or account.role != AccountRole.TAX
        ):
            raise ValidationError("Seleccione una cuenta de retención de impuestos activa.")
    return lines


@transaction.atomic
def save_commercial(
    *,
    spec: DocumentSpec,
    business: Business,
    actor: User,
    data: dict[str, Any],
    key: UUID | None = None,
    version: int = 1,
) -> Any:
    business = lock_business(actor, business, spec.resource)
    return save_locked_commercial(spec=spec, business=business, actor=actor, data=data, key=key, version=version)


def save_locked_commercial(
    *,
    spec: DocumentSpec,
    business: Business,
    actor: User,
    data: dict[str, Any],
    key: UUID | None = None,
    version: int = 1,
) -> Any:
    """Save a draft within the caller's locked company transaction."""
    creating = key is None
    document: Any = (
        spec.model(business=business) if key is None else get_document(spec, business, key, version)
    )
    require_draft(document)
    before = None if creating else snapshot(document, spec)
    fields = dict(data)
    input_lines = fields.pop("lines", None)
    landed_costs = fields.pop("landed_costs", None) if spec == PURCHASE_INVOICE else None
    for name, value in fields.items():
        setattr(document, name, value)
    validate_header(document, party_required=True)
    validate_quote_link(document, spec, actor)
    if spec.note:
        validate_note_link(document, spec, actor)
    if spec in (PURCHASE_INVOICE, SALES_INVOICE) and getattr(document, order_field(spec) + "_id"):
        require_module(actor, business, order_field(spec) + "s")
    validate_instance(document)
    if not creating:
        document.version += 1
    document.save()
    prepared_lines = None
    if input_lines is not None:
        prepared_lines = []
        from apps.custom_fields.extended_values import restore_line_fields, snapshot_line_fields
        preserved = snapshot_line_fields(document, input_lines)
        document.lines.all().delete()
        for position, payload in enumerate(input_lines, 1):
            values = dict(payload)
            source_id = values.pop("line_id", None)
            line = spec.line_model(business=business, document=document, position=position, **values)
            calculate_line(line, document, spec)
            line.save()
            restore_line_fields(line, source_id, preserved)
            prepared_lines.append(line)
    if landed_costs is not None:
        from apps.purchase_invoices.landed_costs import replace_landed_costs
        replace_landed_costs(document, landed_costs)
    lines = refresh_commercial(document, spec, require_lines=False, prepared_lines=prepared_lines)
    if spec in (PURCHASE_INVOICE, SALES_INVOICE):
        validate_order_link(document, spec, lines, posting=False)
    validate_instance(document)
    document.save()
    if creating:
        from apps.custom_fields.extended_values import copy_converted_document
        copy_converted_document(document)
    change(document, spec, actor, "created" if creating else "updated", before)
    return document


def order_field(spec: DocumentSpec) -> str:
    return "sales_order" if spec.sale else "purchase_order"


def order_billed_quantity(line_id: UUID, *, sale: bool = False) -> Decimal:
    model = SalesInvoiceLine if sale else PurchaseInvoiceLine
    field = "sales_order_line_id" if sale else "purchase_order_line_id"
    return model.objects.filter(
        **{field: line_id}, document__status=DocumentStatus.POSTED
    ).aggregate(total=Sum("quantity", default=ZERO))["total"]


def validate_quote_link(document: Any, spec: DocumentSpec, actor: User) -> None:
    if spec.note or spec.quote or not document.quote_id:
        return
    require_module(actor, document.business, "sales_quotes" if spec.sale else "purchase_quotes")
    quote = document.quote
    quote.refresh_from_db()
    if (
        quote.business_id != document.business_id
        or quote.status != DocumentStatus.ISSUED
        or quote.party_id != document.party_id
        or quote.currency_id != document.currency_id
        or quote.document_date > document.document_date
        or (quote.expected_date and quote.expected_date < document.document_date)
    ):
        raise ValidationError("La cotización debe estar emitida, vigente y corresponder al tercero y moneda.")


def validate_note_link(document: Any, spec: DocumentSpec, actor: User) -> None:
    if not document.invoice_id:
        return
    require_module(actor, document.business, "sales_invoices" if spec.sale else "purchase_invoices")
    invoice = document.invoice
    invoice.refresh_from_db()
    if (invoice.status != DocumentStatus.POSTED or invoice.business_id != document.business_id
        or invoice.party_id != document.party_id or invoice.currency_id != document.currency_id
        or invoice.document_date > document.document_date):
        raise ValidationError("La factura debe estar contabilizada y corresponder al tercero, moneda y fecha de la nota.")


def validate_order_link(document: Any, spec: DocumentSpec, lines: list[Any], *, posting: bool) -> None:
    field = order_field(spec)
    order = getattr(document, field)
    if order is None:
        if any(getattr(line, field + "_line_id") for line in lines):
            raise ValidationError("Vincule también la orden.")
        return
    order.refresh_from_db()
    if (
        order.business_id != document.business_id
        or order.status != DocumentStatus.ISSUED
        or order.party_id != document.party_id
        or order.currency_id != document.currency_id
        or order.document_date > document.document_date
    ):
        raise ValidationError("La orden debe estar emitida y corresponder al tercero, moneda y fecha.")
    if document.quote_id and order.quote_id and document.quote_id != order.quote_id:
        raise ValidationError("La cotización de la factura no corresponde a la orden.")
    quantities: dict[UUID, Decimal] = {}
    for line in lines:
        if spec == PURCHASE_INVOICE and line.landed_cost_for_id:
            continue
        order_line = getattr(line, field + "_line")
        if (
            not order_line
            or order_line.document_id != order.pk
            or (line.inventory_item_id, line.non_inventory_item_id)
            != (order_line.inventory_item_id, order_line.non_inventory_item_id)
        ):
            raise ValidationError("Cada línea debe corresponder al producto de una línea de la orden.")
        quantities[order_line.pk] = quantities.get(order_line.pk, ZERO) + line.quantity
        if posting and quantities[order_line.pk] + order_billed_quantity(order_line.pk, sale=spec.sale) > order_line.quantity:
            raise ValidationError("La cantidad facturada supera la cantidad pendiente de la orden.")


@transaction.atomic
def change_order(
    *, business: Business, actor: User, key: UUID, version: int,
    cancel: bool = False, spec: DocumentSpec = PURCHASE_ORDER,
) -> Any:
    business = lock_business(actor, business, spec.resource)
    order = get_document(spec, business, key, version)
    before = snapshot(order, spec)
    if cancel:
        if order.status not in (DocumentStatus.DRAFT, DocumentStatus.ISSUED):
            raise ValidationError("El documento ya está cancelado.")
        if order.invoices.filter(status=DocumentStatus.POSTED).exists():
            raise ValidationError("Revierta las facturas vinculadas antes de cancelar el documento.")
        if spec.order and not spec.quote and order.stock_documents.filter(status=DocumentStatus.POSTED).exists():
            raise ValidationError("Revierta los movimientos de inventario vinculados antes de cancelar la orden.")
        if spec.quote and order.orders.filter(status=DocumentStatus.ISSUED).exists():
            raise ValidationError("Cancele las órdenes vinculadas antes de cancelar la cotización.")
        order.status = DocumentStatus.CANCELLED
    else:
        require_draft(order)
        validate_quote_link(order, spec, actor)
        refresh_commercial(order, spec, require_lines=True)
        if migration_business.get() != business.pk:
            order.reference = order.reference or next_reference(business, SequenceKind(spec.kind))
        order.status = DocumentStatus.ISSUED
    order.version += 1
    validate_instance(order)
    order.save()
    change(order, spec, actor, "cancelled" if cancel else "issued", before)
    return order


def ledger_line(
    *,
    document: Any,
    key: UUID,
    account_id: UUID,
    currency_id: UUID,
    amount: Decimal,
    debit: bool,
    position: int,
    description: str = "",
    project_id: UUID | None = None,
) -> LineInput:
    return LineInput(
        source_line_id=key,
        account_id=account_id,
        currency_id=currency_id,
        debit=abs(amount) if debit == (amount > ZERO) else ZERO,
        credit=abs(amount) if debit != (amount > ZERO) else ZERO,
        division_id=document.division_id,
        project_id=project_id,
        description=description or document.description,
        position=position,
    )


def get_control(document: Any, *, sale: bool) -> Any:
    control = document.party.control_account if document.party_id else None
    if (
        control is None
        or control.business_id != document.business_id
        or not control.is_active
        or (control.role != (AccountRole.RECEIVABLE if sale else AccountRole.PAYABLE))
    ):
        raise ValidationError("Configure la cuenta de cartera del tercero antes de contabilizar.")
    return control


def invoice_lines(document: Any, spec: DocumentSpec, lines: list[Any]) -> list[LineInput]:
    base = ensure_base_currency(document.business)
    rate, _ = effective_rate(document.currency, document.document_date)
    base_precision = base.currency.decimal_places
    entries: list[LineInput] = []
    net_base = ZERO

    def append(key: UUID, account_id: UUID, amount: Decimal, description: str, project_id: UUID | None = None) -> None:
        nonlocal net_base
        if not amount:
            return
        converted = convert_amount(abs(amount), rate, base_precision)
        net_base += converted if amount > ZERO else -converted
        entries.append(
            ledger_line(
                document=document,
                key=key,
                account_id=account_id,
                currency_id=document.currency_id,
                amount=amount,
                debit=not spec.sale,
                position=len(entries) + 1,
                description=description,
                project_id=project_id,
            )
        )

    for line in lines:
        if line.subtotal:
            append(line.pk, line.account_id, line.subtotal, line.description, line.project_id)
        tax = line.tax_detail
        for index, component in enumerate(tax.get("components", [])):
            amount = Decimal(component["amount"])
            if amount:
                if not component["account_id"]:
                    raise ValidationError("El componente tributario requiere una cuenta.")
                append(
                    uuid5(line.pk, f"tax-{index}"), UUID(component["account_id"]), amount, component["name"]
                )
        if tax.get("reverse_charge") and line.tax_total:
            settings = BusinessSettings.objects.get(business=document.business)
            account = settings.reverse_charge_account
            if not account or not account.is_active or account.role != AccountRole.TAX:
                raise ValidationError("Configure la cuenta de contrapartida de inversión del sujeto pasivo.")
            line.tax_detail = {**tax, "reverse_charge_account_id": str(account.pk)}
            line.save(update_fields=["tax_detail", "updated_at"])
            append(uuid5(line.pk, "reverse-charge"), account.pk, -line.tax_total, "Contrapartida de impuesto")
    if document.withholding_total:
        append(
            uuid5(document.pk, "withholding"),
            document.withholding_account_id,
            -document.withholding_total,
            "Retención",
        )
    if (document.total == ZERO and net_base != ZERO) or (document.total > ZERO and net_base <= ZERO):
        raise ValidationError("El importe por cobrar o pagar no corresponde al saldo en moneda base.")
    if len(entries) < 1 or (document.total == ZERO and len(entries) < 2):
        raise ValidationError("La factura no produce movimientos contables.")
    if spec.note and document.invoice_id:
        control = document.invoice.control_account
        if not control or not control.is_active or control.role != (AccountRole.RECEIVABLE if spec.sale else AccountRole.PAYABLE):
            raise ValidationError("La cuenta de cartera de la factura debe estar activa.")
        document.control_account = control
    else:
        document.control_account = get_control(document, sale=spec.sale)
    document.total_base = checked_amount(net_base, base_precision)
    document.exchange_rate = rate
    if document.total_base:
        entries.append(
            ledger_line(
                document=document,
                key=document.pk,
                account_id=document.control_account_id,
                currency_id=base.pk,
                amount=document.total_base,
                debit=spec.sale,
                position=len(entries) + 1,
                description="Cuenta por cobrar" if spec.sale else "Cuenta por pagar",
            )
        )
    return entries


def finalize(
    document: Any, spec: DocumentSpec, actor: User, entries: list[LineInput], before: dict[str, Any]
) -> Any:
    posting = post_document(
        business=document.business,
        actor=actor,
        resource=spec.resource,
        source_kind=SourceKind(spec.kind),
        document_id=document.pk,
        effective_date=document.document_date,
        description=document.description,
        lines=entries,
    )
    document.source = posting.source
    if migration_business.get() != document.business_id:
        document.reference = document.reference or posting.reference
    document.status = DocumentStatus.POSTED
    document.posted_at = timezone.now()
    document.version += 1
    validate_instance(document)
    document.save()
    change(document, spec, actor, "posted", before)
    return document


@transaction.atomic
def post_invoice(*, spec: DocumentSpec, business: Business, actor: User, key: UUID, version: int) -> Any:
    business = lock_business(actor, business, spec.resource)
    document = get_document(spec, business, key, version)
    require_draft(document)
    before = snapshot(document, spec)
    lines = refresh_commercial(document, spec, require_lines=True)
    validate_quote_link(document, spec, actor)
    if spec in (PURCHASE_INVOICE, SALES_INVOICE):
        if getattr(document, order_field(spec) + "_id"):
            require_module(actor, business, order_field(spec) + "s")
        validate_order_link(document, spec, lines, posting=True)
    entries = invoice_lines(document, spec, lines)
    effects = capture_related(document, spec)
    result = finalize(document, spec, actor, entries, before)
    from apps.inventory_items.valuation import apply_invoice_valuation

    apply_invoice_valuation(result, sale=spec.sale, actor=actor, lines=lines)
    from apps.common.stock_services import create_invoice_stock

    create_invoice_stock(result, actor=actor, sale=spec.sale, lines=lines)
    publish_related(effects, actor)
    return result


def active_allocations(invoice: Any) -> tuple[Decimal, Decimal]:
    result = invoice.allocations.filter(document__status=DocumentStatus.POSTED).aggregate(
        amount=Sum("invoice_amount", default=ZERO), base=Sum("base_amount", default=ZERO)
    )
    notes = invoice.adjustment_notes.filter(status=DocumentStatus.POSTED).aggregate(
        amount=Sum("applied_amount", default=ZERO), base=Sum("applied_base", default=ZERO)
    )
    applications = invoice.note_applications.filter(reversal_date__isnull=True).aggregate(
        amount=Sum("settlement_amount", default=ZERO), base=Sum("settlement_base", default=ZERO))
    return amount_sum((result["amount"], notes["amount"], applications["amount"])), amount_sum((result["base"], notes["base"], applications["base"]))


def invoice_totals(invoice: Any) -> tuple[Decimal,Decimal]:
    from apps.late_payment_fees.services import fee_totals

    fee, fee_base = fee_totals(invoice)
    return invoice.total + fee, invoice.total_base + fee_base


def invoice_balance(invoice: Any) -> tuple[Decimal,Decimal]:
    total, total_base = invoice_totals(invoice)
    allocated, allocated_base = active_allocations(invoice)
    return total - allocated, total_base - allocated_base


def available_note_credit(note: Any) -> tuple[Decimal, Decimal]:
    if note.status != DocumentStatus.POSTED:
        return ZERO, ZERO
    used = note.applications.filter(reversal_date__isnull=True).aggregate(
        amount=Sum("amount", default=ZERO), base=Sum("note_base", default=ZERO))
    return note.total - note.applied_amount - used["amount"], note.unallocated_base - used["base"]


def active_applications(document: Any) -> tuple[Decimal, Decimal]:
    result = document.applications.filter(status=DocumentStatus.POSTED).aggregate(
        amount=Sum("total", default=ZERO), base=Sum("applied_base", default=ZERO)
    )
    return result["amount"], result["base"]


def related_state(document: Any, spec: DocumentSpec) -> dict[str, Any]:
    if spec.order:
        billed = [order_billed_quantity(line.pk, sale=spec.sale) for line in document.lines.all()]
        quantities = [line.quantity for line in document.lines.all()]
        state = "billed" if billed == quantities else "partial" if any(billed) else "pending"
        return {"billing_status": state, "billed_quantities": [str(q) for q in billed]}
    if spec.allocation_model is not None:
        used, used_base = active_applications(document)
        return {
            "available_advance": str(document.advance_amount - used),
            "available_advance_base": str(document.advance_base - used_base),
        }
    paid, paid_base = active_allocations(document)
    total,total_base=invoice_totals(document)
    return {
        "allocated": str(paid),
        "outstanding": str(total - paid),
        "outstanding_base": str(total_base - paid_base),
    }


@dataclass(frozen=True)
class RelatedEffect:
    record: Any
    spec: DocumentSpec
    before: dict[str, Any]


def capture_related(document: Any, spec: DocumentSpec) -> list[RelatedEffect]:
    pairs: list[tuple[Any, DocumentSpec]] = []
    if spec in (PURCHASE_INVOICE, SALES_INVOICE) and getattr(document, order_field(spec) + "_id"):
        pairs.append((getattr(document, order_field(spec)), SALES_ORDER if spec.sale else PURCHASE_ORDER))
    if spec.note and document.invoice_id:
        pairs.append((document.invoice, SALES_INVOICE if spec.sale else PURCHASE_INVOICE))
    if spec.allocation_model is not None:
        invoice_spec = SALES_INVOICE if spec.sale else PURCHASE_INVOICE
        pairs.extend((row.invoice, invoice_spec) for row in document.allocations.select_related("invoice"))
        if document.advance_from_id:
            pairs.append((document.advance_from, spec))
    return [
        RelatedEffect(item, related_spec, related_state(item, related_spec)) for item, related_spec in pairs
    ]


def publish_related(effects: list[RelatedEffect], actor: User) -> None:
    for effect in effects:
        record, spec = effect.record, effect.spec
        record.refresh_from_db()
        after = related_state(record, spec)
        if after == effect.before:
            continue
        record.version += 1
        record.save(update_fields=["version", "updated_at"])
        action = "status_changed" if spec.order else "balance_changed"
        record_change(
            business=record.business,
            actor=actor,
            resource=spec.resource,
            object_id=record.pk,
            version=record.version,
            action=action,
            before=effect.before,
            after=after,
            event_type=f"{spec.kind}_{action}",
            event_data={
                "id": str(record.pk),
                "reference": record.reference,
                "status": record.status,
                "total_amount": format(record.total, "f"),
                "currency_code": record.currency.currency_id,
                **after,
            },
        )


@transaction.atomic
def reverse_document(
    *,
    spec: DocumentSpec,
    business: Business,
    actor: User,
    key: UUID,
    version: int,
    effective_date: date,
    reason: str,
) -> Any:
    business = lock_business(actor, business, spec.resource)
    document = get_document(spec, business, key, version)
    if document.status != DocumentStatus.POSTED:
        raise ValidationError("Solo puede revertir documentos contabilizados.")
    if spec.note:
        if document.applications.filter(reversal_date__isnull=True).exists():
            raise ValidationError("Revierta primero las aplicaciones o devoluciones del saldo a favor.")
        if document.applications.filter(reversal_date__gt=effective_date).exists():
            raise ValidationError("El reverso debe ser posterior a los reversos de sus aplicaciones.")
    elif spec.allocation_model is None:
        if spec.sale and (document.late_payment_fees.filter(status="posted").exists() or document.billable_time_settlements.filter(status="posted").exists()):
            raise ValidationError("Revierta primero los recargos y liquidaciones de tiempo vinculados.")
        if (document.allocations.filter(document__status=DocumentStatus.POSTED).exists()
            or document.adjustment_notes.filter(status=DocumentStatus.POSTED).exists()
            or document.note_applications.filter(reversal_date__isnull=True).exists()):
            raise ValidationError("Revierta primero los pagos, recibos o notas vinculados a la factura.")
        if document.note_applications.filter(reversal_date__gt=effective_date).exists():
            raise ValidationError("El reverso debe ser posterior a los reversos de notas aplicadas.")
    elif document.applications.filter(status=DocumentStatus.POSTED).exists():
        raise ValidationError("Revierta primero las aplicaciones de este anticipo.")
    from apps.ledger.models import Posting

    if spec.note:
        dependent_sources = []
    elif spec.allocation_model is None:
        dependent_sources = list(document.allocations.filter(document__status=DocumentStatus.REVERSED).values_list("document__source_id", flat=True))
        dependent_sources.extend(document.adjustment_notes.filter(status=DocumentStatus.REVERSED).values_list("source_id", flat=True))
        if spec.sale:
            dependent_sources.extend(document.late_payment_fees.filter(status="reversed").values_list("source_id",flat=True))
            dependent_sources.extend(document.billable_time_settlements.filter(status="reversed").values_list("source_id",flat=True))
    else:
        dependent_sources = document.applications.filter(status=DocumentStatus.REVERSED).values_list("source_id", flat=True)
    if Posting.objects.filter(
        source_id__in=dependent_sources, reversal_of__isnull=False, effective_date__gt=effective_date
    ).exists():
        raise ValidationError("El reverso no puede preceder a la reversión de sus asignaciones.")
    before = snapshot(document, spec)
    effects = capture_related(document, spec)
    reverse_posting(
        business=business,
        actor=actor,
        resource=spec.resource,
        source=document.source,
        effective_date=effective_date,
        description=reason,
    )
    document.status = DocumentStatus.REVERSED
    document.version += 1
    document.save(update_fields=["status", "version", "updated_at"])
    if spec.note:
        from apps.inventory_items.returns import reverse_note_returns

        reverse_note_returns(document, actor=actor, sale=spec.sale, effective_date=effective_date, reason=reason)
    if spec in (PURCHASE_INVOICE, SALES_INVOICE):
        from apps.inventory_items.valuation import reverse_inventory

        reverse_inventory(document, actor=actor, field="sales_line" if spec.sale else "purchase_line",
                          effective_date=effective_date, reason=reason)
        from apps.common.stock_services import reverse_invoice_stock

        reverse_invoice_stock(document, actor=actor, sale=spec.sale, effective_date=effective_date)
    change(document, spec, actor, "reversed", before)
    publish_related(effects, actor)
    return document


@transaction.atomic
def delete_document(*, spec: DocumentSpec, business: Business, actor: User, key: UUID, version: int) -> None:
    business = lock_business(actor, business, spec.resource)
    document = get_document(spec, business, key, version)
    require_draft(document)
    before = snapshot(document, spec)
    document.version += 1
    change(document, spec, actor, "deleted", before)
    document.delete()
