from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.businesses.access import lock_business, require_module, require_owner
from apps.businesses.models import Business
from apps.common.catalog import audit_catalog, get_locked_record, validate_instance
from apps.common.money import checked_amount, convert_amount
from apps.currencies.models import BusinessCurrency
from apps.currencies.services import effective_rate, ensure_base_currency
from apps.divisions.models import Division
from apps.ledger.models import (
    Account,
    AccountingPeriod,
    AccountingSource,
    DocumentSequence,
    PeriodStatus,
    Posting,
    PostingLine,
    SequenceKind,
    SourceKind,
)
from apps.legacy_import.context import migration_business
from apps.users.models import User

SEQUENCES = {
    SequenceKind.JOURNAL_ENTRY: "AS-",
    SequenceKind.OPENING_BALANCE: "SI-",
    SequenceKind.REVERSAL: "RV-",
    SequenceKind.SALES_INVOICE: "FV-",
    SequenceKind.PURCHASE_INVOICE: "FC-",
    SequenceKind.PAYMENT: "PG-",
    SequenceKind.RECEIPT: "RC-",
    SequenceKind.PURCHASE_ORDER: "OC-",
    SequenceKind.SALES_ORDER: "OV-",
    SequenceKind.SALES_QUOTE: "CV-",
    SequenceKind.PURCHASE_QUOTE: "CC-",
    SequenceKind.INVENTORY_COST: "CST-",
    SequenceKind.INVENTORY_WRITE_OFF: "BI-",
    SequenceKind.INVENTORY_ADJUSTMENT: "AVI-",
    SequenceKind.INVENTORY_CREDIT_RETURN: "CDV-",
    SequenceKind.INTER_ACCOUNT_TRANSFER: "TR-",
    SequenceKind.CREDIT_NOTE: "NC-",
    SequenceKind.DEBIT_NOTE: "ND-",
    SequenceKind.CREDIT_NOTE_APPLICATION: "ANC-",
    SequenceKind.DEBIT_NOTE_APPLICATION: "AND-",
    SequenceKind.FIXED_ASSET_ACQUISITION: "AAF-",
    SequenceKind.FIXED_ASSET_DISPOSAL: "BAF-",
    SequenceKind.INTANGIBLE_ASSET_ACQUISITION: "AAI-",
    SequenceKind.INTANGIBLE_ASSET_DISPOSAL: "BAI-",
    SequenceKind.DEPRECIATION_ENTRY: "DEP-",
    SequenceKind.AMORTIZATION_ENTRY: "AMO-",
    SequenceKind.PAYSLIP: "NOM-",
    SequenceKind.LATE_PAYMENT_FEE: "MOR-",
    SequenceKind.BILLABLE_TIME: "TFA-",
    SequenceKind.BILLABLE_TIME_SETTLEMENT: "LTF-",
    SequenceKind.WITHHOLDING_TAX_RECEIPT: "RET-",
    SequenceKind.INVESTMENT_TRANSACTION: "IMV-",
    SequenceKind.INVESTMENT_VALUATION: "IVL-",
    SequenceKind.CAPITAL_TRANSACTION: "CAP-",
    SequenceKind.SPECIAL_ACCOUNT_TRANSACTION: "CES-",
    SequenceKind.PRODUCTION_ORDER: "PRO-",
    SequenceKind.EXPENSE_CLAIM: "RGE-",
    SequenceKind.EMPLOYEE_SETTLEMENT: "PEM-",
    SequenceKind.EXPENSE_CLAIM_REIMBURSEMENT: "RGM-",
}


def ensure_sequences(business: Business) -> None:
    DocumentSequence.objects.bulk_create(
        [DocumentSequence(business=business, kind=kind, prefix=prefix) for kind, prefix in SEQUENCES.items()],
        ignore_conflicts=True,
    )


def open_period(business: Business, effective_date: date) -> AccountingPeriod:
    period = (
        AccountingPeriod.objects.select_for_update()
        .filter(business=business, start_date__lte=effective_date, end_date__gte=effective_date)
        .first()
    )
    if period is None or period.status != PeriodStatus.OPEN:
        raise ValidationError("La fecha requiere un período contable abierto.")
    return period


def check_historical_date(business: Business, effective_date: date) -> None:
    if AccountingPeriod.objects.filter(
        business=business, status=PeriodStatus.CLOSED, end_date__gte=effective_date
    ).exists():
        raise ValidationError("La fecha podría afectar un período contable cerrado.")


