from datetime import date
from decimal import Decimal

from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.billable_time.models import BillableTimeEntry, BillableTimeSettlement, SettlementMode
from apps.businesses.access import lock_business, require_module
from apps.common.money import checked_amount, convert_amount, quantize_amount
from apps.currencies.services import effective_rate, ensure_base_currency
from apps.ledger.models import AccountKind, AccountRole, Posting
from apps.specialized.services import Entry, post_specialized, reverse_specialized
from apps.users.models import User


@transaction.atomic
def post_time(document: BillableTimeEntry, actor: User, kind: str) -> Posting:
    business = lock_business(actor, document.business, "billable_time")
    require_module(actor, business, "customers")
    customer = document.customer
    if (
        not customer.is_active
        or not document.currency.is_active
        or document.currency_id != (customer.currency_id or ensure_base_currency(business).pk)
    ):
        raise ValidationError("Seleccione un cliente activo y su moneda.")
    for account, kind_value in [
        (document.accrued_account, AccountKind.ASSET),
        (document.income_account, AccountKind.INCOME),
    ]:
        if not account.is_active or account.role != AccountRole.GENERAL or account.group.kind != kind_value:
            raise ValidationError("Seleccione cuentas activas de activo e ingreso.")
    units = Decimal(document.hours) + Decimal(document.minutes) / Decimal(60)
    document.amount = checked_amount(
        quantize_amount(units * document.hourly_rate, document.currency.currency.decimal_places),
        document.currency.currency.decimal_places,
    )
    if document.amount <= 0:
        raise ValidationError("La duración y tarifa deben producir un importe positivo.")
    return post_specialized(
        document,
        actor,
        kind,
        [
            Entry(document.accrued_account_id, debit=document.amount, currency_id=document.currency_id),
            Entry(
                document.income_account_id,
                credit=document.amount,
                currency_id=document.currency_id,
                division_id=document.division_id,
                project_id=document.project_id,
            ),
        ],
    )


@transaction.atomic
def settle_time(document: BillableTimeSettlement, actor: User, kind: str) -> Posting:
    business = lock_business(actor, document.business, "billable_time")
    entry = BillableTimeEntry.objects.select_for_update().get(pk=document.entry_id, business=business)
    if (
        entry.status != "posted"
        or document.document_date < entry.document_date
        or entry.settlements.filter(status="posted").exists()
    ):
        raise ValidationError("Seleccione tiempo contabilizado, pendiente y con fecha válida.")
    if document.mode == SettlementMode.INVOICE:
        require_module(actor, business, "sales_invoices")
        invoice = document.invoice
        if (
            invoice is None
            or invoice.status != "posted"
            or entry.customer_id != invoice.party_id
            or entry.currency_id != invoice.currency_id
            or invoice.document_date is None
            or document.document_date < invoice.document_date
        ):
            raise ValidationError(
                "La factura debe estar contabilizada y corresponder al cliente, moneda y fecha."
            )
    entries = [
        Entry(entry.accrued_account_id, credit=entry.amount, currency_id=entry.currency_id),
        Entry(
            entry.income_account_id,
            debit=entry.amount,
            currency_id=entry.currency_id,
            division_id=entry.division_id,
            project_id=entry.project_id,
        ),
    ]
    base = ensure_base_currency(business)
    rate, _ = effective_rate(entry.currency, document.document_date)
    converted = convert_amount(entry.amount, rate, base.currency.decimal_places)
    delta = entry.total_base - converted
    if delta:
        entries.extend(
            [
                Entry(entry.accrued_account_id, debit=max(-delta, Decimal(0)), credit=max(delta, Decimal(0))),
                Entry(
                    entry.income_account_id,
                    debit=max(delta, Decimal(0)),
                    credit=max(-delta, Decimal(0)),
                    division_id=entry.division_id,
                    project_id=entry.project_id,
                ),
            ]
        )
    return post_specialized(document, actor, kind, entries)


@transaction.atomic
def reverse_time(
    document: BillableTimeEntry, actor: User, kind: str, effective_date: date, reason: str
) -> Posting:
    lock_business(actor, document.business, "billable_time")
    if document.settlements.filter(status="posted").exists():
        raise ValidationError("Revierta primero la facturación o baja del tiempo.")
    if document.settlements.filter(
        source__postings__reversal_of__isnull=False, source__postings__effective_date__gt=effective_date
    ).exists():
        raise ValidationError("El reverso debe ser posterior a la liquidación revertida.")
    return reverse_specialized(document, actor, kind, effective_date, reason)
