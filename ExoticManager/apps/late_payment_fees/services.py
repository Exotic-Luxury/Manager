from datetime import date
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from rest_framework.exceptions import ValidationError

from apps.businesses.access import lock_business, require_module
from apps.common.money import checked_amount
from apps.late_payment_fees.models import LatePaymentFee
from apps.ledger.models import AccountKind, AccountRole, Posting
from apps.specialized.services import Entry, post_specialized, reverse_specialized
from apps.users.models import User


def fee_totals(invoice) -> tuple[Decimal, Decimal]:
    if invoice._meta.label_lower != "sales_invoices.salesinvoice":
        return Decimal(0), Decimal(0)
    if hasattr(invoice, "_fee_amount"):
        return invoice._fee_amount, invoice._fee_base
    result = LatePaymentFee.objects.filter(invoice=invoice, status="posted").aggregate(
        amount=Sum("amount", default=Decimal(0)), base=Sum("total_base", default=Decimal(0))
    )
    return result["amount"], result["base"]


@transaction.atomic
def post_fee(document: LatePaymentFee, actor: User, kind: str) -> Posting:
    from apps.common.document_services import (
        SALES_INVOICE,
        RelatedEffect,
        invoice_balance,
        publish_related,
        related_state,
    )
    from apps.legacy_import.context import migration_business

    business = lock_business(actor, document.business, "late_payment_fees")
    require_module(actor, business, "sales_invoices", write=True)
    invoice = document.invoice
    invoice.refresh_from_db()
    if (
        invoice.status != "posted"
        or invoice.party is None
        or invoice.currency is None
        or invoice.control_account is None
        or invoice.document_date is None
        or document.document_date < invoice.document_date
    ):
        raise ValidationError("Seleccione una factura de venta contabilizada y una fecha válida.")
    if migration_business.get() != business.pk and (
        invoice.due_date is None
        or document.document_date <= invoice.due_date
        or invoice_balance(invoice)[0] <= 0
    ):
        raise ValidationError("El recargo requiere una factura vencida con saldo pendiente.")
    account = document.income_account
    if (
        not account.is_active
        or account.group.kind != AccountKind.INCOME
        or account.role != AccountRole.GENERAL
    ):
        raise ValidationError("Seleccione una cuenta general de ingreso activa.")
    amount = checked_amount(document.amount, invoice.currency.currency.decimal_places)
    if amount <= 0:
        raise ValidationError("El recargo debe ser positivo.")
    effects = [RelatedEffect(invoice, SALES_INVOICE, related_state(invoice, SALES_INVOICE))]
    posting = post_specialized(
        document,
        actor,
        kind,
        [
            Entry(invoice.control_account.pk, debit=amount, currency_id=invoice.currency_id),
            Entry(
                account.pk,
                credit=amount,
                currency_id=invoice.currency_id,
                division_id=invoice.party.division_id,
            ),
        ],
    )
    publish_related(effects, actor)
    return posting


@transaction.atomic
def reverse_fee(
    document: LatePaymentFee, actor: User, kind: str, effective_date: date, reason: str
) -> Posting:
    from apps.common.document_services import (
        SALES_INVOICE,
        RelatedEffect,
        invoice_balance,
        publish_related,
        related_state,
    )

    business = lock_business(actor, document.business, "late_payment_fees")
    require_module(actor, business, "sales_invoices", write=True)
    invoice = document.invoice
    invoice.refresh_from_db()
    if invoice_balance(invoice)[0] < document.amount or invoice_balance(invoice)[1] < document.total_base:
        raise ValidationError("Revierta primero las asignaciones aplicadas al recargo.")
    effects = [RelatedEffect(invoice, SALES_INVOICE, related_state(invoice, SALES_INVOICE))]
    posting = reverse_specialized(document, actor, kind, effective_date, reason)
    publish_related(effects, actor)
    return posting
