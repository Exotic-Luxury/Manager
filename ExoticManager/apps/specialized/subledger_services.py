from datetime import date
from decimal import Decimal
from uuid import UUID

from django.db import transaction
from django.db.models import Sum
from rest_framework.exceptions import ValidationError

from apps.business_settings.models import BusinessSettings
from apps.businesses.access import lock_business
from apps.capital_accounts.models import CapitalAccount, CapitalAllocation, CapitalTransaction
from apps.common.money import checked_amount, convert_amount
from apps.currencies.services import effective_rate, ensure_base_currency
from apps.ledger.models import AccountRole, Posting, PostingLine
from apps.special_accounts.models import SpecialAccountTransaction
from apps.specialized.party_services import EntryDimensions
from apps.specialized.registry import SOURCES
from apps.specialized.services import Entry, post_specialized
from apps.specialized.subledger_models import Side, SubledgerAccount
from apps.taxes.services import calculate_tax
from apps.users.models import User


def account_kind(account: SubledgerAccount) -> str:
    return "capital_account" if isinstance(account, CapitalAccount) else "special_account"


def balance(account: SubledgerAccount, as_of: date | None = None) -> dict[str, Decimal]:
    rows = PostingLine.objects.filter(
        business=account.business,
        posting__is_finalized=True,
        account=account.control_account,
        specialized_dimensions__kind=account_kind(account),
        specialized_dimensions__object_id=account.pk,
    )
    if as_of:
        rows = rows.filter(posting__effective_date__lte=as_of)
    base = rows.aggregate(
        debit=Sum("debit_base", default=Decimal(0)), credit=Sum("credit_base", default=Decimal(0))
    )
    native = rows.filter(currency=account.currency).aggregate(
        debit=Sum("debit", default=Decimal(0)), credit=Sum("credit", default=Decimal(0))
    )
    return {"balance": native["debit"] - native["credit"], "balance_base": base["debit"] - base["credit"]}


@transaction.atomic
def post_subledger(
    document: CapitalTransaction | SpecialAccountTransaction, actor: User, kind: str
) -> Posting:
    resource = SOURCES[kind][0]
    business = lock_business(actor, document.business, resource)
    account = document.account
    account.refresh_from_db()
    offset = document.offset_account
    if (
        not account.is_active
        or not account.currency.is_active
        or not account.control_account.is_active
        or not offset.is_active
        or offset.pk == account.control_account_id
        or offset.role not in (AccountRole.GENERAL, AccountRole.BANK_CASH, AccountRole.TAX)
    ):
        raise ValidationError("Seleccione un submayor activo y una contrapartida válida.")
    if isinstance(document, CapitalTransaction) and not document.subaccount.is_active:
        raise ValidationError("Seleccione una subcuenta activa.")
    amount = checked_amount(document.amount, account.currency.currency.decimal_places)
    sign = Decimal(1) if document.side == Side.DEBIT else Decimal(-1)
    base_amount = total = amount
    entries = []
    dimensions: EntryDimensions = {
        "division_id": document.division_id or account.division_id,
        "project_id": document.project_id,
        "description": document.description,
    }
    if isinstance(document, SpecialAccountTransaction):
        tax_code = document.tax_code or document.account.tax_code
        if tax_code:
            tax = calculate_tax(
                business=business,
                tax_code=tax_code,
                currency=account.currency,
                effective_date=document.document_date,
                amount=amount,
                amount_includes_tax=document.amount_includes_tax,
            )
            base_amount = Decimal(tax["base_amount"])
            total = Decimal(tax["total_amount"])
            for component in tax["components"]:
                value = sign * Decimal(component["amount"])
                if not value:
                    continue
                if not component["account_id"]:
                    raise ValidationError("Configure la cuenta tributaria.")
                entries.append(
                    Entry(
                        UUID(component["account_id"]),
                        debit=max(value, Decimal(0)),
                        credit=max(-value, Decimal(0)),
                        currency_id=account.currency_id,
                        **dimensions,
                    )
                )
                if tax["reverse_charge"]:
                    settings = BusinessSettings.objects.get(business=business)
                    if not settings.reverse_charge_account_id:
                        raise ValidationError("Configure la contrapartida de inversión del sujeto pasivo.")
                    entries.append(
                        Entry(
                            settings.reverse_charge_account_id,
                            debit=max(-value, Decimal(0)),
                            credit=max(value, Decimal(0)),
                            currency_id=account.currency_id,
                            **dimensions,
                        )
                    )
    signed = base_amount * sign
    entries.append(
        Entry(
            account.control_account_id,
            debit=max(signed, Decimal(0)),
            credit=max(-signed, Decimal(0)),
            dimension_kind=account_kind(account),
            dimension_id=account.pk,
            currency_id=account.currency_id,
            **dimensions,
        )
    )
    total *= sign
    entries.append(
        Entry(
            offset.pk,
            debit=max(-total, Decimal(0)),
            credit=max(total, Decimal(0)),
            currency_id=account.currency_id,
            **dimensions,
        )
    )
    base = ensure_base_currency(business)
    if account.currency_id != base.pk:
        rate, _ = effective_rate(account.currency, document.document_date)
        residual = sum(
            (
                convert_amount(row.debit, rate, base.currency.decimal_places)
                - convert_amount(row.credit, rate, base.currency.decimal_places)
                for row in entries
            ),
            Decimal(0),
        )
        if residual:
            entries.append(
                Entry(
                    account.control_account_id,
                    debit=max(-residual, Decimal(0)),
                    credit=max(residual, Decimal(0)),
                    dimension_kind=account_kind(account),
                    dimension_id=account.pk,
                    division_id=account.division_id,
                )
            )
    posting = post_specialized(document, actor, kind, entries)
    if isinstance(document, CapitalTransaction):
        line = posting.lines.get(
            specialized_dimensions__kind="capital_account", specialized_dimensions__object_id=account.pk
        )
        CapitalAllocation.objects.create(business=business, posting_line=line, subaccount=document.subaccount)
    return posting
