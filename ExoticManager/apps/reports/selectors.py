"""Financial read models derived from immutable postings and dated allocations."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db import connection, transaction
from django.db.models import DecimalField, Exists, F, OuterRef, Q, QuerySet, Sum, Window
from django.db.models.functions import TruncMonth

from apps.bank_and_cash_accounts.models import BankAccount
from apps.businesses.models import Business
from apps.common.document_models import DocumentStatus
from apps.common.document_selectors import aggregate_subquery
from apps.credit_notes.models import CreditNote, CreditNoteApplication
from apps.debit_notes.models import DebitNote, DebitNoteApplication
from apps.ledger.models import Account, AccountKind, AccountRole, Posting, PostingLine
from apps.ledger.selectors import resource_document_id
from apps.payments.models import Payment, PaymentAllocation
from apps.purchase_invoices.models import PurchaseInvoice
from apps.receipts.models import Receipt, ReceiptAllocation
from apps.sales_invoices.models import SalesInvoice

ZERO = Decimal(0)
NUMBER = DecimalField(max_digits=38, decimal_places=8)


def amount(value: Decimal) -> str:
    return format(value, "f")


@contextmanager
def read_snapshot() -> Iterator[None]:
    """All queries for a report share the same PostgreSQL snapshot."""
    if connection.in_atomic_block:
        yield
        return
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        yield


@dataclass(frozen=True)
class Period:
    start: date | None
    end: date
    division_id: UUID | None = None


@dataclass(frozen=True)
class AccountTotal:
    id: UUID
    code: str
    name: str
    kind: str
    role: str
    group_id: UUID
    group_name: str
    group_code: str
    opening: Decimal
    debit: Decimal
    credit: Decimal

    @property
    def closing(self) -> Decimal:
        return self.opening + self.debit - self.credit

    @property
    def movement(self) -> Decimal:
        return self.debit - self.credit

    def identity(self) -> dict[str, Any]:
        return {
            "account_id": self.id,
            "account_code": self.code,
            "account_name": self.name,
            "kind": self.kind,
            "group_id": self.group_id,
            "group_name": self.group_name,
            "group_code": self.group_code,
        }


def sum_amounts(values: Any) -> Decimal:
    return sum(values, ZERO)


def account_totals(business: Business, period: Period) -> list[AccountTotal]:
    scope = Q(posting_lines__posting__is_finalized=True)
    if period.division_id:
        scope &= Q(posting_lines__division_id=period.division_id)
    movement = scope & Q(posting_lines__posting__effective_date__lte=period.end)
    prior = (
        scope & Q(pk__in=[])
        if period.start is None
        else scope & Q(posting_lines__posting__effective_date__lt=period.start)
    )
    if period.start is not None:
        movement &= Q(posting_lines__posting__effective_date__gte=period.start)
    accounts = (
        Account.objects.filter(business=business)
        .select_related("group")
        .annotate(
            opening_debit=Sum("posting_lines__debit_base", filter=prior, default=ZERO),
            opening_credit=Sum("posting_lines__credit_base", filter=prior, default=ZERO),
            period_debit=Sum("posting_lines__debit_base", filter=movement, default=ZERO),
            period_credit=Sum("posting_lines__credit_base", filter=movement, default=ZERO),
        )
        .order_by("group__code", "code", "id")
    )
    return [
        AccountTotal(
            a.pk,
            a.code,
            a.name,
            a.group.kind,
            a.role,
            a.group_id,
            a.group.name,
            a.group.code,
            a.opening_debit - a.opening_credit,
            a.period_debit,
            a.period_credit,
        )
        for a in accounts
    ]


def trial_balance(business: Business, period: Period) -> dict[str, Any]:
    rows = account_totals(business, period)
    opening = sum_amounts(a.opening for a in rows)
    debit = sum_amounts(a.debit for a in rows)
    credit = sum_amounts(a.credit for a in rows)
    closing = sum_amounts(a.closing for a in rows)
    return {
        "date_from": period.start,
        "date_to": period.end,
        "currency_code": business.currency_code,
        "division_id": period.division_id,
        "opening_difference": amount(opening),
        "total_debit": amount(debit),
        "total_credit": amount(credit),
        "closing_difference": amount(closing),
        "balanced": opening == ZERO and debit == credit and closing == ZERO,
        "accounts": [
            {
                **a.identity(),
                "opening": amount(a.opening),
                "debit": amount(a.debit),
                "credit": amount(a.credit),
                "balance": amount(a.closing),
            }
            for a in rows
        ],
    }


def natural_amount(account: AccountTotal, *, closing: bool) -> Decimal:
    value = account.closing if closing else account.movement
    return (
        -value if account.kind in (AccountKind.LIABILITY, AccountKind.EQUITY, AccountKind.INCOME) else value
    )


def statement_rows(
    accounts: list[AccountTotal],
    comparison: list[AccountTotal] | None,
    kinds: tuple[str, ...],
    *,
    closing: bool,
) -> list[dict[str, Any]]:
    other = {a.id: natural_amount(a, closing=closing) for a in comparison or []}
    return [
        {
            **a.identity(),
            "amount": amount(natural_amount(a, closing=closing)),
            "comparison_amount": amount(other.get(a.id, ZERO)) if comparison is not None else None,
        }
        for a in accounts
        if a.kind in kinds
    ]


def balance_values(accounts: list[AccountTotal]) -> dict[str, Decimal]:
    values = {
        kind: sum_amounts(natural_amount(a, closing=True) for a in accounts if a.kind == kind)
        for kind in (
            AccountKind.ASSET,
            AccountKind.LIABILITY,
            AccountKind.EQUITY,
            AccountKind.INCOME,
            AccountKind.EXPENSE,
        )
    }
    result = values[AccountKind.INCOME] - values[AccountKind.EXPENSE]
    equity = values[AccountKind.EQUITY] + result
    return {
        "assets": values[AccountKind.ASSET],
        "liabilities": values[AccountKind.LIABILITY],
        "equity_accounts": values[AccountKind.EQUITY],
        "accumulated_result": result,
        "equity": equity,
        "liabilities_and_equity": values[AccountKind.LIABILITY] + equity,
        "difference": values[AccountKind.ASSET] - values[AccountKind.LIABILITY] - equity,
    }


def balance_sheet(business: Business, period: Period, comparison: Period | None) -> dict[str, Any]:
    current = account_totals(business, period)
    previous = account_totals(business, comparison) if comparison else None
    values = balance_values(current)
    compare_values = balance_values(previous) if previous is not None else None
    return {
        "date_to": period.end,
        "comparison_date_to": comparison.end if comparison else None,
        "currency_code": business.currency_code,
        "division_id": period.division_id,
        "accounts": statement_rows(
            current, previous, (AccountKind.ASSET, AccountKind.LIABILITY, AccountKind.EQUITY), closing=True
        ),
        "totals": {k: amount(v) for k, v in values.items()},
        "comparison_totals": {k: amount(v) for k, v in compare_values.items()}
        if compare_values is not None
        else None,
        "balanced": values["difference"] == ZERO,
    }


def profit_values(accounts: list[AccountTotal]) -> dict[str, Decimal]:
    income = sum_amounts(natural_amount(a, closing=False) for a in accounts if a.kind == AccountKind.INCOME)
    expense = sum_amounts(natural_amount(a, closing=False) for a in accounts if a.kind == AccountKind.EXPENSE)
    return {"income": income, "expenses": expense, "net_income": income - expense}


def profit_and_loss(business: Business, period: Period, comparison: Period | None) -> dict[str, Any]:
    current = account_totals(business, period)
    previous = account_totals(business, comparison) if comparison else None
    return {
        "date_from": period.start,
        "date_to": period.end,
        "comparison_date_from": comparison.start if comparison else None,
        "comparison_date_to": comparison.end if comparison else None,
        "currency_code": business.currency_code,
        "division_id": period.division_id,
        "accounts": statement_rows(
            current, previous, (AccountKind.INCOME, AccountKind.EXPENSE), closing=False
        ),
        "totals": {k: amount(v) for k, v in profit_values(current).items()},
        "comparison_totals": {k: amount(v) for k, v in profit_values(previous).items()}
        if previous is not None
        else None,
    }


def posting_lines(business: Business, period: Period) -> QuerySet[PostingLine]:
    lines = PostingLine.objects.filter(
        business=business, posting__is_finalized=True, posting__effective_date__lte=period.end
    )
    if period.division_id:
        lines = lines.filter(division_id=period.division_id)
    return lines


def movement_totals(lines: QuerySet[PostingLine]) -> tuple[Decimal, Decimal]:
    result = lines.aggregate(debit=Sum("debit_base", default=ZERO), credit=Sum("credit_base", default=ZERO))
    return result["debit"], result["credit"]


def general_ledger(
    business: Business, account: Account, period: Period
) -> tuple[dict[str, Any], QuerySet[PostingLine]]:
    lines = posting_lines(business, period).filter(account=account)
    opening = ZERO
    if period.start:
        d, c = movement_totals(lines.filter(posting__effective_date__lt=period.start))
        opening = d - c
        lines = lines.filter(posting__effective_date__gte=period.start)
    debit, credit = movement_totals(lines)
    ordering = ["posting__effective_date", "posting__reference", "position", "id"]
    rows = (
        lines.select_related("posting__source", "currency__currency")
        .annotate(
            running=Window(
                expression=Sum(F("debit_base") - F("credit_base")),
                order_by=[F(field).asc() for field in ordering],
                output_field=NUMBER,
            )
        )
        .order_by(*ordering)
    )
    return (
        {
            "account_id": account.pk,
            "account_code": account.code,
            "account_name": account.name,
            "currency_code": business.currency_code,
            "date_from": period.start,
            "date_to": period.end,
            "division_id": period.division_id,
            "opening": amount(opening),
            "total_debit": amount(debit),
            "total_credit": amount(credit),
            "closing": amount(opening + debit - credit),
        },
        rows,
    )


def ledger_rows(lines: Any, opening: Decimal, visible_resources: set[str]) -> list[dict[str, Any]]:
    resources = {
        "journal_entry": "journal_entries",
        "opening_balance": "opening_balances",
        "purchase_invoice": "purchase_invoices",
        "sales_invoice": "sales_invoices",
        "inventory_cost": "sales_invoices",
        "inventory_write_off": "inventory_write_offs",
        "inventory_adjustment": "inventory_items",
        "inventory_credit_return": "credit_notes",
        "credit_note": "credit_notes",
        "debit_note": "debit_notes",
        "credit_note_application": "credit_notes",
        "debit_note_application": "debit_notes",
        "inter_account_transfer": "inter_account_transfers",
        "payment": "payments",
        "receipt": "receipts",
    }
    from apps.specialized.registry import SOURCES
    resources.update({kind: resource for kind,(resource,_) in SOURCES.items()})
    result = []
    for line in lines:
        posting = line.posting
        source = posting.source
        visible = resources.get(source.kind) in visible_resources
        result.append(
            {
                "id": line.pk,
                "posting_id": posting.pk if "ledger" in visible_resources else None,
                "reference": posting.reference,
                "effective_date": posting.effective_date,
                "description": line.description,
                "source_kind": source.kind,
                "document_id": resource_document_id(source) if visible else None,
                "division_id": line.division_id,
                "currency_code": line.currency.currency_id,
                "debit": amount(line.debit),
                "credit": amount(line.credit),
                "debit_base": amount(line.debit_base),
                "credit_base": amount(line.credit_base),
                "balance": amount(opening + line.running),
            }
        )
    return result


def as_of(queryset: QuerySet, cutoff: date, *, prefix: str = "") -> QuerySet:
    """A reversed document remains effective until its dated reversal."""
    reversals = Posting.objects.filter(
        source_id=OuterRef(f"{prefix}source_id"),
        is_finalized=True,
        reversal_of__isnull=False,
        effective_date__lte=cutoff,
    )
    return queryset.filter(
        **{
            f"{prefix}status__in": [DocumentStatus.POSTED, DocumentStatus.REVERSED],
            f"{prefix}document_date__lte": cutoff,
            f"{prefix}source__isnull": False,
        }
    ).filter(~Exists(reversals))


@dataclass(frozen=True)
class PortfolioConfig:
    invoice_model: type[SalesInvoice] | type[PurchaseInvoice]
    allocation_model: type[ReceiptAllocation] | type[PaymentAllocation]
    cash_model: type[Receipt] | type[Payment]
    role: AccountRole
    kinds: tuple[str, ...]
    sign: int
    invoice_resource: str
    cash_resource: str
    note_model: type[CreditNote] | type[DebitNote]
    note_resource: str
    application_model: type[CreditNoteApplication] | type[DebitNoteApplication]


PORTFOLIO = {
    "receivable": PortfolioConfig(
        SalesInvoice,
        ReceiptAllocation,
        Receipt,
        AccountRole.RECEIVABLE,
        ("sales_invoice", "receipt", "credit_note", "credit_note_application", "late_payment_fee"),
        1,
        "sales_invoices",
        "receipts",
        CreditNote, "credit_notes", CreditNoteApplication,
    ),
    "payable": PortfolioConfig(
        PurchaseInvoice,
        PaymentAllocation,
        Payment,
        AccountRole.PAYABLE,
        ("purchase_invoice", "payment", "debit_note", "debit_note_application"),
        -1,
        "purchase_invoices",
        "payments",
        DebitNote, "debit_notes", DebitNoteApplication,
    ),
}


def aging_key(days: int) -> str:
    if days <= 0:
        return "current"
    if days <= 30:
        return "days_1_30"
    if days <= 60:
        return "days_31_60"
    if days <= 90:
        return "days_61_90"
    return "days_over_90"


def portfolio_invoices(business: Business, side: str, cutoff: date) -> QuerySet:
    conf = PORTFOLIO[side]
    allocations = as_of(
        conf.allocation_model.objects.filter(invoice_id=OuterRef("pk"), business=business),
        cutoff,
        prefix="document__",
    )
    adjustments = as_of(conf.note_model.objects.filter(invoice_id=OuterRef("pk"), business=business), cutoff)
    applications_at_date = conf.application_model.objects.filter(business=business,effective_date__lte=cutoff).filter(Q(reversal_date__isnull=True)|Q(reversal_date__gt=cutoff))
    invoice_applications = applications_at_date.filter(invoice_id=OuterRef("pk"))
    invoices = (
        as_of(conf.invoice_model.objects.filter(business=business), cutoff)
        .annotate(
            allocated=aggregate_subquery(allocations, "invoice_id", "invoice_amount") + aggregate_subquery(adjustments, "invoice_id", "applied_amount") + aggregate_subquery(invoice_applications,"invoice_id","settlement_amount"),
            allocated_base=aggregate_subquery(allocations, "invoice_id", "base_amount") + aggregate_subquery(adjustments, "invoice_id", "applied_base") + aggregate_subquery(invoice_applications,"invoice_id","settlement_base"),
        )
    )
    if side=="receivable":
        from apps.late_payment_fees.models import LatePaymentFee
        fees=as_of(LatePaymentFee.objects.filter(business=business,invoice_id=OuterRef("pk")),cutoff)
        invoices=invoices.annotate(fee_amount=aggregate_subquery(fees,"invoice_id","amount"),fee_base=aggregate_subquery(fees,"invoice_id","total_base"))
    return invoices


def overdue_outstanding(business: Business, side: str, cutoff: date) -> str:
    invoices = portfolio_invoices(business, side, cutoff).filter(due_date__lt=cutoff)
    fee = F("fee_amount") if side == "receivable" else ZERO
    fee_base = F("fee_base") if side == "receivable" else ZERO
    total = F("total") + fee
    total_base = F("total_base") + fee_base
    invoices = invoices.annotate(
        remaining=total - F("allocated"),
        remaining_base=total_base - F("allocated_base"),
    ).exclude(remaining=ZERO)
    return amount(invoices.aggregate(total=Sum("remaining_base", default=ZERO))["total"])


def portfolio(
    business: Business,
    side: str,
    cutoff: date,
    party_id: UUID | None = None,
    *,
    overdue_only: bool = False,
    visible_resources: set[str],
) -> dict[str, Any]:
    conf = PORTFOLIO[side]
    invoices = portfolio_invoices(business, side, cutoff).select_related("currency").order_by("due_date", "reference", "id")
    applications_at_date = conf.application_model.objects.filter(
        business=business, effective_date__lte=cutoff,
    ).filter(Q(reversal_date__isnull=True) | Q(reversal_date__gt=cutoff))
    applications = as_of(
        conf.cash_model.objects.filter(advance_from_id=OuterRef("pk"), business=business), cutoff
    )
    advances = (
        as_of(conf.cash_model.objects.filter(business=business, advance_amount__gt=ZERO), cutoff)
        .annotate(
            used=aggregate_subquery(applications, "advance_from_id", "total"),
            used_base=aggregate_subquery(applications, "advance_from_id", "applied_base"),
        )
        .select_related("currency")
        .order_by("document_date", "reference", "id")
    )
    note_applications = applications_at_date.filter(note_id=OuterRef("pk"))
    notes = as_of(conf.note_model.objects.filter(business=business, total__gt=F("applied_amount")), cutoff).annotate(
        used=aggregate_subquery(note_applications,"note_id","amount"),
        used_base=aggregate_subquery(note_applications,"note_id","note_base"),
    ).select_related("currency").order_by("document_date", "reference", "id")
    if party_id:
        invoices = invoices.filter(party_id=party_id)
        advances = advances.filter(party_id=party_id)
        notes = notes.filter(party_id=party_id)
    if overdue_only:
        invoices = invoices.filter(due_date__lt=cutoff)
        advances = advances.none()
        notes = notes.none()
    rows = []
    aging = {key: ZERO for key in ("current", "days_1_30", "days_31_60", "days_61_90", "days_over_90")}
    outstanding = ZERO
    advance_total = ZERO
    for invoice in invoices:
        remaining = invoice.total + getattr(invoice,"fee_amount",ZERO) - invoice.allocated
        remaining_base = invoice.total_base + getattr(invoice,"fee_base",ZERO) - invoice.allocated_base
        if remaining == ZERO:
            continue
        days = max(0, (cutoff - invoice.due_date).days)
        aging[aging_key(days)] += remaining_base
        outstanding += remaining_base
        rows.append(
            {
                "id": invoice.pk,
                "document_id": invoice.pk if conf.invoice_resource in visible_resources else None,
                "resource": conf.invoice_resource,
                "row_type": "invoice",
                "reference": invoice.reference,
                "party_id": invoice.party_id,
                "party_name": invoice.party_name,
                "document_date": invoice.document_date,
                "due_date": invoice.due_date,
                "days_overdue": days,
                "currency_code": invoice.currency.currency_id,
                "total": amount(invoice.total+getattr(invoice,"fee_amount",ZERO)),
                "outstanding": amount(remaining),
                "outstanding_base": amount(remaining_base),
            }
        )
    for advance in advances:
        remaining = advance.advance_amount - advance.used
        remaining_base = advance.advance_base - advance.used_base
        if remaining == ZERO:
            continue
        advance_total += remaining_base
        if conf.cash_resource not in visible_resources:
            continue
        rows.append(
            {
                "id": advance.pk,
                "document_id": advance.pk if conf.cash_resource in visible_resources else None,
                "resource": conf.cash_resource,
                "row_type": "advance",
                "reference": advance.reference,
                "party_id": advance.party_id,
                "party_name": advance.party_name,
                "document_date": advance.document_date,
                "due_date": None,
                "days_overdue": 0,
                "currency_code": advance.currency.currency_id,
                "total": amount(advance.advance_amount),
                "outstanding": amount(remaining),
                "outstanding_base": amount(remaining_base),
            }
        )
    for note in notes:
        remaining = note.total - note.applied_amount - note.used
        remaining_base = note.unallocated_base - note.used_base
        if remaining == ZERO:
            continue
        advance_total += remaining_base
        if conf.note_resource in visible_resources:
            rows.append({"id": note.pk, "document_id": note.pk, "resource": conf.note_resource,
                "row_type": "note", "reference": note.reference, "party_id": note.party_id,
                "party_name": note.party_name, "document_date": note.document_date, "due_date": None,
                "days_overdue": 0, "currency_code": note.currency.currency_id,
                "total": amount(note.total), "outstanding": amount(remaining), "outstanding_base": amount(remaining_base)})
    net = outstanding - advance_total
    control_total = None
    document_total = None
    difference = None
    other = None
    if party_id is None and not overdue_only:
        debit_minus_credit = F("debit_base") - F("credit_base")
        balances = (
            posting_lines(business, Period(None, cutoff))
            .filter(account__role=conf.role)
            .aggregate(
                full=Sum(debit_minus_credit, default=ZERO),
                documents=Sum(
                    debit_minus_credit, filter=Q(posting__source__kind__in=conf.kinds), default=ZERO
                ),
            )
        )
        control_total = balances["full"] * conf.sign
        document_total = balances["documents"] * conf.sign
        difference = document_total - net
        other = control_total - document_total
    return {
        "side": side,
        "date_to": cutoff,
        "currency_code": business.currency_code,
        "party_id": party_id,
        "overdue_only": overdue_only,
        "outstanding_base": amount(outstanding),
        "advances_base": amount(advance_total),
        "net_base": amount(net),
        "aging": {k: amount(v) for k, v in aging.items()},
        "ledger_control_base": amount(control_total) if control_total is not None else None,
        "document_control_base": amount(document_total) if document_total is not None else None,
        "other_control_base": amount(other) if other is not None else None,
        "difference_base": amount(difference) if difference is not None else None,
        "reconciled": difference == ZERO if difference is not None else None,
        "rows": rows,
    }


def bank_balances(business: Business, period: Period) -> dict[str, Any]:
    scope = Q(account__posting_lines__posting__is_finalized=True)
    if period.division_id:
        scope &= Q(account__posting_lines__division_id=period.division_id)
    movement = scope & Q(account__posting_lines__posting__effective_date__lte=period.end)
    prior = (
        scope & Q(pk__in=[])
        if period.start is None
        else scope & Q(account__posting_lines__posting__effective_date__lt=period.start)
    )
    if period.start:
        movement &= Q(account__posting_lines__posting__effective_date__gte=period.start)
    banks = (
        BankAccount.objects.filter(business=business)
        .select_related("currency", "account")
        .annotate(
            opening_debit=Sum("account__posting_lines__debit", filter=prior, default=ZERO),
            opening_credit=Sum("account__posting_lines__credit", filter=prior, default=ZERO),
            opening_debit_base=Sum("account__posting_lines__debit_base", filter=prior, default=ZERO),
            opening_credit_base=Sum("account__posting_lines__credit_base", filter=prior, default=ZERO),
            debit=Sum("account__posting_lines__debit", filter=movement, default=ZERO),
            credit=Sum("account__posting_lines__credit", filter=movement, default=ZERO),
            debit_base=Sum("account__posting_lines__debit_base", filter=movement, default=ZERO),
            credit_base=Sum("account__posting_lines__credit_base", filter=movement, default=ZERO),
        )
        .order_by("code", "id")
    )
    rows = []
    total_opening = total_inflow = total_outflow = ZERO
    for bank in banks:
        opening = bank.opening_debit - bank.opening_credit
        opening_base = bank.opening_debit_base - bank.opening_credit_base
        total_opening += opening_base
        total_inflow += bank.debit_base
        total_outflow += bank.credit_base
        rows.append(
            {
                "bank_account_id": bank.pk,
                "account_id": bank.account_id,
                "code": bank.code,
                "name": bank.name,
                "currency_code": bank.currency.currency_id,
                "opening": amount(opening),
                "inflow": amount(bank.debit),
                "outflow": amount(bank.credit),
                "closing": amount(opening + bank.debit - bank.credit),
                "opening_base": amount(opening_base),
                "inflow_base": amount(bank.debit_base),
                "outflow_base": amount(bank.credit_base),
                "closing_base": amount(opening_base + bank.debit_base - bank.credit_base),
            }
        )
    return {
        "date_from": period.start,
        "date_to": period.end,
        "currency_code": business.currency_code,
        "division_id": period.division_id,
        "opening_base": amount(total_opening),
        "inflow_base": amount(total_inflow),
        "outflow_base": amount(total_outflow),
        "closing_base": amount(total_opening + total_inflow - total_outflow),
        "accounts": rows,
    }


def dashboard(business: Business, period: Period, visible_resources: set[str]) -> dict[str, Any]:
    accounts = account_totals(business, period)
    profit = profit_values(accounts)
    liquidity = sum_amounts(a.closing for a in accounts if a.role == AccountRole.BANK_CASH)
    receivable = sum_amounts(a.closing for a in accounts if a.role == AccountRole.RECEIVABLE)
    payable = -sum_amounts(a.closing for a in accounts if a.role == AccountRole.PAYABLE)
    lines = posting_lines(business, period)
    if period.start:
        lines = lines.filter(posting__effective_date__gte=period.start)
    monthly = (
        lines.filter(account__group__kind__in=(AccountKind.INCOME, AccountKind.EXPENSE))
        .annotate(month=TruncMonth("posting__effective_date"))
        .values("month", "account__group__kind")
        .annotate(net=Sum(F("debit_base") - F("credit_base")))
        .order_by("month")
    )
    totals: dict[date, dict[str, Decimal]] = {}
    for row in monthly:
        entry = totals.setdefault(row["month"], {"income": ZERO, "expenses": ZERO})
        if row["account__group__kind"] == AccountKind.INCOME:
            entry["income"] = -row["net"]
        else:
            entry["expenses"] = row["net"]
    start = period.start or date(period.end.year, 1, 1)
    month = date(start.year, start.month, 1)
    evolution = []
    while month <= period.end:
        entry = totals.get(month, {"income": ZERO, "expenses": ZERO})
        evolution.append(
            {
                "month": month,
                "income": amount(entry["income"]),
                "expenses": amount(entry["expenses"]),
                "net_income": amount(entry["income"] - entry["expenses"]),
            }
        )
        if month.year == period.end.year and month.month == period.end.month:
            break
        month = date(month.year + 1, 1, 1) if month.month == 12 else date(month.year, month.month + 1, 1)
    overdue: dict[str, str | None] = {}
    for side, conf in PORTFOLIO.items():
        if conf.invoice_resource in visible_resources:
            overdue[side] = overdue_outstanding(business, side, period.end)
        else:
            overdue[side] = None
    return {
        "date_from": period.start,
        "date_to": period.end,
        "currency_code": business.currency_code,
        "liquidity": amount(liquidity),
        "receivable": amount(receivable),
        "payable": amount(payable),
        "income": amount(profit["income"]),
        "expenses": amount(profit["expenses"]),
        "net_income": amount(profit["net_income"]),
        "overdue_receivable": overdue["receivable"],
        "overdue_payable": overdue["payable"],
        "evolution": evolution,
    }