def next_reference(business: Business, kind: SequenceKind) -> str:
    sequence = DocumentSequence.objects.select_for_update().filter(business=business, kind=kind).first()
    if sequence is None:
        reserved = set(DocumentSequence.objects.filter(business=business).values_list("prefix", flat=True))
        default = SEQUENCES[kind]
        prefix = default
        index = 2
        while prefix in reserved:
            prefix = f"{default[:-1]}{index}-"
            index += 1
        sequence = DocumentSequence.objects.create(business=business, kind=kind, prefix=prefix)
    if sequence.next_value >= 9_223_372_036_854_775_807:
        raise ValidationError("La numeración alcanzó su límite.")
    reference = f"{sequence.prefix}{sequence.next_value:0{sequence.width}d}"
    sequence.next_value += 1
    sequence.version += 1
    sequence.save(update_fields=["next_value", "version", "updated_at"])
    return reference


@transaction.atomic
def close_period(*, actor: User, business: Business, period_id: UUID, version: int) -> AccountingPeriod:
    business = lock_business(actor, business, "ledger")
    require_owner(actor, business)
    period = get_locked_record(AccountingPeriod, business, period_id, version)
    if period.status != PeriodStatus.OPEN:
        raise ValidationError("El período ya está cerrado.")
    from apps.audit.services import model_snapshot

    before = model_snapshot(period)
    period.status = PeriodStatus.CLOSED
    period.closed_by = actor
    period.closed_at = timezone.now()
    period.version += 1
    validate_instance(period)
    period.save(update_fields=["status", "closed_by", "closed_at", "version", "updated_at"])
    audit_catalog(period, actor, "ledger", "closed", before)
    return period


@dataclass(frozen=True)
class LineInput:
    source_line_id: UUID
    account_id: UUID
    currency_id: UUID
    debit: Decimal
    credit: Decimal
    division_id: UUID | None
    description: str
    position: int
    project_id: UUID | None = None


def prepare_lines(
    business: Business, effective_date: date, base: BusinessCurrency, lines: list[LineInput]
) -> list[PostingLine]:
    if len(lines) < 2:
        raise ValidationError("Un asiento necesita al menos dos partidas.")
    account_map = Account.objects.filter(business=business, is_active=True).in_bulk(
        {line.account_id for line in lines}
    )
    currencies = (
        BusinessCurrency.objects.filter(business=business, is_active=True)
        .select_related("currency", "business")
        .in_bulk({line.currency_id for line in lines})
    )
    divisions = Division.objects.filter(business=business, is_active=True).in_bulk(
        {line.division_id for line in lines if line.division_id is not None}
    )
    from apps.projects.models import Project

    projects = Project.objects.filter(business=business, is_active=True).in_bulk({line.project_id for line in lines if line.project_id is not None})
    members = []
    rates = {
        currency_id: effective_rate(currency, effective_date) for currency_id, currency in currencies.items()
    }
    from apps.bank_and_cash_accounts.models import BankAccount

    bank_currencies = dict(
        BankAccount.objects.filter(business=business, account_id__in=account_map).values_list(
            "account_id", "currency_id"
        )
    )
    for line in lines:
        account = account_map.get(line.account_id)
        currency = currencies.get(line.currency_id)
        if (
            account is None
            or currency is None
            or (line.division_id is not None and line.division_id not in divisions)
            or (line.project_id is not None and line.project_id not in projects)
        ):
            raise ValidationError(
                "Una cuenta, moneda, división o proyecto es inexistente, inactivo o ajeno a la empresa."
            )
        if account.pk in bank_currencies and bank_currencies[account.pk] != currency.pk:
            raise ValidationError("La moneda de la partida no corresponde a la moneda del banco.")
        precision = currency.currency.decimal_places
        debit = checked_amount(line.debit, precision)
        credit = checked_amount(line.credit, precision)
        if (debit > 0) == (credit > 0):
            raise ValidationError("Cada partida debe tener únicamente débito o crédito positivo.")
        rate, rate_source = rates[currency.pk]
        members.append(
            PostingLine(
                business=business,
                account=account,
                currency=currency,
                currency_decimal_places=precision,
                rate_source=rate_source,
                exchange_rate=rate,
                debit=debit,
                credit=credit,
                debit_base=convert_amount(debit, rate, base.currency.decimal_places),
                credit_base=convert_amount(credit, rate, base.currency.decimal_places),
                division_id=line.division_id,
                project_id=line.project_id,
                description=line.description,
                position=line.position,
                source_line_id=line.source_line_id,
                account_code=account.code,
                account_name=account.name,
            )
        )
    debits = sum((line.debit_base for line in members), Decimal(0))
    credits = sum((line.credit_base for line in members), Decimal(0))
    if debits != credits:
        raise ValidationError(
            f"El asiento no está balanceado en moneda base. Débito {debits}, crédito {credits}."
        )
    return members


