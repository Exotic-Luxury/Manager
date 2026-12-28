from dataclasses import replace
from datetime import date
from decimal import Decimal, localcontext
from typing import Any
from uuid import UUID, uuid5

from django.db import transaction
from django.http import Http404
from rest_framework.exceptions import ValidationError

from apps.business_settings.models import BusinessSettings
from apps.businesses.access import lock_business, require_module
from apps.businesses.models import Business
from apps.common.cash_services import proportional_base
from apps.common.catalog import validate_instance
from apps.common.document_models import DocumentStatus
from apps.common.document_services import (
    PURCHASE_INVOICE,
    SALES_INVOICE,
    ZERO,
    DocumentSpec,
    RelatedEffect,
    available_note_credit,
    capture_related,
    change,
    finalize,
    get_document,
    invoice_balance,
    invoice_lines,
    ledger_line,
    publish_related,
    refresh_commercial,
    related_state,
    require_draft,
    snapshot,
    validate_note_link,
)
from apps.common.money import checked_amount, convert_amount, quantize_amount
from apps.credit_notes.models import CreditNoteApplication
from apps.currencies.services import effective_rate, ensure_base_currency
from apps.debit_notes.models import DebitNoteApplication
from apps.ledger.models import AccountKind, AccountRole, SourceKind
from apps.ledger.services import LineInput, check_historical_date, open_period, post_document, reverse_posting
from apps.users.models import User


def note_entries(document: Any, spec: DocumentSpec, lines: list[Any]) -> list[LineInput]:
    # Reuse the invoice tax and discount calculation and reverse its commercial legs.
    original = invoice_lines(document, spec, lines)
    if document.total <= ZERO:
        raise ValidationError("La nota debe generar un crédito de importe positivo.")
    base = ensure_base_currency(document.business)
    precision = base.currency.decimal_places
    document.applied_amount = document.applied_base = ZERO
    if document.invoice_id:
        invoice = document.invoice
        remaining, remaining_base = invoice_balance(invoice)
        document.applied_amount = min(document.total, remaining)
        if document.applied_amount:
            document.applied_base = proportional_base(
                document.applied_amount, remaining, remaining_base, precision
            )
    unallocated = document.total - document.applied_amount
    with localcontext() as context:
        context.prec = 64
        document.unallocated_base = quantize_amount(
            document.total_base * unallocated / document.total, precision
        )
        control = document.applied_base + document.unallocated_base
        difference = control - document.total_base
    if unallocated and document.unallocated_base <= ZERO:
        raise ValidationError("El saldo a favor se redondearía a cero en moneda base.")
    entries = [
        replace(entry, debit=entry.credit, credit=entry.debit)
        for entry in original
        if entry.source_line_id != document.pk
    ]
    entries.append(
        ledger_line(
            document=document,
            key=document.pk,
            account_id=document.control_account_id,
            currency_id=base.pk,
            amount=control,
            debit=not spec.sale,
            position=len(entries) + 1,
            description="Nota aplicada a cartera",
        )
    )
    document.exchange_difference_base = difference
    document.exchange_difference_account = None
    if difference:
        account = BusinessSettings.objects.get(business=document.business).exchange_difference_account
        if (
            not account
            or not account.is_active
            or account.role != AccountRole.GENERAL
            or account.group.kind not in (AccountKind.INCOME, AccountKind.EXPENSE)
        ):
            raise ValidationError("Configure la cuenta de diferencias de cambio en Preferencias de empresa.")
        document.exchange_difference_account = account
        entries.append(
            ledger_line(
                document=document,
                key=uuid5(document.pk, "note-exchange"),
                account_id=account.pk,
                currency_id=base.pk,
                amount=difference,
                debit=spec.sale,
                position=len(entries) + 1,
                description="Diferencia de cambio de la nota",
            )
        )
    return entries


