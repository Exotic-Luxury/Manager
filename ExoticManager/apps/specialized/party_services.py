from datetime import date
from decimal import Decimal
from typing import Any, TypedDict
from uuid import UUID

from django.db import transaction
from django.db.models import Sum
from rest_framework.exceptions import ValidationError

from apps.business_settings.models import BusinessSettings
from apps.businesses.access import lock_business, require_module
from apps.common.cash_services import proportional_base
from apps.common.money import checked_amount, convert_amount, quantize_amount
from apps.currencies.services import effective_rate, ensure_base_currency
from apps.employees.models import EmployeePayment
from apps.expense_claims.models import ClaimReimbursement
from apps.ledger.models import Posting, PostingLine
from apps.specialized.party_models import Party
from apps.specialized.registry import SOURCES
from apps.specialized.services import Entry, post_specialized, reverse_specialized
from apps.users.models import User


class EntryDimensions(TypedDict):
    division_id: UUID | None
    project_id: UUID | None
    description: str


def party_kind(party: Party) -> str:
    return "employee" if party._meta.label_lower == "employees.employee" else "expense_claim_payer"


def party_balance(party: Party, as_of: date | None = None) -> dict[str, Decimal]:
    rows = PostingLine.objects.filter(
        business=party.business,
        posting__is_finalized=True,
        account=party.control_account,
        specialized_dimensions__kind=party_kind(party),
        specialized_dimensions__object_id=party.pk,
    )
    if as_of:
        rows = rows.filter(posting__effective_date__lte=as_of)
    base = rows.aggregate(
        credit=Sum("credit_base", default=Decimal(0)), debit=Sum("debit_base", default=Decimal(0))
    )
    amount = rows.filter(currency=party.currency).aggregate(
        credit=Sum("credit", default=Decimal(0)), debit=Sum("debit", default=Decimal(0))
    )
    return {
        "outstanding": amount["credit"] - amount["debit"],
        "outstanding_base": base["credit"] - base["debit"],
    }


def party_entry(
    party: Party,
    *,
    credit: Decimal = Decimal(0),
    debit: Decimal = Decimal(0),
    division_id: Any = None,
    project_id: Any = None,
    description: str = "",
) -> Entry:
    return Entry(
        party.control_account_id,
        debit=debit,
        credit=credit,
        dimension_kind=party_kind(party),
        dimension_id=party.pk,
        currency_id=party.currency_id,
        division_id=division_id or party.division_id,
        project_id=project_id,
        description=description,
    )


def validate_party(party: Party, actor: User) -> None:
    party.refresh_from_db()
    if not party.is_active or not party.currency.is_active or not party.control_account.is_active:
        raise ValidationError("El tercero, la moneda y la cuenta de control deben estar activos.")
    require_module(
        actor, party.business, "employees" if party_kind(party) == "employee" else "expense_claims"
    )


@transaction.atomic
def settle(document: EmployeePayment | ClaimReimbursement, actor: User, kind: str) -> Posting:
    business = lock_business(actor, document.business, SOURCES[kind][0])
    party = document.employee if isinstance(document, EmployeePayment) else document.payer
    validate_party(party, actor)
    require_module(actor, business, "bank_and_cash_accounts")
    bank = document.bank_account
    bank.refresh_from_db()
    if not bank.is_active or bank.currency_id != party.currency_id:
        raise ValidationError("El banco debe estar activo y utilizar la moneda del tercero.")
    amount = checked_amount(document.amount, party.currency.currency.decimal_places)
    base = ensure_base_currency(business)
    balance = party_balance(party, document.document_date)
    historical = proportional_base(
        amount, balance["outstanding"], balance["outstanding_base"], base.currency.decimal_places
    )
    rate, _ = effective_rate(party.currency, document.document_date)
    converted = convert_amount(amount, rate, base.currency.decimal_places)
    entries = [
        party_entry(party, debit=amount),
        Entry(bank.account_id, credit=amount, currency_id=party.currency_id),
    ]
    difference = historical - converted
    if difference:
        settings = BusinessSettings.objects.get(business=business)
        if not settings.exchange_difference_account_id:
            raise ValidationError("Configure la cuenta de diferencias cambiarias.")
        entries.extend(
            [
                Entry(
                    party.control_account_id,
                    debit=max(difference, Decimal(0)),
                    credit=max(-difference, Decimal(0)),
                    division_id=party.division_id,
                    dimension_kind=party_kind(party),
                    dimension_id=party.pk,
                ),
                Entry(
                    settings.exchange_difference_account_id,
                    debit=max(-difference, Decimal(0)),
                    credit=max(difference, Decimal(0)),
                ),
            ]
        )
    return post_specialized(document, actor, kind, entries)


def reverse_party_document(document, actor: User, kind: str, effective_date: date, reason: str) -> Posting:
    party = getattr(document, "employee", None) or document.payer
    lock_business(actor, document.business, SOURCES[kind][0])
    if (
        kind in {"payslip", "expense_claim"}
        and party_balance(party, effective_date)["outstanding"] < document.net_amount
    ):
        raise ValidationError("Revierta primero los pagos que aplicaron al saldo.")
    return reverse_specialized(document, actor, kind, effective_date, reason)


def adjust_rounding(business, currency, effective_date, entries: list[Entry], party: Party) -> None:
    base = ensure_base_currency(business)
    if currency.pk == base.pk:
        return
    rate, _ = effective_rate(currency, effective_date)
    precision = base.currency.decimal_places
    difference = sum(
        (
            quantize_amount(r.debit * rate, precision) - quantize_amount(r.credit * rate, precision)
            for r in entries
        ),
        Decimal(0),
    )
    if difference:
        entries.append(
            Entry(
                party.control_account_id,
                debit=max(-difference, Decimal(0)),
                credit=max(difference, Decimal(0)),
                division_id=party.division_id,
                dimension_kind=party_kind(party),
                dimension_id=party.pk,
            )
        )
