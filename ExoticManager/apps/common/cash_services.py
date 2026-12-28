from decimal import Decimal, localcontext
from typing import Any
from uuid import UUID, uuid5

from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.business_settings.models import BusinessSettings
from apps.businesses.access import lock_business, require_module
from apps.businesses.models import Business
from apps.common.catalog import validate_instance
from apps.common.document_models import DocumentStatus
from apps.common.document_services import (
    ZERO,
    DocumentSpec,
    active_applications,
    amount_sum,
    capture_related,
    change,
    finalize,
    get_control,
    get_document,
    invoice_balance,
    ledger_line,
    publish_related,
    require_draft,
    snapshot,
    validate_header,
)
from apps.common.money import checked_amount, convert_amount, quantize_amount
from apps.currencies.services import effective_rate, ensure_base_currency
from apps.ledger.models import AccountKind, AccountRole
from apps.ledger.services import LineInput
from apps.payments.models import Payment, PaymentAllocation, PaymentLine
from apps.receipts.models import Receipt, ReceiptAllocation, ReceiptLine
from apps.users.models import User

PAYMENT = DocumentSpec("payments", "payment", Payment, PaymentLine, allocation_model=PaymentAllocation)
RECEIPT = DocumentSpec(
    "receipts", "receipt", Receipt, ReceiptLine, sale=True, allocation_model=ReceiptAllocation
)


def proportional_base(
    amount: Decimal, remaining: Decimal, remaining_base: Decimal, precision: int
) -> Decimal:
    if amount <= ZERO or amount > remaining:
        raise ValidationError("El importe supera el saldo pendiente.")
    if amount == remaining:
        return remaining_base
    with localcontext() as ctx:
        ctx.prec = 64
        result = quantize_amount(remaining_base * amount / remaining, precision)
    if result <= ZERO or result >= remaining_base:
        raise ValidationError("El importe parcial no permite distribuir el saldo en moneda base.")
    return result


def validate_origin(document: Any, actor: User) -> None:
    validate_header(document, party_required=False, match_party_currency=False)
    if bool(document.bank_account_id) == bool(document.advance_from_id):
        raise ValidationError("Seleccione un banco o un anticipo como origen.")
    if document.bank_account_id:
        require_module(actor, document.business, "bank_and_cash_accounts")
        bank = document.bank_account
        bank.refresh_from_db()
        if (
            bank.business_id != document.business_id
            or not bank.is_active
            or bank.currency_id != document.currency_id
        ):
            raise ValidationError("El banco debe estar activo y usar la moneda del movimiento.")
    else:
        parent = document.advance_from
        parent.refresh_from_db()
        if (
            parent.pk == document.pk
            or parent.status != DocumentStatus.POSTED
            or parent.business_id != document.business_id
            or parent.party_id != document.party_id
            or not document.party_id
            or parent.currency_id != document.currency_id
            or parent.document_date > document.document_date
            or parent.advance_amount <= ZERO
        ):
            raise ValidationError("Seleccione un anticipo contabilizado del mismo tercero y moneda.")


def validate_cash_line(document: Any, line: Any) -> None:
    account = line.account
    account.refresh_from_db()
    if (
        not account.is_active
        or account.business_id != document.business_id
        or account.role not in (AccountRole.GENERAL, AccountRole.TAX)
    ):
        raise ValidationError(
            "La línea directa requiere una cuenta activa de gasto, ingreso, activo, pasivo o impuesto."
        )
    if account.group.kind not in (
        AccountKind.INCOME,
        AccountKind.EXPENSE,
        AccountKind.ASSET,
        AccountKind.LIABILITY,
        AccountKind.EQUITY,
    ):
        raise ValidationError("Cuenta directa inválida.")
    checked_amount(line.amount, document.currency.currency.decimal_places)
    validate_instance(line)