@transaction.atomic
def post_note(*, spec: DocumentSpec, business: Business, actor: User, key: UUID, version: int) -> Any:
    business = lock_business(actor, business, spec.resource)
    document = get_document(spec, business, key, version)
    require_draft(document)
    before = snapshot(document, spec)
    check_historical_date(business, document.document_date)
    lines = refresh_commercial(document, spec, require_lines=True)
    validate_note_link(document, spec, actor)
    effects = capture_related(document, spec)
    entries = note_entries(document, spec, lines)
    result = finalize(document, spec, actor, entries, before)
    from apps.inventory_items.returns import apply_note_returns

    apply_note_returns(result, actor=actor, sale=spec.sale, lines=lines)
    publish_related(effects, actor)
    return result


@transaction.atomic
def apply_credit(
    *,
    spec: DocumentSpec,
    business: Business,
    actor: User,
    key: UUID,
    version: int,
    effective_date: date,
    amount: Decimal,
    settlement_amount: Decimal,
    invoice: Any = None,
    bank_account: Any = None,
    description: str = "",
) -> Any:
    business = lock_business(actor, business, spec.resource)
    note = get_document(spec, business, key, version)
    if note.status != DocumentStatus.POSTED or effective_date < note.document_date:
        raise ValidationError("Seleccione una nota contabilizada y una fecha posterior o igual a la nota.")
    if bool(invoice) == bool(bank_account):
        raise ValidationError("Seleccione una factura o una cuenta bancaria para devolver el crédito.")
    check_historical_date(business, effective_date)
    open_period(business, effective_date)
    base = ensure_base_currency(business)
    precision = base.currency.decimal_places
    checked_amount(amount, note.currency.currency.decimal_places)
    available, available_base = available_note_credit(note)
    note_base = proportional_base(amount, available, available_base, precision)
    if invoice:
        require_module(actor, business, "sales_invoices" if spec.sale else "purchase_invoices")
        invoice.refresh_from_db()
        if (
            invoice.business_id != business.pk
            or invoice.status != DocumentStatus.POSTED
            or invoice.party_id != note.party_id
            or invoice.document_date > effective_date
        ):
            raise ValidationError(
                "La factura debe pertenecer al mismo tercero y estar contabilizada en esa fecha."
            )
        currency = invoice.currency
        remaining, remaining_base = invoice_balance(invoice)
        settlement_base = proportional_base(
            settlement_amount, remaining, remaining_base, precision
        )
        destination = invoice.control_account
    else:
        require_module(actor, business, "bank_and_cash_accounts")
        bank_account.refresh_from_db()
        if bank_account.business_id != business.pk or not bank_account.is_active:
            raise ValidationError("Seleccione una cuenta bancaria activa de la empresa.")
        currency = bank_account.currency
        rate, _ = effective_rate(currency, effective_date)
        settlement_base = convert_amount(settlement_amount, rate, precision)
        destination = bank_account.account
    checked_amount(settlement_amount, currency.currency.decimal_places)
    if settlement_amount <= ZERO or (currency.pk == note.currency_id and settlement_amount != amount):
        raise ValidationError("Los importes deben ser positivos y coincidir cuando utilizan la misma moneda.")
    if destination is None or not destination.is_active or not note.control_account.is_active:
        raise ValidationError("Las cuentas de la operación deben estar activas.")
    before = snapshot(note, spec)
    effects = (
        [
            RelatedEffect(
                invoice,
                SALES_INVOICE if spec.sale else PURCHASE_INVOICE,
                related_state(invoice, SALES_INVOICE if spec.sale else PURCHASE_INVOICE),
            )
        ]
        if invoice
        else []
    )
    model = CreditNoteApplication if spec.sale else DebitNoteApplication
    application = model(
        business=business,
        note=note,
        invoice=invoice,
        bank_account=bank_account,
        effective_date=effective_date,
        amount=amount,
        note_base=note_base,
        settlement_amount=settlement_amount,
        settlement_base=settlement_base,
        description=description,
        exchange_difference_base=settlement_base - note_base,
    )
    if note.control_account_id != destination.pk or note_base != settlement_base:
        entries = [
            ledger_line(
                document=note,
                key=application.pk,
                account_id=note.control_account_id,
                currency_id=base.pk,
                amount=note_base,
                debit=spec.sale,
                position=1,
                description="Aplicación de saldo a favor",
            ),
            ledger_line(
                document=note,
                key=uuid5(application.pk, "destination"),
                account_id=destination.pk,
                currency_id=currency.pk if bank_account else base.pk,
                amount=settlement_amount if bank_account else settlement_base,
                debit=not spec.sale,
                position=2,
                description="Devolución bancaria" if bank_account else "Aplicación a factura",
            ),
        ]
        if application.exchange_difference_base:
            account = BusinessSettings.objects.get(business=business).exchange_difference_account
            if (
                not account
                or not account.is_active
                or account.role != AccountRole.GENERAL
                or account.group.kind not in (AccountKind.INCOME, AccountKind.EXPENSE)
            ):
                raise ValidationError("Configure una cuenta de diferencias de cambio para aplicar el saldo.")
            application.exchange_difference_account = account
            entries.append(
                ledger_line(
                    document=note,
                    key=uuid5(application.pk, "exchange"),
                    account_id=account.pk,
                    currency_id=base.pk,
                    amount=application.exchange_difference_base,
                    debit=spec.sale,
                    position=3,
                    description="Diferencia de cambio",
                )
            )
        posting = post_document(
            business=business,
            actor=actor,
            resource=spec.resource,
            source_kind=SourceKind.CREDIT_NOTE_APPLICATION
            if spec.sale
            else SourceKind.DEBIT_NOTE_APPLICATION,
            document_id=application.pk,
            effective_date=effective_date,
            description=description,
            lines=entries,
        )
        application.source = posting.source
    validate_instance(application)
    application.save()
    note.version += 1
    note.save(update_fields=["version", "updated_at"])
    change(note, spec, actor, "balance_changed", before)
    publish_related(effects, actor)
    return application