@transaction.atomic
def post_document(
    *,
    business: Business,
    actor: User,
    resource: str,
    source_kind: SourceKind,
    document_id: UUID,
    effective_date: date,
    description: str,
    lines: list[LineInput],
    legacy_reference: str | None = None,
) -> Posting:
    business = lock_business(actor, business, resource)
    if any(line.project_id for line in lines):
        require_module(actor, business, "projects")
    period = open_period(business, effective_date)
    base = ensure_base_currency(business)
    from apps.bank_reconciliations.services import check_bank_cutoff

    check_bank_cutoff(business, {line.account_id for line in lines}, effective_date)
    prepared = prepare_lines(business, effective_date, base, lines)
    source = AccountingSource.objects.create(business=business, kind=source_kind, document_id=document_id)
    if migration_business.get() == business.pk:
        reference = legacy_reference or f"LEG-{document_id}"
        if Posting.objects.filter(business=business, reference=reference).exists():
            reference = f"LEG-{source_kind.value}-{document_id}"
        if Posting.objects.filter(business=business, reference=reference).exists():
            reference = f"LEG-{source.pk}"
    else:
        reference = next_reference(business, SequenceKind(source_kind.value))
    posting = Posting.objects.create(
        business=business,
        source=source,
        period=period,
        base_currency=base,
        base_decimal_places=base.currency.decimal_places,
        reference=reference,
        effective_date=effective_date,
        description=description,
        created_by=actor,
    )
    for line in prepared:
        line.posting = posting
    PostingLine.objects.bulk_create(prepared)
    posting.is_finalized = True
    posting.save(update_fields=["is_finalized", "updated_at"])
    return posting


@transaction.atomic
def reverse_posting(
    *,
    business: Business,
    actor: User,
    resource: str,
    source: AccountingSource,
    effective_date: date,
    description: str,
) -> Posting:
    business = lock_business(actor, business, resource)
    original = Posting.objects.select_for_update().get(
        business=business, source=source, reversal_of__isnull=True, is_finalized=True
    )
    if Posting.objects.filter(reversal_of=original).exists():
        raise ValidationError("El asiento ya fue revertido.")
    if effective_date < original.effective_date:
        raise ValidationError("El reverso no puede preceder al asiento original.")
    from apps.bank_reconciliations.services import check_bank_cutoff

    check_bank_cutoff(business, set(original.lines.values_list("account_id", flat=True)), effective_date)
    period = open_period(business, effective_date)
    posting = Posting.objects.create(
        business=business,
        source=original.source,
        period=period,
        base_currency=original.base_currency,
        base_decimal_places=original.base_decimal_places,
        reference=next_reference(business, SequenceKind.REVERSAL),
        effective_date=effective_date,
        description=description,
        reversal_of=original,
        created_by=actor,
    )
    PostingLine.objects.bulk_create(
        [
            PostingLine(
                business=business,
                posting=posting,
                account_id=line.account_id,
                currency_id=line.currency_id,
                currency_decimal_places=line.currency_decimal_places,
                rate_source_id=line.rate_source_id,
                exchange_rate=line.exchange_rate,
                debit=line.credit,
                credit=line.debit,
                debit_base=line.credit_base,
                credit_base=line.debit_base,
                division_id=line.division_id,
                project_id=line.project_id,
                description=line.description,
                position=line.position,
                source_line_id=line.source_line_id,
                account_code=line.account_code,
                account_name=line.account_name,
            )
            for line in original.lines.all()
        ]
    )
    from apps.specialized.services import copy_reversal_allocations

    copy_reversal_allocations(original, posting)
    posting.is_finalized = True
    posting.save(update_fields=["is_finalized", "updated_at"])
    return posting