def validate_allocation(document: Any, row: Any, spec: DocumentSpec, actor: User) -> None:
    require_module(actor, document.business, "sales_invoices" if spec.sale else "purchase_invoices")
    invoice = row.invoice
    invoice.refresh_from_db()
    if (
        invoice.business_id != document.business_id
        or invoice.status != DocumentStatus.POSTED
        or invoice.party_id != document.party_id
        or not document.party_id
        or invoice.document_date > document.document_date
    ):
        raise ValidationError(
            "Cada asignación debe corresponder a una factura contabilizada del mismo tercero y fecha anterior."
        )
    checked_amount(row.amount, document.currency.currency.decimal_places)
    checked_amount(row.invoice_amount, invoice.currency.currency.decimal_places)
    if invoice.currency_id == document.currency_id and row.amount != row.invoice_amount:
        raise ValidationError("Los importes de una asignación en la misma moneda deben coincidir.")
    validate_instance(row)


def refresh_cash(
    document: Any, spec: DocumentSpec, actor: User, *, posting: bool
) -> tuple[list[Any], list[Any]]:
    validate_origin(document, actor)
    lines = list(document.lines.all())
    allocations = list(document.allocations.all())
    for line in lines:
        validate_cash_line(document, line)
    for row in allocations:
        validate_allocation(document, row, spec, actor)
    if document.advance_amount:
        if not document.party_id:
            raise ValidationError("Un anticipo requiere seleccionar el tercero.")
        checked_amount(document.advance_amount, document.currency.currency.decimal_places)
    if document.advance_from_id and (document.advance_amount or lines or not allocations):
        raise ValidationError("La aplicación de anticipo admite únicamente asignaciones a facturas.")
    document.total = amount_sum(
        [document.advance_amount, *(line.amount for line in lines), *(row.amount for row in allocations)]
    )
    if posting and document.total <= ZERO:
        raise ValidationError("El documento de tesorería necesita un importe positivo.")
    checked_amount(document.total, document.currency.currency.decimal_places)
    return lines, allocations


@transaction.atomic
def save_cash(
    *,
    spec: DocumentSpec,
    business: Business,
    actor: User,
    data: dict[str, Any],
    key: UUID | None = None,
    version: int = 1,
) -> Any:
    business = lock_business(actor, business, spec.resource)
    return save_locked_cash(spec=spec, business=business, actor=actor, data=data, key=key, version=version)