@transaction.atomic
def reverse_credit(
    *,
    spec: DocumentSpec,
    business: Business,
    actor: User,
    key: UUID,
    version: int,
    application_id: UUID,
    effective_date: date,
    reason: str,
) -> Any:
    business = lock_business(actor, business, spec.resource)
    note = get_document(spec, business, key, version)
    try:
        application = note.applications.select_for_update().get(pk=application_id)
    except (CreditNoteApplication.DoesNotExist, DebitNoteApplication.DoesNotExist) as exc:
        raise Http404 from exc
    if (
        note.status != DocumentStatus.POSTED
        or application.reversal_date
        or effective_date < application.effective_date
        or not reason.strip()
    ):
        raise ValidationError(
            "La aplicación debe estar vigente y el reverso requiere fecha y motivo válidos."
        )
    check_historical_date(business, effective_date)
    open_period(business, effective_date)
    before = snapshot(note, spec)
    invoice = application.invoice
    require_module(
        actor,
        business,
        ("sales_invoices" if spec.sale else "purchase_invoices") if invoice else "bank_and_cash_accounts",
    )
    effects = (
        [
            RelatedEffect(
                invoice,
                SALES_INVOICE if spec.sale else PURCHASE_INVOICE,
                related_state(invoice, SALES_INVOICE if spec.sale else PURCHASE_INVOICE),
            )
        ]
        if invoice
        else []
    )
    if application.source_id:
        reverse_posting(
            business=business,
            actor=actor,
            resource=spec.resource,
            source=application.source,
            effective_date=effective_date,
            description=reason,
        )
    application.reversal_date = effective_date
    application.reversal_reason = reason
    application.save(update_fields=["reversal_date", "reversal_reason", "updated_at"])
    note.version += 1
    note.save(update_fields=["version", "updated_at"])
    change(note, spec, actor, "balance_changed", before)
    publish_related(effects, actor)
    return application
