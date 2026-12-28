from datetime import date
from decimal import Decimal
from uuid import uuid5

from django.db import transaction
from django.db.models import Sum
from rest_framework.exceptions import ValidationError

from apps.businesses.access import lock_business, require_module
from apps.common.cash_services import proportional_base
from apps.common.money import checked_amount, convert_amount
from apps.credit_notes.models import CreditNote
from apps.currencies.services import effective_rate, ensure_base_currency
from apps.ledger.models import AccountKind, AccountRole, Posting, PostingLine
from apps.reports.selectors import as_of
from apps.sales_invoices.models import SalesInvoice
from apps.specialized.services import Entry, post_specialized
from apps.users.models import User
from apps.withholding_tax_receipts.models import WithholdingTaxReceipt


def available(document: WithholdingTaxReceipt, cutoff: date) -> tuple[Decimal, Decimal]:
    business = document.business
    filters = {
        "business": business,
        "party": document.customer,
        "currency": document.currency,
        "withholding_account": document.receivable_account,
    }
    invoices = as_of(SalesInvoice.objects.filter(**filters), cutoff)
    notes = as_of(CreditNote.objects.filter(**filters), cutoff)
    issued = (
        invoices.aggregate(total=Sum("withholding_total", default=Decimal(0)))["total"]
        - notes.aggregate(total=Sum("withholding_total", default=Decimal(0)))["total"]
    )
    sources = list(invoices.values_list("source_id", flat=True)) + list(
        notes.values_list("source_id", flat=True)
    )
    withholding_keys = [
        uuid5(pk, "withholding")
        for pk in list(invoices.values_list("pk", flat=True)) + list(notes.values_list("pk", flat=True))
    ]
    rows = PostingLine.objects.filter(
        business=business,
        posting__source_id__in=sources,
        source_line_id__in=withholding_keys,
        posting__is_finalized=True,
        posting__reversal_of__isnull=True,
        account=document.receivable_account,
    )
    base = rows.aggregate(
        debit=Sum("debit_base", default=Decimal(0)), credit=Sum("credit_base", default=Decimal(0))
    )
    confirmed = as_of(
        WithholdingTaxReceipt.objects.filter(
            business=business,
            customer=document.customer,
            currency=document.currency,
            receivable_account=document.receivable_account,
        ),
        cutoff,
    )
    used = confirmed.aggregate(total=Sum("amount", default=Decimal(0)))["total"]
    confirmed_rows = PostingLine.objects.filter(
        business=business,
        posting__source_id__in=confirmed.values("source_id"),
        posting__reversal_of__isnull=True,
        account=document.receivable_account,
    )
    used_base = confirmed_rows.aggregate(
        debit=Sum("debit_base", default=Decimal(0)), credit=Sum("credit_base", default=Decimal(0))
    )
    return issued - used, base["debit"] - base["credit"] - (used_base["credit"] - used_base["debit"])


@transaction.atomic
def post_receipt(document: WithholdingTaxReceipt, actor: User, kind: str) -> Posting:
    business = lock_business(actor, document.business, "withholding_tax_receipts")
    require_module(actor, business, "customers")
    if document.currency_id != (document.customer.currency_id or ensure_base_currency(business).pk):
        raise ValidationError("Seleccione la moneda del cliente.")
    for account in (document.receivable_account, document.recognized_account):
        if (
            not account.is_active
            or account.group.kind != AccountKind.ASSET
            or account.role not in (AccountRole.GENERAL, AccountRole.TAX)
        ):
            raise ValidationError("Seleccione cuentas de activo vigentes para las retenciones.")
    if document.receivable_account_id == document.recognized_account_id:
        raise ValidationError("Las cuentas de retención pendiente y reconocida deben ser distintas.")
    amount = checked_amount(document.amount, document.currency.currency.decimal_places)
    base = ensure_base_currency(business)
    pending, pending_base = available(document, document.document_date)
    historical = proportional_base(amount, pending, pending_base, base.currency.decimal_places)
    rate, _ = effective_rate(document.currency, document.document_date)
    converted = convert_amount(amount, rate, base.currency.decimal_places)
    entries = [
        Entry(document.receivable_account_id, credit=amount, currency_id=document.currency_id),
        Entry(document.recognized_account_id, debit=amount, currency_id=document.currency_id),
    ]
    difference = historical - converted
    if difference:
        entries.extend(
            [
                Entry(
                    document.receivable_account_id,
                    debit=max(-difference, Decimal(0)),
                    credit=max(difference, Decimal(0)),
                ),
                Entry(
                    document.recognized_account_id,
                    debit=max(difference, Decimal(0)),
                    credit=max(-difference, Decimal(0)),
                ),
            ]
        )
    return post_specialized(document, actor, kind, entries)