def save_locked_cash(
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
    input_allocations = fields.pop("allocations", None)
    for name, value in fields.items():
        setattr(document, name, value)
    validate_origin(document, actor)
    validate_instance(document)
    if not creating:
        document.version += 1
    document.save()
    if input_lines is not None:
        from apps.custom_fields.extended_values import restore_line_fields, snapshot_line_fields
        preserved = snapshot_line_fields(document, input_lines)
        document.lines.all().delete()
        for position, payload in enumerate(input_lines, 1):
            values = dict(payload)
            source_id = values.pop("line_id", None)
            line = spec.line_model(business=business, document=document, position=position, **values)
            validate_cash_line(document, line)
            line.save()
            restore_line_fields(line, source_id, preserved)
    if input_allocations is not None:
        document.allocations.all().delete()
        assert spec.allocation_model is not None
        for payload in input_allocations:
            row = spec.allocation_model(business=business, document=document, **payload)
            validate_allocation(document, row, spec, actor)
            row.save()
    refresh_cash(document, spec, actor, posting=False)
    validate_instance(document)
    document.save()
    change(document, spec, actor, "created" if creating else "updated", before)
    return document


def cash_posting_lines(
    document: Any, spec: DocumentSpec, lines: list[Any], allocations: list[Any]
) -> list[LineInput]:
    base = ensure_base_currency(document.business)
    base_precision = base.currency.decimal_places
    entries: list[LineInput] = []
    debit_base = ZERO
    credit_base = ZERO

    def append(
        key: UUID,
        account_id: UUID,
        currency_id: UUID,
        amount: Decimal,
        debit: bool,
        rate: Decimal,
        description: str,
        project_id: UUID | None = None,
    ) -> None:
        nonlocal debit_base, credit_base
        if not amount:
            return
        entry = ledger_line(
            document=document,
            key=key,
            account_id=account_id,
            currency_id=currency_id,
            amount=amount,
            debit=debit,
            position=len(entries) + 1,
            description=description,
            project_id=project_id,
        )
        converted = convert_amount(amount, rate, base_precision)
        if debit:
            debit_base += converted
        else:
            credit_base += converted
        entries.append(entry)

    if document.advance_from_id:
        original = document.advance_from
        used, used_base = active_applications(original)
        document.applied_base = proportional_base(
            document.total, original.advance_amount - used, original.advance_base - used_base, base_precision
        )
        document.total_base = document.applied_base
        document.control_account = original.control_account
        document.exchange_rate = original.exchange_rate
        append(
            document.pk,
            original.control_account_id,
            base.pk,
            document.applied_base,
            spec.sale,
            Decimal(1),
            "Aplicación de anticipo",
        )
    else:
        rate, _ = effective_rate(document.currency, document.document_date)
        document.exchange_rate = rate
        document.total_base = convert_amount(document.total, rate, base_precision)
        append(
            document.pk,
            document.bank_account.account_id,
            document.currency_id,
            document.total,
            spec.sale,
            rate,
            "Ingreso a banco o caja" if spec.sale else "Salida de banco o caja",
        )
        for line in lines:
            append(
                line.pk,
                line.account_id,
                document.currency_id,
                line.amount,
                not spec.sale,
                rate,
                line.description,
                line.project_id,
            )
        if document.advance_amount:
            document.control_account = get_control(document, sale=spec.sale)
            document.advance_base = convert_amount(document.advance_amount, rate, base_precision)
            append(
                uuid5(document.pk, "advance"),
                document.control_account_id,
                base.pk,
                document.advance_base,
                not spec.sale,
                Decimal(1),
                "Anticipo del tercero",
            )
    for row in allocations:
        invoice = row.invoice
        remaining, remaining_base = invoice_balance(invoice)
        row.base_amount = proportional_base(row.invoice_amount, remaining, remaining_base, base_precision)
        row.save(update_fields=["base_amount", "updated_at"])
        append(
            row.pk,
            invoice.control_account_id,
            base.pk,
            row.base_amount,
            not spec.sale,
            Decimal(1),
            f"Asignación a {invoice.reference}",
        )
    difference = debit_base - credit_base
    document.exchange_difference_account = None
    document.exchange_difference_base = ZERO
    if difference:
        settings = BusinessSettings.objects.get(business=document.business)
        account = settings.exchange_difference_account
        if (
            not account
            or not account.is_active
            or account.role != AccountRole.GENERAL
            or (account.group.kind not in (AccountKind.INCOME, AccountKind.EXPENSE))
        ):
            raise ValidationError("Configure la cuenta de diferencias de cambio y redondeo.")
        document.exchange_difference_account = account
        document.exchange_difference_base = -difference
        append(
            uuid5(document.pk, "exchange"),
            account.pk,
            base.pk,
            abs(difference),
            difference < ZERO,
            Decimal(1),
            "Diferencia de cambio o redondeo",
        )
    return entries


@transaction.atomic
def post_cash(*, spec: DocumentSpec, business: Business, actor: User, key: UUID, version: int) -> Any:
    business = lock_business(actor, business, spec.resource)
    document = get_document(spec, business, key, version)
    require_draft(document)
    before = snapshot(document, spec)
    lines, allocations = refresh_cash(document, spec, actor, posting=True)
    entries = cash_posting_lines(document, spec, lines, allocations)
    effects = capture_related(document, spec)
    result = finalize(document, spec, actor, entries, before)
    publish_related(effects, actor)
    return result
